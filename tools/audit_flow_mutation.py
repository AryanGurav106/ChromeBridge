"""CAN A RECORDED FLOW FAIL? One step at a time, through the real runner.

#68 asked "who re-grades the recorded assertions" and answered it at RECORD
time: `hollow` (the check had the same value before the step) and `unproven`
(nothing was observed beforehand, so there is no evidence it could have
failed). Both are computed by `Recorder.compile` from the live records and
written into `review`.

THIS ASKS THE SAME QUESTION AT REPLAY, END TO END, AND OF THE WHOLE FLOW --
which is a different question in three ways that matter:

  1. #68 reads the RECORDING's observations. This reads the FILE, which is what
     actually replays. A step hand-edited, patched (`record_flow(action=
     "patch")`), merged or re-recorded by an older server carries no review
     line, and `review` is also the one input the runner TRUSTS rather than
     re-derives (`_unevidenced`).
  2. #68 judges a step by ITS OWN checks. A step whose own `expect` is empty
     may still be caught by a LATER step's assertion -- a login that does
     nothing is caught by step 3's row count. "Is this step witnessed" is a
     property of the FLOW, not of the step.
  3. It goes through `runner.start()`, so the refusal markers, the NO EFFECT
     guard, the `_unevidenced` interaction, the precondition and the settle
     window all participate. Principle 13: the record-time classifier and the
     replay are different links, and this project has shipped a feature inert
     behind a green classifier four times.

THE APP MODEL IS THE FLOW FILE. No browser, no fixture, no guess: the only
facts used are observations the recording itself declares. `require` and every
`expect` fold, in order, into a state keyed by what each check LOOKS AT --
`url`, a search pattern, a query selector. `state(k)` is that fold up to but
not including step k, i.e. what the recording says the app looked like just
before step k ran. That makes the baseline arm pass by construction, which is
the control: a harness whose unmutated arm does not pass is measuring itself.

THE MUTATION is "step k did nothing". Its tool is called and answers normally;
the app does not move. Two arms, because a no-op reaches the runner two ways:

  silent     the tool returns ordinary success text. This is the realistic
             case -- a click that landed on the wrong element, a form the
             server rejected, an idempotent action, a value written into a
             field nobody reads. Nothing in the result says anything is wrong.
  noeffect   the tool returns the `NO EFFECT: ` token (#72). The runner has a
             guard for this, and the arm measures its REACH rather than
             re-asserting that it exists.

...and two SCOPES, because "did nothing" propagates and the file cannot say
how far:

  own        only step k's own checks see the frozen state; later steps are
             granted their recorded values. An UPPER bound on detection by
             that one step, and exactly #68's question asked of the file.
  downstream step k and every step after it see the frozen state. The
             realistic model when the step is a precondition for the rest (a
             login, a navigation, opening a modal) and the pessimistic one
             when it is not. A LOWER bound.

THE VERDICT IS FOUR-WAY, and the fourth value is the honest one:

  WITNESSED   the replay FAILED. Something in the flow can see this step.
  SILENT      the replay PASSED while the step did nothing. The defect class.
  UNKNOWN     a check the verdict turned on names something the recording
              never observed BEFORE the step, so the model has no pre-value
              for it. Answering it either way would be a guess, in a probe
              whose whole point is not to make one. This is #68's `unproven`
              re-derived from the file.
  NOCHECK     the step declares no postcondition at all. SILENT by
              construction in the `own` scope, and counted apart from it so
              the two are never pooled.

WHAT THIS DOES NOT MEASURE. Resolution: every target is reduced to a descriptor
that resolves to exactly one synthesised entry, deliberately, because the
resolver has three probes of its own (`audit_flow_resolve`, `audit_record_
witness`, `audit_atoms_safety`) and mixing the two would make a failure
unattributable. Whether the ACTION was correct: this measures only whether the
flow could tell. And it cannot see a check that fails for an unrelated reason
on a real app.

Usage:
    python tools/audit_flow_mutation.py                  # every flow on disk
    python tools/audit_flow_mutation.py --json out.json
    python tools/audit_flow_mutation.py --self-test      # the firing proof
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.flows import runner as R                               # noqa: E402
from core.flows import secrets as _secrets                       # noqa: E402
from core.flows.descriptor import unwitnessed_ordinal            # noqa: E402
from core.flows.model import (Flow, Step, load as load_flow,     # noqa: E402
                              resolve_vars)

WITNESSED, SILENT, UNKNOWN, NOCHECK = "WITNESSED", "SILENT", "UNKNOWN", "NOCHECK"


# --------------------------------------------------------------------------
# The state the flow file declares, and how a check reads it.
# --------------------------------------------------------------------------
def _as_list(v) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


def _skey(s: dict) -> tuple:
    """A search check's identity: the pattern plus the flags that change what
    it matches. Two searches differing only in `css_scope` are two facts."""
    return ("search", s.get("pattern"),
            bool(s.get("regex")), s.get("css_scope") or "",
            bool(s.get("case_sensitive")))


def apply_expect(state: dict, exp: Optional[dict]) -> dict:
    """Fold one `expect` into the state. Later wins, as the recorder does."""
    out = dict(state)
    if not exp:
        return out
    if exp.get("url"):
        out[("url",)] = exp["url"]
    elif exp.get("path"):
        # A path observation fixes the path and nothing else. Kept as its own
        # key so a flow that records `path` and a flow that records `url` are
        # not silently merged into one spelling of a fact neither observed.
        out[("path",)] = exp["path"]
    for s in _as_list(exp.get("search")):
        out[_skey(s)] = 0 if s.get("absent") else max(1, int(s.get("observed") or 1))
    for q in _as_list(exp.get("query")):
        out[("query", q.get("selector"))] = {
            "count": q.get("count") if "count" in q else q.get("min"),
            "text": q.get("text"), "attrs": q.get("attrs") or {},
        }
    return out


def fold(flow: Flow, upto: int) -> dict:
    """The state just before step `upto`, from `require` and expects 0..upto-1."""
    st = apply_expect({}, flow.require)
    for s in flow.steps[:upto]:
        st = apply_expect(st, s.expect)
    return st


def keys_of(exp: Optional[dict]) -> list:
    """Every state key a given `expect` reads."""
    out: list = []
    if not exp:
        return out
    if exp.get("url"):
        out.append(("url",))
    elif exp.get("path"):
        out.append(("path",))
    out += [_skey(s) for s in _as_list(exp.get("search"))]
    out += [("query", q.get("selector")) for q in _as_list(exp.get("query"))]
    return out


# --------------------------------------------------------------------------
# A bridge that answers from a state dict, in the tools' own string contracts.
# --------------------------------------------------------------------------
class Bridge:
    def __init__(self, flow: Flow, frozen_at: Optional[int], scope: str,
                 ret: str):
        self.flow = flow
        self.frozen_at = frozen_at     # the neutralised step, or None
        self.scope = scope             # "own" | "downstream"
        self.ret = ret                 # "silent" | "noeffect"
        self.i = 0                     # set by the harness before each step
        # WHICH SIDE OF THE ACTION THIS QUESTION IS BEING ASKED FROM. The
        # precondition and the resolve-failure notes are asked BEFORE the
        # step's tool runs and must see the state the step starts from; the
        # postcondition is asked after and must see the state it produced.
        # Reading one fold for both made the harness's own baseline fail,
        # which is the control working: a probe whose unmutated arm does not
        # pass is measuring itself.
        self.phase = "pre"
        self.unknown: set = set()      # keys the model had no pre-value for
        self.acted: list = []

    # -- which state answers a question asked while step self.i is running --
    def _state(self) -> dict:
        base = self.i + (1 if self.phase == "post" else 0)
        k = self.frozen_at
        if k is None:
            return fold(self.flow, base)
        if self.scope == "own":
            return fold(self.flow, min(base, k)) if self.i == k \
                else fold(self.flow, base)
        return fold(self.flow, min(base, k)) if self.i >= k \
            else fold(self.flow, base)

    def _get(self, key, recorded):
        st = self._state()
        if key in st:
            return st[key]
        # NO PRE-VALUE. Answer with what was recorded -- the optimistic
        # direction for the flow -- and mark it, so the verdict degrades to
        # UNKNOWN rather than to a SILENT we cannot support.
        self.unknown.add(key)
        return recorded

    async def __call__(self, name: str, inp: dict) -> Any:
        if name == "get_url":
            # ASK THE SAME QUESTION THE CHECK IS ASKING. The first version read
            # ("url",) and, when the fold had no pre-value, FABRICATED
            # `http://flow.test/` -- which never equals a recorded absolute
            # url, so the check failed and the step was reported WITNESSED.
            # That is a probe bug in the FLATTERING direction: it credited four
            # steps with a falsifier the model cannot support. Every other kind
            # goes through `_get`, which answers with the recorded value and
            # marks the key unknown; this one did not (#21, in my own harness).
            st = self._state()
            exp = self._expect_now()
            if exp.get("url") or ("url",) in st:
                url = self._get(("url",), exp.get("url") or "http://flow.test/")
            else:
                p = self._get(("path",), exp.get("path") or "/")
                url = "http://flow.test" + p
            return json.dumps({"url": url, "title": "t"})
        if name == "search_page":
            exp = self._expect_now()
            rec = next((s for s in _as_list((exp or {}).get("search"))
                        if s.get("pattern") == inp.get("pattern")), {})
            hits = self._get(_skey(rec or {"pattern": inp.get("pattern")}),
                             0 if rec.get("absent") else int(rec.get("observed") or 1))
            if not hits:
                return "No match for %r on this page." % inp.get("pattern")
            return "%d match(es) for %r\n  <p ref_1> \"...\"" % (hits, inp.get("pattern"))
        if name == "query_elements":
            sel = inp.get("selector")
            exp = self._expect_now()
            rec = next((q for q in _as_list((exp or {}).get("query"))
                        if q.get("selector") == sel), {})
            cur = self._get(("query", sel),
                            {"count": rec.get("count", rec.get("min", 0)),
                             "text": rec.get("text"), "attrs": rec.get("attrs") or {}})
            n = int(cur.get("count") or 0)
            if not n:
                return "No element matches %r on this page." % sel
            row = "  <div ref_1>"
            if cur.get("text"):
                row += " " + json.dumps(cur["text"], ensure_ascii=False)
            for k, v in (cur.get("attrs") or {}).items():
                row += " %s=%s" % (k, json.dumps(v, ensure_ascii=False))
            return "%d element(s) match %r\n%s" % (n, sel, row)
        # an ACTION. Everything asked after it belongs to the state it made.
        self.acted.append((self.i, name))
        self.phase = "post"
        if name == "tabs_create_mcp":
            return json.dumps({"tabId": 7})
        if self.frozen_at is not None and self.i == self.frozen_at \
                and self.ret == "noeffect":
            return "NO EFFECT: the page did not visibly react to this click."
        return "ok"

    def _expect_now(self) -> dict:
        try:
            return self.flow.steps[self.i].expect or {}
        except Exception:
            return {}


def synth_entries(flow: Flow) -> list:
    """One targetable entry per DISTINCT descriptor the flow names.

    Resolution is deliberately made to succeed: this probe measures whether a
    flow's ASSERTIONS can fail, and the resolver is measured by three probes of
    its own. Mixing them would make a failure unattributable.
    """
    seen: dict = {}
    out: list = []
    n = 0
    for st in flow.steps:
        for t in (st.targets or {}).values():
            d = dict(t.get("full") or t.get("desc") or {})
            k = json.dumps(d, sort_keys=True)
            if k in seen:
                continue
            n += 1
            seen[k] = n
            out.append({"mmid": str(n), "clickable": True,
                        "tag": d.get("tag") or "button", "role": d.get("role") or "",
                        "type": d.get("type") or "", "name": d.get("name") or "",
                        "section": d.get("section") or "",
                        "underHeading": d.get("under") or "",
                        "near": d.get("near") or "", "href": d.get("href") or ""})
    return out


def plain_targets(flow: Flow) -> Flow:
    """Strip the positional machinery so every target resolves to its own
    synthesised entry, and substitute the RECORDED variable defaults.

    Both are stated rather than hidden. Resolution: see `synth_entries` --
    the resolver has three probes of its own and mixing them would make a
    failure unattributable. Variables: `{{name}}` reaching the assertion as
    well as the input is #78's fix and has its own checks (FV7-FV9); leaving
    the placeholder in the MODEL while the runner substitutes it in the CHECK
    would make the harness compare two different strings and report every
    typing step as broken, which is the harness measuring itself.
    """
    sub, _ = resolve_vars({"require": flow.require or {},
                           "steps": [s.expect or {} for s in flow.steps]},
                          dict(flow.vars or {}))
    steps = []
    for n, st in enumerate(flow.steps):
        tg = {}
        for p, t in (st.targets or {}).items():
            d = dict(t.get("full") or t.get("desc") or {})
            tg[p] = {"level": 3, "desc": d, "full": d}
        steps.append(Step(name=st.name, input=json.loads(json.dumps(st.input)),
                          targets=tg, expect=sub["steps"][n],
                          on_fail="fail", note=st.note, review=list(st.review),
                          settle_ms=0))
    return Flow(name=flow.name, origin=flow.origin, vars=dict(flow.vars or {}),
                require=sub["require"], steps=steps,
                recorded_at=flow.recorded_at, viewport=flow.viewport,
                lang=flow.lang)


async def replay(flow: Flow, frozen_at: Optional[int], scope: str,
                 ret: str) -> tuple:
    """-> (status, bridge). The runner, unmodified, over the synthetic app."""
    f = plain_targets(flow)
    ents = synth_entries(f)
    br = Bridge(f, frozen_at, scope, ret)

    async def call(name, inp):
        return await br(name, inp)

    async def entries_fn(tab):
        return ents

    # THE WINDOW IS SHRUNK AND THAT IS SAID OUT LOUD. The state here is
    # deterministic and never changes, so a check that is false stays false and
    # the only thing the window buys is wall clock -- 6s per failing step
    # across ~100 mutations. Nothing about the verdict depends on it.
    old_s, old_p = R.Run.SETTLE_MS, R.Run.POLL_MS
    R.Run.SETTLE_MS, R.Run.POLL_MS = 0, 1
    try:
        run = R.Run(f, 1, call, entries_fn, dict(f.vars or {}))
        _go = run.go

        async def go_tracked(binding=None):
            return await _go(binding)
        # the bridge needs to know which step is running; Run owns `i`
        orig_call = call

        async def call_tracked(name, inp):
            if run.i != br.i:
                br.i, br.phase = run.i, "pre"
            return await orig_call(name, inp)
        run.call = call_tracked
        res = await go_tracked()
    finally:
        R.Run.SETTLE_MS, R.Run.POLL_MS = old_s, old_p
    return res, br


# --------------------------------------------------------------------------
def _stub_secrets(flow: Flow) -> None:
    """Give every `${CHROMEBRIDGE_SECRET:…}` a placeholder for this process.

    A flow that logs in is unreplayable without its credential, and refusing
    to measure those would exclude 12 of 25 files -- every one of this repo's
    own fixture flows -- which is #25's sample problem reached by omission.
    The value is never compared against anything here; only its presence
    decides whether the run gets past `secrets.resolve`.
    """
    import os
    for s in flow.steps:
        for v in json.dumps(s.input, ensure_ascii=False).split('"'):
            if v.startswith(_secrets.PREFIX):
                os.environ.setdefault(v[len(_secrets.PREFIX):].rstrip("}"), "x")


async def audit_flow(path: Path) -> dict:
    flow = load_flow(path)
    _stub_secrets(flow)
    base, _ = await replay(flow, None, "own", "silent")
    rec = {"flow": flow.name, "path": str(path), "steps": len(flow.steps),
           "baseline": base["status"], "require": bool(flow.require), "per_step": []}
    if base["status"] != R.PASSED:
        rec["baseline_reason"] = base["reason"][:300]
        return rec
    for k, st in enumerate(flow.steps):
        row = {"i": k, "name": st.name,
               "has_expect": bool(st.expect),
               "positional": any(unwitnessed_ordinal(t)
                                 for t in (st.targets or {}).values()),
               "stored_unevidenced": any(str(r).startswith("unevidenced:")
                                         for r in (st.review or [])),
               "review": [r.split(":")[0] for r in (st.review or [])]}
        for scope in ("own", "downstream"):
            for ret in ("silent", "noeffect"):
                res, br = await replay(flow, k, scope, ret)
                if res["status"] == R.PASSED:
                    v = NOCHECK if (scope == "own" and not st.expect) else SILENT
                    if v == SILENT and br.unknown:
                        v = UNKNOWN
                else:
                    v = WITNESSED
                row[f"{scope}_{ret}"] = v
                if scope == "own" and ret == "silent":
                    row["reason"] = res.get("reason", "")[:200] \
                        if v == WITNESSED else ""
        rec["per_step"].append(row)
    return rec


def summarise(rows: list) -> dict:
    cells = [r for rec in rows for r in rec["per_step"]]
    out: dict = {"flows": len(rows), "steps": len(cells)}
    for arm in ("own_silent", "own_noeffect", "downstream_silent",
                "downstream_noeffect"):
        c = {v: sum(1 for r in cells if r[arm] == v)
             for v in (WITNESSED, SILENT, UNKNOWN, NOCHECK)}
        out[arm] = c
    # the TOP-CONSEQUENCE cell: a step pinned by position alone that nothing
    # in the flow would notice acting on the wrong element.
    out["positional_steps"] = sum(1 for r in cells if r["positional"])
    out["positional_and_unwitnessed"] = sum(
        1 for r in cells if r["positional"]
        and r["downstream_silent"] in (SILENT, NOCHECK, UNKNOWN))
    # DOES THE STORED `unevidenced:` LINE AGREE WITH THE FILE? The runner's
    # NO EFFECT guard reads that line and does not re-derive it, so a step the
    # file shows to be hollow while the line is absent is a step the guard does
    # not cover. The converse (line present, file shows a check that can fail)
    # over-claims to a human reading `review` and makes the guard fire where a
    # real assertion should have decided.
    withexp = [r for r in cells if r["has_expect"]]
    out["steps_with_expect"] = len(withexp)
    out["unevidenced_line_present"] = sum(1 for r in withexp
                                          if r["stored_unevidenced"])
    out["file_says_unevidenced"] = sum(1 for r in withexp
                                       if r["own_silent"] in (SILENT, UNKNOWN))
    out["guard_disarmed"] = sum(
        1 for r in withexp
        if r["own_silent"] in (SILENT, UNKNOWN) and not r["stored_unevidenced"])
    out["guard_overclaims"] = sum(
        1 for r in withexp
        if r["own_silent"] == WITNESSED and r["stored_unevidenced"])
    per_flow = []
    for rec in rows:
        cs = rec["per_step"]
        if not cs:
            continue
        per_flow.append(sum(1 for r in cs
                            if r["downstream_silent"] == WITNESSED) / len(cs))
    if per_flow:
        out["per_flow_witnessed_median"] = round(statistics.median(per_flow), 4)
        out["per_flow_witnessed_mean"] = round(sum(per_flow) / len(per_flow), 4)
        out["per_flow_witnessed_min"] = round(min(per_flow), 4)
    return out


# --------------------------------------------------------------------------
# THE FIRING PROOF. A zero from a detector nobody has watched fire is worth
# nothing (principle 15), and here the dangerous direction is the opposite:
# a probe that calls everything WITNESSED would report a clean corpus. So the
# proof plants BOTH -- a step whose assertion really does catch a no-op, and a
# step whose assertion is already true before it runs.
# --------------------------------------------------------------------------
SELFTEST = {
    "schema": 1, "name": "selftest", "origin": "http://flow.test",
    "recorded_at": "", "viewport": None,
    "require": {"query": {"selector": "tr", "count": 4}},
    "steps": [
        # 0: WITNESSED -- the row count moves, so a no-op cannot pass.
        {"name": "computer", "input": {"action": "left_click", "ref": "ref_1"},
         "targets": {"ref": {"level": 1,
                             "desc": {"tag": "button", "role": "", "type": "",
                                      "name": "Add"},
                             "full": {"tag": "button", "role": "", "type": "",
                                      "name": "Add", "section": "", "under": ""}}},
         "expect": {"query": {"selector": "tr", "count": 5}}, "on_fail": "fail"},
        # 1: SILENT -- asserts the count it already had.
        {"name": "computer", "input": {"action": "left_click", "ref": "ref_2"},
         "targets": {"ref": {"level": 1,
                             "desc": {"tag": "button", "role": "", "type": "",
                                      "name": "Refresh"},
                             "full": {"tag": "button", "role": "", "type": "",
                                      "name": "Refresh", "section": "",
                                      "under": ""}}},
         "expect": {"query": {"selector": "tr", "count": 5}}, "on_fail": "fail"},
        # 2: NOCHECK -- asserts nothing at all.
        {"name": "computer", "input": {"action": "left_click", "ref": "ref_3"},
         "targets": {"ref": {"level": 1,
                             "desc": {"tag": "button", "role": "", "type": "",
                                      "name": "Close"},
                             "full": {"tag": "button", "role": "", "type": "",
                                      "name": "Close", "section": "", "under": ""}}},
         "expect": {}, "on_fail": "fail"},
        # 3: UNKNOWN -- names a selector the recording never looked at before.
        {"name": "computer", "input": {"action": "left_click", "ref": "ref_4"},
         "targets": {"ref": {"level": 1,
                             "desc": {"tag": "button", "role": "", "type": "",
                                      "name": "Save"},
                             "full": {"tag": "button", "role": "", "type": "",
                                      "name": "Save", "section": "", "under": ""}}},
         "expect": {"query": {"selector": ".toast", "count": 1}}, "on_fail": "fail"},
        # 4: THE CONTROL FOR THE GUARD'S BOUNDARY. Identical to step 1 in every
        # way except that it carries the `unevidenced:` line the recorder would
        # have written. The NO EFFECT guard must fire here and not on step 1,
        # which is the whole of finding B: the runner TRUSTS this line rather
        # than re-deriving it, so a step that lost it is unguarded.
        {"name": "computer", "input": {"action": "left_click", "ref": "ref_5"},
         "targets": {"ref": {"level": 1,
                             "desc": {"tag": "button", "role": "", "type": "",
                                      "name": "Reload"},
                             "full": {"tag": "button", "role": "", "type": "",
                                      "name": "Reload", "section": "",
                                      "under": ""}}},
         "expect": {"query": {"selector": "tr", "count": 5}}, "on_fail": "fail",
         "review": ["unevidenced: every check on this step is hollow or "
                    "unproven, so none of them is known to be able to fail"]},
    ],
}


async def self_test() -> int:
    tmp = Path(ROOT) / "temp"
    tmp.mkdir(exist_ok=True)
    p = tmp / "_flow_mutation_selftest.flow.json"
    p.write_text(json.dumps(SELFTEST), encoding="utf-8")
    try:
        rec = await audit_flow(p)
    finally:
        p.unlink(missing_ok=True)
    want = {0: WITNESSED, 1: SILENT, 2: NOCHECK, 3: UNKNOWN, 4: SILENT}
    # The NO EFFECT guard's exact boundary, and it is the finding rather than
    # an assumption: it fires where the step asserts nothing (2) or carries the
    # recorder's `unevidenced:` line (4), and NOT on an identically hollow step
    # that lost the line (1).
    want_ne = {0: WITNESSED, 1: SILENT, 2: WITNESSED, 3: UNKNOWN, 4: WITNESSED}
    bad = 0
    print("baseline:", rec["baseline"])
    if rec["baseline"] != R.PASSED:
        print("  !! the unmutated arm did not pass, so nothing below means "
              "anything:", rec.get("baseline_reason"))
        return 1
    for r in rec["per_step"]:
        for arm, exp in (("own_silent", want), ("own_noeffect", want_ne)):
            got, w = r[arm], exp[r["i"]]
            ok = got == w
            bad += 0 if ok else 1
            print("  step %d %-9s %-13s=%-9s want=%-9s %s"
                  % (r["i"], r["name"], arm, got, w, "OK" if ok else "<-- WRONG"))
    print("SELF-TEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--flows", default=str(ROOT / "flows"))
    ap.add_argument("--json", default="")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return await self_test()

    paths = sorted(Path(a.flows).glob("*.flow.json"))
    rows = []
    for p in paths:
        try:
            rows.append(await audit_flow(p))
        except Exception as exc:                       # noqa: BLE001
            print("  !! %s: %s: %s" % (p.name, type(exc).__name__, exc))
    print("\n%-34s %5s %s" % ("flow", "steps", "own_silent per step"))
    for rec in rows:
        if rec["baseline"] != R.PASSED:
            print("%-34s  UNUSABLE  %s" % (rec["flow"], rec.get("baseline_reason", "")[:70]))
            continue
        marks = "".join({WITNESSED: ".", SILENT: "S", UNKNOWN: "?",
                         NOCHECK: "-"}[r["own_silent"]] for r in rec["per_step"])
        print("%-34s %5d  %s" % (rec["flow"], rec["steps"], marks))
    print("\n  . WITNESSED   S SILENT   ? UNKNOWN (no pre-value)   - NO ASSERTION\n")
    s = summarise([r for r in rows if r["baseline"] == R.PASSED])
    print(json.dumps(s, indent=2))
    if a.json:
        Path(a.json).write_text(json.dumps(
            {"summary": s, "flows": rows}, indent=2), encoding="utf-8")
        print("\nwrote", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
