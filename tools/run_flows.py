"""Replay recorded flows headlessly, in CI. The thing that makes them a suite.

    python tools/run_flows.py                      # every flow in flows/
    python tools/run_flows.py checkout --headed    # one, visibly
    python tools/run_flows.py --vars '{"project_name":"ci-run"}'

Until this existed, a flow only ran when a human drove it through an MCP
session, which is the opposite of a regression suite: #49 shipped with "no
headless/CI runner" as a stated gap, and a test nobody can run on a commit is
a demo.

HOW IT DIFFERS FROM EVERY OTHER SUITE HERE. The browser suites inject page
functions directly and never cross the two boundaries that decide whether the
code runs at all (#30). This one drives the WHOLE stack -- a real Chrome, the
real unpacked extension, the real WebSocket bridge, the real op router, the
real MCP tool functions -- so it exercises exactly the links that have shipped
broken behind green fixtures: `detail="brief"` (#19), `delta` (#30), the
recording wrapper that refused every batch (#49).

THE PERMISSION GATE IS NOT BYPASSED, it is granted. Flows name an origin, and
the gate's rule is that a grant comes from a human clicking in extension UI
(background.js never writes `bridge_permissions`). Here the profile is a
throwaway created and destroyed by this script, and the grant is written into
ITS storage before the run -- which is the same thing a human does in the
panel, for a browser that exists for twelve seconds. It cannot reach the
user's own Chrome: the profile is empty and the bridge is on a port outside
the default 8765-8774 span, so the extension the user has loaded never sees it.

EXIT CODE is the point: 0 when every flow passed, 1 otherwise, so this belongs
in CI next to run_tests.py.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.bridge.server import ExtensionBridge  # noqa: E402
from core.flows.model import load as flow_load  # noqa: E402
from core.flows.runner import PASSED, start as flow_start  # noqa: E402
from core.flows.survey import (  # noqa: E402
    LIMIT as SURVEY_LIMIT, render as survey_render, survey)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

EXT = ROOT / "extension"
FLOWS = ROOT / "flows"
PORT = 8901          # outside the default span, on purpose -- see the docstring

# ONE SPELLING OF THE FIXTURE'S ADDRESS, and one of "a loopback host".
# `localhost:8787` and `127.0.0.1:8787` are the SAME server, and a literal
# substring test knows only the spelling it was written with. Measured: a flow
# recorded through an MCP session against `localhost:8787` was SELECTED by
# --local-only -- whose own test does know all three spellings -- and then had
# its secret silently withheld by _fixture_secret_names, which knew one. The
# run failed naming the missing env var, so the reader exports it by hand and
# never learns the harness was supposed to. #21, in the harness.
PG_HOST, PG_PORT = "127.0.0.1", 8787
PG_BASE = f"http://{PG_HOST}:{PG_PORT}"
LOOPBACK = r"(?:127\.0\.0\.1|localhost|\[::1\])"
FIXTURE_RE = re.compile(rf"^https?://{LOOPBACK}:{PG_PORT}\b")


def _load_server():
    """The REAL mcp_server, tools and all.

    Imported rather than reimplemented: the flow runner calls MCP tool
    functions, and a CI harness that called the bridge directly would be
    testing a path no agent uses (#19's standing warning, and the reason
    measure_retention imports the real find() scorer).
    """
    spec = importlib.util.spec_from_file_location("ms_flows", ROOT / "mcp_server.py")
    ms = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ms)
    return ms


async def _grant(ctx, ext_id: str, origins: list, token: str) -> None:
    page = await ctx.new_page()
    await page.goto(f"chrome-extension://{ext_id}/panel.html")
    await page.wait_for_timeout(200)
    now = int(time.time() * 1000)
    await page.evaluate(
        "s => chrome.storage.local.set(s)",
        {"bridge_host": "127.0.0.1", "bridge_port": PORT,
         # Without the TOKEN the extension has nothing to handshake with and
         # the wait below times out with no hint that a credential is missing
         # -- which is the #17 first-run bug in miniature.
         "bridge_token": token,
         "bridge_permissions": {"origins": {o: {"granted": now} for o in origins}}},
    )
    await page.close()


def _origins(flows: list) -> list:
    """Every origin the selected flows navigate to, from the flows themselves."""
    out = set()
    for f in flows:
        if f.origin:
            out.add(f.origin)
        for st in f.steps:
            u = (st.input or {}).get("url")
            if isinstance(u, str):
                m = re.match(r"^(https?://[^/]+)", u)
                if m:
                    out.add(m.group(1))
        for v in (f.require or {}).values():
            if isinstance(v, str):
                m = re.match(r"^(https?://[^/]+)", v)
                if m:
                    out.add(m.group(1))
    return sorted(out)


def _fixture_secret_names(flows) -> list:
    """Every ${CHROMEBRIDGE_SECRET:NAME} a LOCAL-FIXTURE flow references."""
    out, pre = [], "${CHROMEBRIDGE_SECRET:"
    for f in flows:
        blob = json.dumps([s_.to_json() for s_ in f.steps], default=str)
        # Reuse _origins rather than re-deriving the URLs: it already reads
        # f.origin, every step url and every require value, and a second
        # extraction here is the drift this constant was introduced to end.
        if not any(FIXTURE_RE.match(o) for o in _origins([f])):
            continue
        for frag in blob.split(pre)[1:]:
            out.append(frag.split("}")[0])
    return sorted(set(out))


async def _match_recorded_viewport(ctx, flow):
    """Replay a flow at the width it was RECORDED at.

    The harness launched every replay at a fixed 1280x900 while the
    flows on disk record 1512x868, 1094x868, 1512x949 and others,
    because a recording happens in the user's real Chrome and this
    runs headless. Two things followed.

    The visible one: #57's viewport clause is offered as a CAUSE
    whenever a step fails to resolve, and in this harness it was
    ALWAYS present -- so it was wrong far more often than right,
    which is #15's always-on warning wearing a cause's clothes.

    The one that matters more: #57 added that field because a flow
    recorded at one width and replayed at another can hit a
    responsive layout where the control genuinely does not exist.
    The harness was doing exactly that to every flow, every run.

    So the fix is not to quieten the message, it is to stop being
    unfaithful. Set it on EVERY page in the context rather than
    guessing which one the new tab is: tabs from earlier flows are
    still open, setting theirs is harmless, and this needs no
    assumption about ordering. A flow recorded before #57 has no
    viewport and keeps the launch default, which is the old
    behaviour rather than a new guess.
    """
    vp = getattr(flow, "viewport", None) or {}
    w, h = vp.get("width"), vp.get("height")
    if not (w and h):
        return None
    for _pg in list(ctx.pages):
        try:
            await _pg.set_viewport_size({"width": int(w), "height": int(h)})
        except Exception:
            pass
    return (int(w), int(h))


def _pg_reset(chaos: str = "") -> str:
    """Seed state, then flags. ORDER IS THE POINT: /api/reset clears chaos.

    Returns "" on success, or a sentence naming what went wrong.

    A FAILED RESET USED TO RETURN IN SILENCE, which is the same defect the 30s
    startup wait was added to end, one function over. The startup probe proves
    the fixture answered ONCE; this call is what gives each flow the state it
    was recorded against, and it runs per flow. If the app dies after the probe
    -- or never finishes binding -- the reset quietly did nothing and the flows
    replayed against whatever was there. Measured on a CI run: both flows
    failed with `ChromeBridge cannot act on about:blank` and `NAVIGATION DID
    NOT COMMIT`, both true, neither the cause, and the word *fixture* appeared
    nowhere in the log. The chaos branch below already reported its own
    failure while the more important one did not -- one concept, two handlings
    (#21).
    """
    import urllib.request as _u
    try:
        _u.urlopen(_u.Request(PG_BASE + "/api/reset", method="POST"), timeout=5)
    except Exception as exc:
        return (f"the fixture app at {PG_HOST}:{PG_PORT} did not accept /api/reset "
                f"({type(exc).__name__}: {exc}). It answered when the run started, so "
                f"it has since died or stopped responding. Nothing was replayed from "
                f"this point: a flow run against an un-reset fixture asserts against "
                f"whatever the last run left behind.")
    flags = [f.strip() for f in (chaos or "").split(",") if f.strip()]
    if not flags:
        return ""
    try:
        _u.urlopen(_u.Request(PG_BASE + "/api/chaos", method="POST",
                              data=json.dumps({"flags": flags}).encode(),
                              headers={"Content-Type": "application/json"}), timeout=2)
        return ""
    except Exception as exc:
        return f"could not set chaos flags: {exc}"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("flow", nargs="*", help="flow names; default every flows/*.flow.json")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    ap.add_argument("--vars", default="", help="JSON overrides applied to every flow")
    ap.add_argument("--playground", action="store_true",
                    help="start tools/saas_playground.py for the run and stop it after")
    ap.add_argument("--local-only", action="store_true",
                    help="replay only the flows this harness can SERVE — the ones "
                         "pointed at the fixture --playground starts. What CI "
                         "wants, because a flow needing a server nobody started "
                         "fails for reasons that are not the code's")
    ap.add_argument("--chaos", default="",
                    help="comma-separated saas_playground chaos flags to set AFTER "
                         "the reset (needs --playground). Use it to script a "
                         "falsifier, or to prove a fix end to end: --chaos badge "
                         "renames a nav link without touching its href.")
    ap.add_argument("--check-only", action="store_true",
                    help="load and validate every flow WITHOUT a browser. CI can "
                         "only REPLAY the local-fixture flows -- the rest need the "
                         "public internet and would fail for reasons that are not "
                         "the code's -- so nothing was checking that they still "
                         "PARSE. A format change (the expect shape grew lists, the "
                         "on_fail enum lost a value) can orphan a recorded file "
                         "silently, and the only signal would be a SKIP line that "
                         "looks identical to a healthy skip.")
    ap.add_argument("--token", default="")
    args = ap.parse_args()

    paths = ([FLOWS / (n if n.endswith(".flow.json") else n + ".flow.json")
              for n in args.flow] if args.flow
             else sorted(FLOWS.glob("*.flow.json")))
    missing = [p for p in paths if not p.exists()]
    if missing:
        print("no such flow: " + ", ".join(p.name for p in missing))
        return 1
    if not paths:
        print("no flows to run")
        return 0

    if args.check_only:
        bad, ok = [], 0
        _all = []
        for _p in paths:
            try:
                _all.append(flow_load(_p))
            except Exception:
                pass
        _check_env = dict(os.environ)
        for _n in _fixture_secret_names(_all):
            _check_env.setdefault(_n, "seeded-by---playground")
        n_steps = n_assert = n_unev = n_hollow = 0
        for pth in paths:
            try:
                f = flow_load(pth)
            except Exception as exc:
                bad.append(f"  BAD   {pth.name}: {type(exc).__name__}: {exc}")
                continue
            # Beyond "it parses": a step that NAMES a ref must carry a descriptor
            # for it, or the file is a recording of nothing. That is the shape a
            # compile bug would leave behind, and it loads fine.
            holes = [i for i, st in enumerate(f.steps)
                     if st.targets and any(not (t or {}).get("desc")
                                           for t in st.targets.values())]
            if holes:
                bad.append(f"  BAD   {pth.name}: step(s) {holes} name a target with no descriptor")
                continue
            ok += 1
            # WHAT THE RECORDING COULD NOT VOUCH FOR, plus every other thing
            # knowable without a browser. The compile works the review lines
            # out (#68) and used to print them once, at stop, into a
            # transcript -- while the person they are for is reading the file.
            # Persisted into the step since then, so they print HERE, with no
            # browser, on every CI run. NOT a failure: an unevidenced
            # assertion is not a wrong one, and refusing the file would be a
            # verdict this cannot support.
            #
            # RENDERED BY `core.flows.survey`, which the `record_flow(
            # action="survey")` tool also renders from. This block used to ask
            # the same questions in its own words, and the agent-facing tool
            # could not reach them at all -- so the answers existed only on a
            # CLI nobody in a session can run. Two spellings of one question
            # is what rule 17 deletes, and #111 measured what it costs: a
            # published 43.9% describing nothing that ran.
            # COUNTED OFF THE SURVEY, which has already split each review
            # line into its kind. Doing it again here with `startswith` was a
            # second parser for one format, and the roll-up below is the only
            # place the corpus figure is readable -- so a kind renamed in the
            # recorder would have gone on printing a number quietly wrong.
            sv = survey(f, env=_check_env)
            n_steps += sv["steps"]
            n_assert += sv["asserted"]
            n_unev += sum(1 for r in sv["review"] if r["kind"] == "unevidenced")
            n_hollow += sum(1 for r in sv["review"] if r["kind"] == "hollow")
            # SURVEYED AGAINST THE ENVIRONMENT THE REPLAY WOULD HAVE, not
            # this shell's. `--playground` seeds every fixture flow's secret
            # itself (see `_fixture_secret_names`), so reporting them unset
            # here would put "WILL NOT RUN" on every flow CI replays green --
            # a false alarm on the whole corpus, which is the always-on
            # warning #15 priced. A non-fixture flow still gets the real
            # answer, because nothing seeds those.
            lines = survey_render(sv, indent="", with_limit=False)
            print(f"  OK    {lines[0]}")
            for line in lines[1:]:
                print(f"          {line}")
        for line in bad:
            print(line)
        print(f"\n  {ok}/{len(paths)} flow file(s) valid")
        # THE PER-STEP LINES ABOVE ARE THE DATA; THIS IS THE ONLY PLACE IT IS
        # READABLE. Thirty files of review lines scroll past and nothing said
        # how much of the corpus they covered, so "13% of asserted steps have
        # nothing known to be able to fail" was computable and unstated --
        # the same count-is-not-an-inventory shape as #64's tool swap and
        # #67's README table. Still NOT a failure (#68): an unevidenced
        # assertion is not a wrong one. It is the number that says where the
        # corpus is weakest, and a rise in it is a recording getting lazier.
        # HOLLOW AND UNPROVEN ARE NOT THE SAME FACT and a single figure that
        # adds them is the conflation this repo keeps removing (#70's kind
        # split, #37's help= vs error=). HOLLOW is measured: the check had
        # that value BEFORE the step, so the step could do nothing and it
        # would still pass. UNPROVEN is an absence of evidence: the recorder
        # never observed it beforehand, which says nothing about whether it
        # would have failed -- a validation message asserted after a bad
        # submit is unproven and is also one of the strongest checks in the
        # corpus. Reporting one number made 13% look like 13% junk when the
        # measured-vacuous count was 1.
        print("  " + SURVEY_LIMIT)
        if n_steps:
            print(f"  {n_steps} step(s), {n_assert} asserted "
                  f"({n_assert / n_steps:.0%}); "
                  f"{n_hollow} HOLLOW (measured: could pass doing nothing), "
                  f"{n_unev} with no witness either way")
        return 0 if not bad else 1

    # THE PLAYWRIGHT GATE BELONGS BELOW --check-only, NOT ABOVE IT. It used to
    # run first, so `--check-only` -- which opens no browser and exists
    # precisely so a machine without one can still validate every file --
    # printed a SKIP and returned 0. Measured on a fresh clone with no
    # playwright: zero files checked, exit 0, and a line that reads exactly
    # like a healthy skip. That is the failure this flag's own docstring
    # describes, in the flag itself, and CI could never see it because CI
    # installs playwright.
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print("SKIP run_flows: playwright is a TEST-only dependency and is not "
              "installed. Install it or run with --headed under a real Chrome. "
              "(--check-only needs no browser and runs without it.)")
        return 0

    flows = [flow_load(p) for p in paths]
    if args.local_only:
        keep, skipped = [], []
        # THE TEST IS "CAN THIS HARNESS SERVE IT", NOT "IS IT LOOPBACK", and the
        # two came apart the moment a flow was recorded against a DIFFERENT local
        # server. `bench-grocery-add-to-cart` points at localhost:8080
        # (WebPageBench, ~GB and not in this repo): loopback, kept, and then
        # failed on every CI run with "this flow's precondition could not be
        # evaluated" -- which is true, unhelpful, and exactly the class this flag
        # exists to keep out of the build. The flag's own help text said "what CI
        # wants"; what CI can actually provide is the fixture --playground starts,
        # so that is the rule, and a flow needing anything else is SKIPPED with
        # the reason visible rather than failing the build.
        for f, pth in zip(flows, paths):
            ext = [o for o in _origins([f]) if not FIXTURE_RE.match(o)]
            (skipped if ext else keep).append((f, pth, ext))
        for f, _pth, ext in skipped:
            print(f"  SKIP  {f.name:<28} needs {', '.join(ext)} "
                  f"— not a server this harness starts")
        flows = [f for f, _p, _e in keep]
        paths = [p_ for _f, p_, _e in keep]
        if not flows:
            print("\n  no local flows to run")
            return 0
    overrides = json.loads(args.vars) if args.vars else None
    origins = _origins(flows)
    token = args.token or ("ciflows-" + os.urandom(8).hex())

    pg = None
    if args.playground:
        import subprocess
        # STDERR IS KEPT, because a fixture that dies on startup -- port 8787
        # already in use is the common one -- took its reason to /dev/null with
        # it and the run then failed three layers away.
        pg = subprocess.Popen([sys.executable, str(ROOT / "tools" / "saas_playground.py")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        import urllib.request
        # AND THE WAIT IS NOT BEST-EFFORT. This loop tried for ~5s and then fell
        # through whether or not anything was listening, so when the fixture was
        # slow on a cold CI runner the flows ran against NOTHING and the failure
        # read as `ChromeBridge cannot act on about:blank` and `NAVIGATION DID
        # NOT COMMIT` -- both true, neither the cause. Measured: that is exactly
        # how a CI run failed, and the log said nothing about the server.
        up, waited = False, 0.0
        while waited < 30.0:
            if pg.poll() is not None:
                break
            try:
                urllib.request.urlopen(PG_BASE + "/api/state", timeout=0.5)
                up = True
                break
            except Exception:
                await asyncio.sleep(0.2)
                waited += 0.2
        if not up:
            err = ""
            if pg.poll() is not None:
                try:
                    # THE LAST LINE, not the last 400 characters: a traceback's
                    # tail sliced by length lands mid-frame, and the one line
                    # that names the fault (`OSError: [Errno 48] Address
                    # already in use`) is the last one.
                    _raw = (pg.stderr.read() or b"").decode("utf-8", "replace")
                    _lines = [l.strip() for l in _raw.splitlines() if l.strip()]
                    err = _lines[-1][:300] if _lines else ""
                except Exception:
                    pass
            print(f"FAIL: the fixture app never answered on {PG_HOST}:{PG_PORT} after "
                  f"{waited:.0f}s"
                  + (f" — it exited with code {pg.returncode}" if pg.poll() is not None
                     else " — it is still running but not serving")
                  + f". Nothing was replayed. The usual cause is port {PG_PORT} already "
                    "being in use by an earlier run."
                  + (f"\n  its stderr: {err}" if err else ""))
            pg.terminate()
            return 1
        if waited > 2:
            print(f"  fixture app came up after {waited:.1f}s")
        # A known starting state, or the flow's own precondition is measuring
        # whatever the last run left behind.
        _err = _pg_reset(args.chaos)
        if _err:
            print(f"FAIL: {_err}")
            pg.terminate()
            return 1
        if args.chaos:
            print(f"  chaos: {args.chaos}")
        # THE FIXTURE'S OWN SEEDED CREDENTIAL, for every flow that asks for one.
        # Derived from the flows being run rather than named one at a time: the
        # secret's env name is built from the flow name, so a hardcoded list
        # goes stale the moment a second fixture flow is recorded -- which is
        # what #42 deleted `_OBSERVES` for. Only flows pointed AT the fixture
        # are seeded, since nothing else here could be this password.
        for _name in _fixture_secret_names(flows):
            os.environ.setdefault(_name, "demo-pass-1234")

    ms = _load_server()
    bridge = ExtensionBridge(host="127.0.0.1", port=PORT, token=token)
    await bridge.start()
    # The server's own tools talk to whatever _bridge() returns, so point it at
    # the bridge this script owns rather than letting it start a second one.
    ms.STATE["bridge"] = bridge

    results = []
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir="",
            headless=False,
            args=([f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"]
                  + ([] if args.headed else ["--headless=new"])),
            viewport={"width": 1280, "height": 900},
        )
        try:
            sw = (ctx.service_workers[0] if ctx.service_workers
                  else await ctx.wait_for_event("serviceworker", timeout=20000))
            ext_id = sw.url.split("/")[2]
            await _grant(ctx, ext_id, origins, token)
            try:
                await bridge.wait_until_connected(timeout=30)
            except Exception:
                print("FAIL: the extension never connected to the bridge on "
                      f"127.0.0.1:{PORT}. The throwaway profile was seeded with "
                      "host, port and token, so this is the extension failing to "
                      "load or the handshake being refused -- run with --headed "
                      "and open the side panel to see which.")
                return 1

            async def _fresh_tab():
                t = await ms.tabs_create_mcp()
                return (int(json.loads(t)["tabId"]) if t.strip().startswith("{")
                        else int(re.search(r'"tabId":\s*(\d+)', t).group(1)))

            for flow, path in zip(flows, paths):
                # A TAB PER FLOW, for the same reason as the reset above: this
                # created ONE tab before the loop and reused it, so flow N+1
                # began on whatever page flow N left. `run_flow(stop_after=N)`
                # ends mid-flow by design and a failed flow stops wherever it
                # broke, so the leftover state is not even predictable. What has
                # hidden it is that every flow on disk happens to open with a
                # `navigate`, which establishes its own state -- a flow that
                # does not would silently act on the previous flow's page.
                # The two halves of this are deliberate and complementary: this
                # PREVENTS it, and the `path` precondition (OPEN.md 2c) CATCHES
                # it, because a flow whose opening read_page recorded a path now
                # fails before step 1 naming both paths rather than acting on
                # the wrong screen.
                tab_id = await _fresh_tab()
                # A FIXTURE RESET PER FLOW, not per run. Resetting once meant
                # the first mutating flow poisoned every flow after it:
                # acme-create-project adds a project, so acme-nav-badge's
                # recorded `4 rows` met 5 and failed at step 1 -- which is #54's
                # "a mutating flow is not re-runnable in place" one level up,
                # between flows rather than between runs. Each flow gets the
                # state it was recorded against, which is what a per-test
                # fixture means.
                if args.playground:
                    _err = _pg_reset(args.chaos)
                    if _err:
                        # STOP, do not replay. Everything after this point
                        # would assert against an unknown state and fail with
                        # messages about about:blank that name no cause.
                        print(f"  FAIL  {flow.name:<28} fixture reset failed")
                        print(f"        {_err}")
                        results.append({"status": "failed", "flow": flow.name,
                                        "at": 0, "of": len(flow.steps),
                                        "reason": _err, "log": [], "patches": [],
                                        "candidates": [], "seconds": 0.0})
                        break
                # BEFORE the clock starts: this is harness setup, not replay.
                await _match_recorded_viewport(ctx, flow)
                t0 = time.time()
                try:
                    res = await flow_start(flow, tab_id, ms._flow_call,
                                           ms._flow_entries, overrides=overrides,
                                           viewport_fn=ms._flow_viewport)
                except Exception as exc:
                    res = {"status": "failed", "flow": flow.name, "at": 0,
                           "of": len(flow.steps), "reason": f"{type(exc).__name__}: {exc}",
                           "log": [], "patches": [], "candidates": [],
                           "seconds": round(time.time() - t0, 2)}
                results.append(res)
                # Best effort, never fatal: a flow that navigated itself into a
                # tab of its own (#58) leaves this one closable, and a tab that
                # has already gone is not an error worth failing a suite over.
                try:
                    await ms.tabs_close_mcp(tabId=tab_id)
                except Exception:
                    pass
                mark = "PASS" if res["status"] == PASSED else "FAIL"
                print(f"  {mark}  {flow.name:<28} {res['at']}/{res['of']} step(s) "
                      f"in {res['seconds']}s")
                for d in (res.get("drifted") or []):
                    # A pass that matched on a different key than it recorded is
                    # still a pass, and still news: the page's labels moved.
                    # SAME SENTENCE AS mcp_server's run_flow renderer. Two
                    # renderers for one result object had drifted to "; matched"
                    # and " — matched" (#21: one concept, two spellings), so a
                    # reader grepping for the phrase found it under one only.
                    print(f"        step {d['step']} {d['name']}: name "
                          f"{(d.get('was') or {}).get('name')!r} is gone; matched "
                          f"href={(d.get('alt') or {}).get('href')!r}")
                for _pos in (res.get("positional") or []):
                    # A PASS PINNED BY POSITION IS NEWS, and this is the only
                    # place most replays happen. `_positional_note()` goes into
                    # `reason`, which is printed ONLY on a failure -- so the
                    # note shipped and CI never showed it. Same shape as the
                    # drift line above: a pass that is still worth reading.
                    print(f"        {_pos} was pinned by POSITION alone — nothing "
                          f"distinguishes its target from its siblings, so a "
                          f"re-sort, a churning list or a virtualised window "
                          f"moves what it acts on WITHOUT changing the count. A "
                          f"pass is not evidence the right element was acted on.")
                if res["status"] != PASSED:
                    print(f"        {res['reason']}")
        finally:
            await ctx.close()
            await bridge.stop()
            if pg is not None:
                pg.terminate()

    ok = sum(1 for r in results if r["status"] == PASSED)
    print(f"\n  {ok}/{len(results)} flow(s) passed")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
