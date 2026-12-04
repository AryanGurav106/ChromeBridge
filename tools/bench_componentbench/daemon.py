#!/usr/bin/env python3
"""ComponentBench arm for ChromeBridge: the long-lived half.

WHY A DAEMON AND NOT A SUBAGENT WITH MCP TOOLS
----------------------------------------------
The natural shape is `tools/bench_turns/`: spawn a Claude Code subagent and let
it drive the chromebridge MCP toolset. That is blocked, and the block is the
product working as specified. A subagent inherits THIS session's MCP server,
which is bound to the user's real Chrome, and that profile has not granted
`http://localhost:3002`:

    navigate ERROR: Permission required: ChromeBridge is not allowed to act on
    http://localhost:3002.  [op=navigate sw=u38cb0+17775s]

Measured, not assumed. Granting it is a consent decision only the user can make
in the side panel (PRINCIPLES 20; `background.js` never writes
`bridge_permissions`, and this harness must not either).

So the arm runs where `tools/run_flows.py` and `tools/audit_frames_live.py`
already run: a THROWAWAY Chrome with the real unpacked extension, a bridge on a
port outside every other span, and a profile this process creates and destroys.
Seeding a grant there is what a human does in the panel for a browser that
exists for the length of one run.

The agent is then a Claude Code subagent driving `cb.py` over Bash. What that
costs in fidelity is stated in the pre-registration and must travel with any
number: the OBSERVATION SPACE and the ACTION SPACE are the real ones -- the same
`mcp_server` tool functions, the same extension, the same listing bytes -- but
the tool-CALL ergonomics (JSON schemas, tool descriptions, `instructions=`)
differ from an MCP session. ComponentBench measures the observation space, which
is the half this preserves.

THE TOOLSET IS PINNED, AND THE REASON IS IN THE BENCHMARK
---------------------------------------------------------
`docs/OPEN.md` item 11 names the confound: our surface has escape hatches the
four published arms do not have. Two are specific and measured:

  * `/api/tasks/<canonical_type>` returns `setup_description`, a full prose
    description of the scene -- strictly more than the goal string -- and
    `javascript_tool` can fetch it.
  * the success predicate is a literal in a JS chunk (`if (value === 60)`), and
    an agent that can read its own page's bundle could in principle find it.

So ALLOW is observation + action only. Anything else is refused and COUNTED, and
that count is the fallback rate reported beside every number.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from playwright.async_api import async_playwright      # noqa: E402
from core.bridge.server import ExtensionBridge         # noqa: E402
import run_flows as RF                                 # noqa: E402

EXT = ROOT / "extension"

# Outside the default sweep span (8765-8774), outside run_flows' 8901 and
# audit_frames_live's 8913, so this can never be mistaken for -- or collide
# with -- the user's bridge, the CI one, or the frames probe.
BRIDGE_PORT = 8917
# `RF._grant` seeds the throwaway profile with `RF.PORT`. Reusing the grant
# without rebinding writes 8901 into storage, the extension sweeps a port
# nothing is listening on, and the wait dies on a bare TimeoutError naming
# nothing -- #17's first-run bug, reached by borrowing someone else's constant.
RF.PORT = BRIDGE_PORT

# The published harness runs 1280x720 (docs/evaluation-protocol.md). Matching it
# is a comparability point, not a detail: viewport decides what is below the
# fold, and our listing is viewport-scoped by design (#6, #26).
VIEWPORT = {"width": 1280, "height": 720}

# ---------------------------------------------------------------- the toolset
# Observation and action only. See the module docstring for why.
ALLOW_OBSERVE = {"read_page", "find", "query_elements", "search_page",
                 "get_page_text", "read_interactive_elements"}
ALLOW_ACT = {"computer", "form_input", "fill_form"}
ALLOW = ALLOW_OBSERVE | ALLOW_ACT

# Named so a refusal can say WHY rather than just "no", and so the fallback rate
# distinguishes "reached for an escape hatch" from "typo'd a tool name".
DENY_REASON = {
    "javascript_tool": "can fetch /api/tasks (setup_description) and read the JS "
                       "bundle holding the success predicate",
    "read_network_requests": "can observe the task API exchange",
    "navigate": "the task is one page; navigating away is out of scope",
    "page_tools": "not part of the pinned observation space",
    "call_page_tool": "not part of the pinned observation space",
    "save_as_pdf": "not part of the pinned observation space",
    "accessible_names": "needs a debugger attach the published arms do not have",
}


class Rig:
    """Real extension, real bridge, real MCP tool functions.

    `run_flows`'s launch path, reused rather than re-spelled (PRINCIPLES 17).
    """

    def __init__(self, origins: list[str]):
        self.origins = origins
        self.token = "cbench-" + str(int(time.time()))

    async def __aenter__(self):
        self.ms = RF._load_server()
        self.bridge = ExtensionBridge(host="127.0.0.1", port=BRIDGE_PORT, token=self.token)
        await self.bridge.start()
        self.ms.STATE["bridge"] = self.bridge
        self._pw = async_playwright()
        p = await self._pw.__aenter__()
        self.ctx = await p.chromium.launch_persistent_context(
            user_data_dir="",
            headless=False,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}",
                  "--headless=new"],
            viewport=VIEWPORT,
        )
        sw = (self.ctx.service_workers[0] if self.ctx.service_workers
              else await self.ctx.wait_for_event("serviceworker", timeout=25000))
        self.ext_id = sw.url.split("/")[2]
        await RF._grant(self.ctx, self.ext_id, self.origins, self.token)
        await self.bridge.wait_until_connected(timeout=30)
        return self

    async def __aexit__(self, *a):
        for close in (lambda: self.ctx.close(), lambda: self._pw.__aexit__(*a)):
            try:
                await close()
            except Exception:
                pass
        await self.bridge.stop()

    def tool(self, name: str):
        f = getattr(self.ms, name)
        return f.fn if hasattr(f, "fn") else f

    async def new_tab(self) -> int:
        s = str(await self.tool("tabs_create_mcp")())
        return (int(json.loads(s)["tabId"]) if s.strip().startswith("{")
                else int(re.search(r'"tabId":\s*(\d+)', s).group(1)))


def _as_text(out) -> str:
    """Render whatever an MCP tool function returned as the agent-facing text.

    `computer` answers with a LIST of MCP content objects, not a string, so a
    bare `json.dumps` raises `TypeError: Object of type TextContent is not JSON
    serializable` -- which the first smoke test hit, turning a click that HAD
    landed into an error string. Exactly the shape #90 found in
    `Recorder.after`, which stored `result if isinstance(result, str) else ""`
    and so discarded the result of every `computer` call for the feature's whole
    life. A result-type assumption is the string-contract class (PRINCIPLES 13);
    it is handled once, here, rather than at each call site.
    """
    if isinstance(out, str):
        return out
    if isinstance(out, list):
        parts = []
        for b in out:
            t = getattr(b, "text", None)
            if t is not None:
                parts.append(t)
            elif getattr(b, "type", None) == "image" or getattr(b, "data", None):
                parts.append("[image content omitted: this run measures the listing]")
            else:
                parts.append(str(b))
        return "\n".join(parts)
    t = getattr(out, "text", None)
    if t is not None:
        return t
    try:
        return json.dumps(out, ensure_ascii=False)
    except TypeError:
        return str(out)


class Session:
    """One task episode: a tab, a call budget, and the oracle."""

    def __init__(self, rig: Rig, task_id: str, goal: str, base: str, max_calls: int):
        self.rig, self.task_id, self.goal = rig, task_id, goal
        self.base, self.max_calls = base, max_calls
        self.tab = None
        self.calls = 0            # ALLOWED tool calls -- the headline metric
        self.denied = 0           # escape-hatch reaches -- the fallback rate
        self.denied_names: list[str] = []
        self.success = False
        self.t0 = time.time()
        self.log: list[dict] = []

    async def start(self) -> dict:
        self.tab = await self.rig.new_tab()
        url = f"{self.base}/task/{self.task_id}?mode=benchmark"
        await self.rig.tool("navigate")(url=url, tabId=self.tab)
        painted_ms = await self._await_paint()
        return {"ok": True, "task_id": self.task_id, "goal": self.goal, "url": url,
                "max_calls": self.max_calls, "painted_ms": painted_ms}

    async def _await_paint(self, cap_ms: int = 12000) -> int:
        """Wait for the runner to render before handing control to the agent.

        MEASURED, not assumed: `navigate` returns at DOMContentLoaded, and the
        task runners are `next/dynamic` with `ssr:false`, so the first read
        after it is of an EMPTY document. Our own readiness banner said so
        correctly -- "THE DOM CHANGED 0ms AGO ... 10 network request(s) in
        flight" over "[PAGE APPEARS BLANK]" -- which is #15/#70 working rather
        than a defect.

        Charging the agent a tool call to discover that is a harness artefact,
        not a property of the representation, and it would inflate our call
        count against the published arms, whose runners wait for the page
        themselves. So the daemon absorbs it and these polls are NOT counted.

        MY FIRST VERSION OF THIS WAS WRONG AND THE SMOKE TEST CAUGHT IT: it
        waited for 15 nodes, reported "rendered after 260ms", and `read_page`
        still returned "[PAGE APPEARS BLANK]" while `query_elements` a few
        seconds later found 132 elements and 27 roles. 15 nodes is the Mantine
        style shell, not the component -- a count standing in for an inventory
        (PRINCIPLES 16), in the harness written by someone who had just read it.

        So the test is QUIESCENCE, which carries no opinion about what a control
        is: two consecutive equal node counts, 200ms apart, above a floor. The
        alternative -- asking whether an interactive element exists -- would be a
        second, narrower opinion about what a control is than the collector's,
        and #18 measured that disagreement at 60% of an accuracy gap.
        """
        t0, prev, stable = time.time(), -1, 0
        while (time.time() - t0) * 1000 < cap_ms:
            try:
                r = await self.rig.tool("query_elements")(
                    selector="body *", tabId=self.tab, max_results=1, include_text=False)
                m = re.search(r"(\d+)\s+element\(s\) match", str(r))
                n = int(m.group(1)) if m else -1
                stable = stable + 1 if (n == prev and n >= 25) else 0
                prev = n
                if stable >= 2:
                    return int((time.time() - t0) * 1000)
            except Exception:
                stable = 0
            await asyncio.sleep(0.2)
        return -1                                   # UNKNOWN, never "painted"

    async def oracle(self) -> bool:
        """DOM banner only -- never the agent's self-report.

        Mirrors `benchmark/core/task.py::validate()`, which checks
        `#cb-success-banner` first and reads `chat_messages` never. Oracle polls
        are NOT counted as agent calls: the published harness validates after
        every action too, so counting them would inflate us against it.
        """
        try:
            r = await self.rig.tool("query_elements")(
                selector="#cb-success-banner", tabId=self.tab,
                max_results=1, include_text=False)
            txt = r if isinstance(r, str) else json.dumps(r)
            if re.search(r"No element matches", txt):
                return False
            m = re.search(r"(\d+)\s+element\(s\) match", txt)
            return bool(m and int(m.group(1)) >= 1)
        except Exception:
            return False

    async def call(self, tool: str, args: dict) -> dict:
        # The arm under test is the LISTING. `computer` is allowed because it is
        # how a ref is clicked, but its screenshot/zoom actions return pixels,
        # and an agent with both is a different observation space than the one
        # ComponentBench separates (its published arms are AX-tree vs
        # pixel-only, 83.1% vs 48.9%). Counted as a fallback, like any other
        # reach for a channel this run does not grant.
        act = str((args or {}).get("action", "")).lower()
        if tool == "computer" and act in {"screenshot", "zoom"}:
            self.denied += 1
            self.denied_names.append(f"computer:{act}")
            return {"ok": False, "denied": True,
                    "result": f"REFUSED: `computer(action=\"{act}\")` returns pixels, and this "
                              "run measures the element listing alone. Use read_page / find / "
                              "query_elements / search_page / get_page_text to observe."}
        if tool not in ALLOW:
            self.denied += 1
            self.denied_names.append(tool)
            why = DENY_REASON.get(tool, "not in the pinned observation/action space")
            return {"ok": False, "denied": True,
                    "result": f"REFUSED: `{tool}` is not available in this run -- {why}.\n"
                              f"Available: {', '.join(sorted(ALLOW))}."}
        if self.calls >= self.max_calls:
            return {"ok": False, "result": f"BUDGET EXHAUSTED after {self.calls} calls."}
        self.calls += 1
        args = dict(args or {})
        args["tabId"] = self.tab
        t = time.time()
        try:
            out = await self.rig.tool(tool)(**args)
        except TypeError as e:
            self.calls -= 1       # a bad signature is not an attempt at the task
            return {"ok": False, "result": f"BAD ARGUMENTS for `{tool}`: {e}"}
        except Exception as e:
            out = f"ERROR: {type(e).__name__}: {e}"
        # APPEND BEFORE THE ORACLE, NOT AFTER. The counter is incremented above and
        # the log entry used to be written after `_as_text` and `self.oracle()`, so
        # anything raising in between lost the entry while KEEPING the count --
        # measured on the smoke run as calls=4 against 3 logged, where the missing
        # 4th call is the ACT that flipped `success` to true. The one call that
        # decided the task's outcome was the one absent from the evidence.
        # `success_after` is filled in below so the entry exists either way.
        rec = {"n": self.calls, "tool": tool, "ms": int((time.time() - t) * 1000),
               "args": {k: v for k, v in args.items() if k != "tabId"},
               "success_after": self.success}
        self.log.append(rec)
        text = _as_text(out)
        if not self.success:
            # ASKED AFTER EVERY CALL, AND GIVEN A WINDOW AFTER AN ACTION.
            # It used to be asked once, synchronously, and only after an ACT --
            # so a React re-render that had not painted yet read as "not done",
            # and nothing ever said otherwise, because an observation did not
            # consult the oracle at all. Measured: an agent cleared the search
            # box on call 2, the page rendered its completion banner, and calls
            # 3, 4 and 5 carried that banner's text back to the agent verbatim
            # while `status` still said success:false and no call ever ended
            # with the stop marker. Three of five calls were spent proving by
            # hand what call 2 had already done, and the harness -- not the
            # representation -- put them on our headline metric.
            # Same shape as the flow runner's #55: the recorder observes after
            # the agent has taken a moment, the runner asked instantly. Bounded
            # (2.5s, polled) so it must still BECOME true; an episode that never
            # completes pays it once per action, not per call, because an
            # observation takes the single-shot branch.
            if tool in ALLOW_ACT:
                _deadline = time.time() + 2.5
                while True:
                    self.success = await self.oracle()
                    if self.success or time.time() > _deadline:
                        break
                    await asyncio.sleep(0.15)
            else:
                self.success = await self.oracle()
        rec["success_after"] = self.success
        return {"ok": True, "result": text, "calls": self.calls,
                "success": self.success,
                "note": ("\n\n=== TASK COMPLETE: the success banner is present. Stop now. ==="
                         if self.success else "")}

    def summary(self) -> dict:
        return {"task_id": self.task_id, "success": self.success, "calls": self.calls,
                "denied": self.denied, "denied_names": self.denied_names,
                "wall_s": round(time.time() - self.t0, 2), "log": self.log}


async def serve(rig: Rig, port: int, base: str, goals: dict, max_calls: int, out: Path):
    state: dict = {"sess": None}

    async def handle(reader, writer):
        try:
            line = await reader.readline()
            req = json.loads(line.decode() or "{}")
            cmd = req.get("cmd")
            s: Session | None = state["sess"]
            if cmd == "start":
                tid = req["task_id"]
                if tid not in goals:
                    rep = {"ok": False, "result": f"unknown task_id {tid}"}
                elif s is not None:
                    # ONE SESSION, AND A SECOND `start` REFUSES RATHER THAN
                    # REPLACING IT. The daemon owns one tab, so two concurrent
                    # episodes would drive each other's page -- #39 measured six
                    # parallel agents corrupting each other's tab groups, and the
                    # artefact of a clobbered run is indistinguishable from a bad
                    # result. Refuse and name what is open (PRINCIPLES 24); `end`
                    # clears it, so a crashed episode cannot wedge the daemon.
                    rep = {"ok": False,
                           "result": f"REFUSED: episode `{s.task_id}` is still open "
                                     f"({s.calls} call(s) used). This daemon owns ONE "
                                     f"tab, so episodes are serial. Run `cb.py end` "
                                     f"first -- that closes it and writes its row."}
                else:
                    state["sess"] = Session(rig, tid, goals[tid], base, max_calls)
                    rep = await state["sess"].start()
            elif cmd == "call":
                rep = ({"ok": False, "result": "no task started"} if not s
                       else await s.call(req["tool"], req.get("args") or {}))
            elif cmd == "status":
                # THE GOAL IS RE-PRINTED HERE, and it is not a leak -- the agent
                # is given the goal by `start`. It is here because `start` was
                # its ONLY delivery channel: the page withholds it from the DOM
                # at ?mode=benchmark by design, so one lost or truncated stdout
                # ended an episode with no way back. That happened, and the
                # agent spent its remaining budget correctly refusing to guess
                # rather than writing a lucky false success into the run file.
                rep = ({"ok": False, "result": "no task started"} if not s
                       else {"ok": True, **s.summary(), "goal": s.goal,
                             "log": "(omitted)"})
            elif cmd == "end":
                if not s:
                    rep = {"ok": False, "result": "no task started"}
                else:
                    if not s.success:          # last word is the DOM, not the agent
                        s.success = await s.oracle()
                    rep = {"ok": True, **s.summary()}
                    with out.open("a") as fh:
                        fh.write(json.dumps(rep) + "\n")
                    state["sess"] = None
            elif cmd == "ping":
                rep = {"ok": True, "result": "pong"}
            elif cmd == "quit":
                rep = {"ok": True, "result": "bye"}
            else:
                rep = {"ok": False, "result": f"unknown cmd {cmd!r}"}
            writer.write((json.dumps(rep, ensure_ascii=False) + "\n").encode())
            await writer.drain()
            if cmd == "quit":
                state["quit"] = True
        except Exception as e:
            try:
                writer.write((json.dumps({"ok": False,
                                          "result": f"{type(e).__name__}: {e}"}) + "\n").encode())
                await writer.drain()
            except Exception:
                pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    srv = await asyncio.start_server(handle, "127.0.0.1", port)
    print(f"DAEMON READY port={port} tasks={len(goals)} max_calls={max_calls}", flush=True)
    async with srv:
        while not state.get("quit"):
            await asyncio.sleep(0.4)


def load_goals(gh: Path, subset: Path | None) -> dict:
    """task_id -> browsergym_goal, via the probe's own line reader.

    `tools/audit_componentbench.py` already parses these files without a YAML
    dependency and is cross-checked against an independent source. Importing it
    is one spelling of one concept (PRINCIPLES 17); a second parser here would
    be the thing #21 exists to stop.
    """
    import audit_componentbench as AC
    v1, _ = AC.load_all(gh)
    goals = {t["id"]: t.get("browsergym_goal", "") for t in v1 if t.get("browsergym_goal")}
    if subset:
        want = {t["task_id"] for t in json.loads(subset.read_text())["tasks"]}
        missing = want - set(goals)
        if missing:
            print(f"WARN {len(missing)} subset tasks have no goal: {sorted(missing)[:5]}",
                  file=sys.stderr)
        goals = {k: v for k, v in goals.items() if k in want}
    return goals


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gh", type=Path, required=True, help="ComponentBench checkout")
    ap.add_argument("--subset", type=Path, default=None)
    ap.add_argument("--base", default="http://localhost:3002")
    ap.add_argument("--port", type=int, default=8931)
    ap.add_argument("--max-calls", type=int, default=20,
                    help="published cap is 20 steps (docs/evaluation-protocol.md)")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()

    goals = load_goals(a.gh, a.subset)
    if not goals:
        print("FATAL: no goals loaded", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    origin = re.match(r"^(https?://[^/]+)", a.base).group(1)
    async with Rig([origin]) as rig:
        await serve(rig, a.port, a.base, goals, a.max_calls, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
