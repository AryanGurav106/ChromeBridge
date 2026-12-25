"""Replaying a flow: deterministic by default, the agent only where needed.

THE ESCALATION IS SHAPED BY THIS PROJECT'S ARCHITECTURE, and it comes out
better for it. Stagehand's selfHeal and workflow-use's fallback both call a
model from inside the library. ChromeBridge holds NO LLM key -- Claude Code is
the agent loop -- so "ask the agent" cannot mean an internal model call. It
means the runner STOPS and hands back a precise question with the candidates,
and Claude answers by resuming the run with a binding.

That is strictly more honest than an internal heal: the decision appears in the
transcript, it costs a visible turn, and nothing is re-bound behind the user's
back.

THREE RULES THAT ARE NOT NEGOTIABLE, each paid for by someone else's bug:

  1. A postcondition is checked LIVE on every run and is NEVER healed or
     cached. Midscene caches planning and location and deliberately never
     caches aiAssert/aiQuery; the moment a check can adapt to what it finds,
     the suite cannot fail and is worth less than no suite (#15: a probe that
     never fires looks identical to all settled).
  2. A step that was rebound still has to satisfy the ORIGINAL postcondition.
     Stagehand practitioners' warning is that a self-heal can quietly bind to
     the wrong control; the postcondition is what catches that, so relaxing it
     alongside the heal defeats the only guard there is.
  3. A rebinding PROPOSES a patch; it never edits the flow. ReUseIt's own LLM
     judge agreed with a human at kappa=0.528, and workflow-use calls its
     fallback "currently really bad". The patch diff is also the more useful
     artefact: it IS the report that the frontend moved.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from urllib.parse import urlsplit
from typing import Any, Callable, Optional

from . import secrets
from .descriptor import Unresolved, _candidates, build, resolve, unwitnessed_ordinal
from .model import (NAVIGATIONAL, VAR_RE, Flow, Step, created_tab as _created_tab,
                    resolve_vars, set_ref)
from .recorder import (no_effect, query_first_attrs, query_first_text,
                       query_total, refused, search_hits)

PASSED, FAILED, NEEDS = "passed", "failed", "needs_decision"



def _is_targetable(ref: str, entries: list) -> bool:
    """Is this ref a targetable entry on the page RIGHT NOW?

    The collector's own pool is the declaration; this adds no rule of its own.
    Cross-frame refs keep their `f<frameId>:<n>` spelling on both sides, so a
    plain string compare is exact (#94 made the structured mmid carry the same
    spelling the row prints, for this reason).
    """
    want = str(ref).strip()
    for e in entries or []:
        if str(e.get("mmid") or "").strip() == want:
            return True
    return False


def _candidate_hint(entries: list) -> str:
    """Re-offer what IS on the page, in the same words a pause uses.

    `_candidates` is the pause's own formatter, imported rather than re-spelled
    (PRINCIPLES 17) -- a second spelling here would drift from the one the agent
    saw when the run stopped.
    """
    try:
        rows = _candidates(list(entries or []))
    except Exception:
        return ""
    return ("\n  On the page now:\n    " + "\n    ".join(rows)) if rows else ""


class Unanswerable(Exception):
    """An assertion tool could not answer, so the check never ran.

    NOT a failed assertion, and keeping the two apart is the whole point. A
    failed check is a FACT about the page; this is the absence of one, and
    reporting it as the former is the thing C15 exists to catch.

    MEASURED with a fake bridge, before this existed. Every way a verification
    call can go wrong was handled on the ACT path and on neither VERIFY path:

      the gate refuses search_page   -> "could not read a hit count out of
                                         search_page for 'Welcome' — the
                                         result-string contract moved"
      the user hits PAUSE mid-run    -> the same sentence, after a 6s poll
      the gate refuses get_url       -> "url is 'Permission required:
                                         ChromeBridge is not allowed to act
                                         on …', recorded 'https://…'"
      the bridge drops               -> an UNCAUGHT RuntimeError out of
                                         start(), with no step named, no `at`,
                                         no log and no elapsed — on a flow
                                         whose earlier steps had already
                                         mutated the app

    The first three name a cause nobody verified, and the one they name sends
    a reader hunting for a parser mismatch that does not exist -- `recorder.
    query_total`'s own docstring records this exact sentence being printed for
    a session that expired, and fixed the ZERO case while leaving the REFUSED
    case printing it. The fourth is FR16's defect (an error escaping `start()`
    with a hardcoded `at: 0`) in the two places FR16 did not reach.

    NOT RETRIED inside the settle window. A gate refusal and a kill switch are
    decisions by the user; re-asking for six seconds spends the window on an
    answer that cannot change, and the server's own instructions say not to
    retry a refusal in a loop.
    """
# A PARTIAL run is not a pass. `stop_after` ends the replay deliberately
# with later assertions unchecked, and a caller that saw "passed" would
# read a flow most of which did not execute as a green test.
STOPPED = "stopped_early"

# Live runs, so a resume continues from the stopped step instead of replaying
# the side effects of every step before it.
RUNS: dict = {}


def _flat(s) -> str:
    """One spelling of a rendered string: whitespace runs collapsed.

    HTML collapses them when it paints, so two strings differing only in
    indentation or a line break are the same string on the screen. Used for
    the recorded-text comparison so reflow is tolerated and content is not.
    """
    return " ".join(str(s if s is not None else "").split())


def _as_list(v) -> list:
    """One check or several. A step may assert on several selectors or several
    patterns since #63/D5; files recorded before that carry a bare dict, and
    both shapes read the same way here rather than needing a schema bump."""
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


def _path_of(url: str) -> str:
    """pathname + search, the one spelling `path` checks already use."""
    u = urlsplit(str(url or ""))
    return u.path + (f"?{u.query}" if u.query else "")


class Run:
    def __init__(self, flow: Flow, tab_id: int, call: Callable, entries_fn: Callable,
                 overrides: Optional[dict] = None, viewport_fn: Optional[Callable] = None):
        self.id = "run_" + uuid.uuid4().hex[:8]
        self.flow = flow
        self.tab_id = tab_id
        # THE TAB THE FLOW IS CURRENTLY ACTING IN, which is not always the one it
        # started in. A flow may create a tab mid-run -- `tabs_create_mcp` is
        # already an ACTION (it is in MUTATES) so the recorder keeps it -- and
        # every later step belongs in the tab it made. Forcing `tab_id` on every
        # step meant a recorded `tabs_create_mcp` made a tab that was then
        # ignored, so the flow carried on in the old one: the batch had exactly
        # this defect until #46, with exactly this consequence.
        #
        # It matters beyond tidiness because #56's one VERIFIED recovery from a
        # tab that has lost its trusted-input channel IS a new tab, and a flow
        # could not perform it.
        self.cur_tab = tab_id
        self._last_result = None   # see the raise handler: the fact that is always missing
        self._last_name = ""
        self.call = call
        self.viewport_fn = viewport_fn
        self._env = None
        self.entries_fn = entries_fn
        self.i = 0
        self.stop_after = None    # replay to this step index, then stop (see go())
        # Recorded defaults, overridden per run. A flow that creates a record
        # needs a different name on the second run, and that is an argument
        # rather than a re-record.
        self.vars = dict(flow.vars or {})
        self.vars.update(overrides or {})
        self.checked_require = False
        # WHICH TARGET THE RUN ASKED ABOUT, and the answers it has been given.
        # A step may carry several targets (fill_form names one per field) and
        # only one of them stopped the run; `pending_path` is that one, so a
        # resume answers the question that was asked instead of the first in
        # dict order. `bound` persists each answer, so a step with TWO
        # ambiguous fields can be resumed twice -- without it the second
        # escalation silently discarded the first binding.
        self.pending_path: Optional[str] = None
        self.bound: dict = {}
        # WHERE THE PRECONDITION IS ASKED: after the flow's own leading
        # navigation, because that is where the recorder observed it. Derived
        # from the steps rather than stored, so there is no field to keep in
        # sync with the recorder.
        self._require_at = next(
            (n for n, st in enumerate(flow.steps) if st.name not in NAVIGATIONAL),
            len(flow.steps))
        self.log: list = []
        self.patches: list = []
        # Steps that resolved on their DECLARED DESTINATION after the recorded
        # descriptor stopped matching (#61). Not a rebind -- no decision was
        # asked for and nothing was guessed -- but not a clean pass either, so
        # it is reported separately from both.
        self.drifted: list = []
        # Steps that bound to the right element at the WRONG index, because the
        # list they sit in was re-sorted (#P1). Reported through `reason`,
        # which every status already renders, rather than through `drifted` --
        # that one's renderer is specific to the href fallback and would print
        # "matched href=None".
        self.moved: list = []
        self._last_entries: list = []
        self.started = time.time()
        # Accumulated EXECUTION time, not wall time. A paused run waits for a
        # human (or an agent turn), and billing that to the flow turns the one
        # number people will quote -- "it replays in 0.25s" -- into whatever
        # the reviewer had for lunch. Measured live: a resumed run reported
        # 8.59s for 0.3s of work.
        self.elapsed = 0.0

    # ------------------------------------------------------------------
    async def go(self, binding: Optional[str] = None) -> dict:
        """Run from the current step. `binding` answers the question that stopped us."""
        self._t0 = time.time()

        # A FLOW WITH NO STEPS REPORTED **PASSED**, which is a false green in a
        # test runner and the worst direction there is. It is not hypothetical:
        # `compile()` drops a step it cannot describe, a step addressed by CSS
        # selector carrying a typed value, a call that errored and a call whose
        # tool said it did not act -- so a recording where every one of those
        # applied produced an empty flow, saved it, and replayed it green for
        # ever. Measured before this existed: `start(Flow(steps=[]), ...)` ->
        # `passed 0/0` with an empty reason.
        #
        # Checked here rather than at LOAD because the file is not the only way
        # to reach it: `compile()` builds the object directly, and the runner is
        # where "did this test actually run" is decided.
        if not self.flow.steps:
            return self._stop(FAILED,
                              "this flow has NO steps, so replaying it asserts "
                              "nothing and reporting it as a pass would be a false "
                              "green. A recording compiles to nothing when every "
                              "call errored, was refused, or named a ref that could "
                              "not be described — record_flow(action=\"stop\") names "
                              "which. Re-record it.")

        # EVERY VARIABLE THE WHOLE FLOW NEEDS, ASKED BEFORE ANY STEP RUNS.
        #
        # The per-step check below is a backstop and used to be the ONLY one,
        # so a variable a LATE step needs was discovered at that step -- after
        # everything in front of it had already dispatched. Measured on a
        # three-step flow whose last step references an unset name: status
        # failed at 2 of 3, with TWO navigations already sent. On a real flow
        # those two are a login and a record creation, so the app was mutated
        # and the run then failed for a reason that needed no browser at all.
        #
        # Knowable from the FILE plus the overrides, which is what makes it a
        # pre-flight rather than a guess -- the same shape as #32's batch
        # pre-flight, where a typo at index 3 used to be found after 0-2 had
        # run. Guarded on i == 0 so a RESUME does not re-report what it has
        # already acted past; `go()` is re-entered there with i > 0.
        if self.i == 0:
            need: dict = {}
            for n, st in enumerate(self.flow.steps):
                for nm in self._missing_vars(st.input, st.targets, st.expect):
                    need.setdefault(nm, []).append(n)
            if need:
                where = "; ".join(
                    f"{nm} (step{'s' if len(ns) > 1 else ''} "
                    f"{', '.join(str(x) for x in ns)})"
                    for nm, ns in sorted(need.items()))
                return self._stop(FAILED,
                                  self._no_value(sorted(need), "this flow")
                                  + f" NOTHING has run. Needed by: {where}.")

            # AND THE SECRETS, in the same breath, because they are the same
            # question asked of a different store and splitting them would be
            # one concept with two spellings (rule 17). Measured identically:
            # an unset secret was caught at ITS step, so a login flow navigated
            # to the app and then died on a password it could have known was
            # missing before it opened a tab. This is the worse of the two in
            # practice, since a login is what the first steps of a real flow
            # DO. Names only the environment variable, never a value.
            lack: dict = {}
            for n, st in enumerate(self.flow.steps):
                _, miss = secrets.resolve(st.input)
                for nm in miss:
                    lack.setdefault(nm, []).append(n)
            if lack:
                where = "; ".join(
                    f"{nm} (step{'s' if len(ns) > 1 else ''} "
                    f"{', '.join(str(x) for x in sorted(set(ns)))})"
                    for nm, ns in sorted(lack.items()))
                return self._stop(FAILED,
                                  secrets.missing_message(sorted(lack),
                                                          "this flow")
                                  + f" NOTHING has run. Needed by: {where}.")

        while self.i < len(self.flow.steps):
            # STOP AFTER STEP N, FOR INTERROGATING THE PAGE MID-FLOW.
            #
            # Built for a measurement that could not otherwise be taken: the
            # prose/table half of sufficiency needs the page AS IT IS at the
            # step before the answer, and a static load of the same url cannot
            # produce it -- a validation message or a search result does not
            # exist until the interaction has run. Measured: 0 of eval 4's 22
            # tasks are answerable without interacting, so every static probe
            # of that label set measures nothing (`measure_text_sufficiency.py`
            # carries the full negative).
            #
            # It is a PARTIAL run, not a pass: the flow's later assertions
            # never ran, so it reports `stopped_early` and a status of its own
            # rather than PASSED, or a caller would read "passed" for a flow
            # most of which did not execute.
            if self.stop_after is not None and self.i > self.stop_after:
                r = self._stop(PASSED, f"stopped after step {self.stop_after} "
                                       f"as asked; {len(self.flow.steps) - self.i} "
                                       f"later step(s) did NOT run, so their "
                                       f"assertions have not been checked")
                r["status"] = STOPPED
                r["stopped_early"] = True
                r["ran"] = self.i
                r["total"] = len(self.flow.steps)
                return r
            step = self.flow.steps[self.i]

            # THE PRECONDITION, BEFORE THE FLOW CHANGES ANYTHING. Without it a
            # flow pointed at the wrong starting state fails deep inside with a
            # message about one element -- measured live, a flow that begins at
            # a login page was run while already signed in, and step 1 reported
            # "no element matches tag='button' name='Sign in'", which describes
            # the symptom of being on a page the flow never expected.
            #
            # CHECKED AFTER THE NAVIGATIONAL PREFIX, not before step 0. The
            # state a flow expects is the state it finds once it has got itself
            # to the app, and `tabs_create_mcp`/`navigate` are how it gets
            # there; asking before them would ask about `about:blank`. The
            # position is derived from the flow's own leading steps rather than
            # stored, so no new field has to be kept in sync (rule 14 is about
            # fields that need both halves -- this one needs neither).
            #
            # Through `_await_checks`, so it gets the same bounded window a
            # postcondition and a target get. Asking once was #55's defect in
            # its third site: on an SPA that paints 400ms in, the flow failed
            # before step 0 while the app was merely still rendering.
            if not self.checked_require and self.i >= self._require_at:
                self.checked_require = True
                miss = self._missing_vars(self.flow.require)
                if miss:
                    return self._stop(FAILED, self._no_value(miss, "this flow's "
                                                             "precondition"))
                # AND THE MARGIN FOLLOWS THE CHECKS. `settle_ms` on the last
                # navigational step is the time the recording measured for
                # exactly these checks to hold -- they used to be that step's
                # postcondition. Leaving it behind would hold a slow app to the
                # plain default for the one assertion that runs before it has
                # finished painting (#60).
                try:
                    bad = await self._await_checks(
                        self.flow.require,
                        self.flow.steps[self._require_at - 1].settle_ms
                        if self._require_at > 0 else 0)
                except Unanswerable as exc:
                    return self._stop(FAILED,
                                      f"this flow's precondition could not be "
                                      f"evaluated, so whether the app is in the "
                                      f"state it starts from is UNKNOWN — nothing "
                                      f"has run.\n  {exc}")
                if bad:
                    ran = ("Nothing was run." if self._require_at == 0 else
                           f"Only the {self._require_at} navigation step(s) in "
                           f"front of it ran.")
                    return self._stop(FAILED,
                                      f"the app is not in the state this flow starts "
                                      # `bad` is a SENTENCE and may already end
                                      # in one of its own ("…does render more
                                      # now."), which read as "now.. Stopped".
                                      # Measured live replaying a flow twice
                                      # against a real app.
                                      f"from: {bad.rstrip('.')}. Stopped before step {self.i} "
                                      f"({step.name}). {ran}")
            # A TARGET GETS THE SAME WINDOW A POSTCONDITION DOES.
            #
            # #55 gave postconditions a bounded window to BECOME true and left
            # resolution asking once, which is the wrong half for a real app:
            # measured on a live SPA, step 1 failed on `name='Records 38'`
            # because mid-render the tab's accessible name is still "Records"
            # -- the count had not arrived yet. The control was not missing, it
            # was not there YET, and one attempt reports those identically.
            #
            # Same bound, same poll and the same reasoning as `_check`: nothing
            # is weakened, since the target must still resolve and within the
            # bound, and a genuinely absent control still fails, just later.
            # `_bind` re-fetches the entries on each attempt, so this is a retry
            # rather than a sleep over one stale snapshot.
            #
            # AND IT GETS `settle_ms` TOO. That margin is the time this app
            # demonstrated it needed at record time (#60), and it was being
            # added to the POSTCONDITION window only -- so a step that recorded
            # 13s got 19s for its assertions and 6s for the control it has to
            # click first. #59's live failure WAS target resolution on a slow
            # SPA, which makes this the half likelier to bite.
            # EVERY VARIABLE THIS STEP NEEDS, ASKED ONCE AND BEFORE ANYTHING
            # HAPPENS. It used to be asked of the INPUT alone, and after the
            # target had already been resolved -- so a `{{name}}` in an
            # assertion was resolved with the missing names DISCARDED and the
            # placeholder was then searched for LITERALLY (measured:
            # `search_page("{{nope}}")`, which fails confusingly or, on a page
            # that happens to contain it, passes), and one in a TARGET was not
            # substituted at all. Three places, one question; asking it here
            # also stops a flow with a typo'd variable from spending a settle
            # window and then acting.
            miss = self._missing_vars(step.input, step.targets, step.expect)
            if miss:
                return self._stop(FAILED, f"step {self.i} ({step.name}): "
                                  + self._no_value(miss, "this step"))

            deadline = time.time() + (self.SETTLE_MS + (step.settle_ms or 0)) / 1000.0
            unresolved = None
            while True:
                try:
                    # THE RECORDED DESCRIPTOR GETS ITS WHOLE WINDOW FIRST, and
                    # the declared destination is not offered inside it. Found
                    # live on the first real-app run of the fallback: the step
                    # resolved on href in 3.87s and reported the name had moved
                    # from 'Records 43' to 'Records' -- which is not a drift
                    # at all, it is the badge not having rendered yet, and the
                    # proposed patch would have written the MID-RENDER name into
                    # the flow. "Not there yet" and "the label changed" are
                    # exactly the two things #59 added this window to tell
                    # apart, and offering the alternate on the first attempt
                    # collapsed them again one entry later.
                    inp, healed = await self._bind(step, binding, allow_alt=False)
                    unresolved = None
                    break
                except Unresolved as exc:
                    unresolved = exc
                    if time.time() >= deadline:
                        break
                    await asyncio.sleep(self.POLL_MS / 1000.0)
                except Exception as exc:
                    # READING THE PAGE CAN FAIL FOR REASONS THAT ARE NOT THE
                    # TARGET. Only Unresolved was caught, so a bridge or gate
                    # error escaped `start()` entirely and the caller reported
                    # it with a hardcoded at:0 — measured on a CI run, where a
                    # navigate that did not commit left the tab at about:blank
                    # and the run surfaced `cannot act on about:blank
                    # [op=get_interactive_elements]` with no step named and a
                    # step count of 0/4, two steps after the actual cause. The
                    # step is named now, and the preceding step's result is
                    # already in the log, which is what points at the navigate.
                    return self._stop(FAILED,
                                      f"step {self.i} ({step.name}): could not read "
                                      f"the page to resolve its target — {exc}")
            if unresolved is not None:
                # The window is spent and the recorded descriptor never matched.
                # NOW the name really has changed, so ask the destination.
                try:
                    inp, healed = await self._bind(step, binding, allow_alt=True)
                    unresolved = None
                except Unresolved:
                    pass
            if unresolved is not None:
                # WHICH target the agent is being asked about. Without this the
                # answer went to whichever target happened to come first.
                self.pending_path = unresolved.path
                why = unresolved.reason + self._surface_note() \
                    + await self._location_note() \
                    + await self._viewport_note() + await self._lang_note()
                if len(step.targets) > 1 and unresolved.path:
                    why += (f" (this step names {len(step.targets)} targets; the "
                            f"one that could not be resolved is {unresolved.path!r}, "
                            f"and a binding answers THAT one)")
                # The enum is validated at LOAD (model.ON_FAIL), so there is
                # no third value to fall through here. There used to be:
                # "heal" was declared, never written, never branched on, and a
                # flow asking for it got "ask" in silence.
                if step.on_fail == "fail":
                    return self._stop(FAILED, f"step {self.i} ({step.name}): {why}",
                                      candidates=unresolved.candidates)
                return self._stop(NEEDS, why, candidates=unresolved.candidates)
            binding, self.pending_path = None, None

            # VARIABLES FIRST, then secrets -- a variable is an ordinary
            # parameter and may be printed; a secret may not, so it is resolved
            # last and exists only for this one call.
            inp, _ = resolve_vars(inp, self.vars)
            inp, missing = secrets.resolve(inp)
            if missing:
                return self._stop(FAILED,
                                  f"step {self.i} ({step.name}): "
                                  + secrets.missing_message(missing))

            inp["tabId"] = self.cur_tab
            try:
                result = await self.call(step.name, inp)
            except Exception as exc:
                # WHAT THE STEP BEFORE SAID IS THE FACT THAT IS ALWAYS MISSING.
                # A CI-only failure read `step 1 (javascript_tool) raised:
                # ChromeBridge cannot act on about:blank` after step 0, a
                # navigate, had PASSED -- and `inp["tabId"]` is set from
                # `self.cur_tab` on every step, so both ran in the same tab and
                # the obvious wrong-tab theory was already excluded. That leaves
                # "navigate reported a commit that did not happen" (#40's class)
                # against "the page went away afterwards", and nothing in the
                # output could tell them apart, because the previous step's
                # result was never kept. Unreproducible locally over 12/12 on a
                # faithful full-arm run, so per #50 it is not guessed at -- it
                # is made to leave a trace. Costs one string on the failure path
                # and nothing on a passing run.
                _prev = ""
                if self.i and self._last_result is not None:
                    _prev = (f"  [step {self.i - 1} ({self._last_name}) had"
                             f" returned: {str(self._last_result)[:220]}]")
                return self._stop(FAILED,
                                  f"step {self.i} ({step.name}) raised: {exc}"
                                  + _prev)
            self._last_result, self._last_name = result, step.name

            # A TOOL THAT SAID IT DID NOT ACT STOPS THE FLOW HERE, rather than
            # being left for a postcondition that may not exist. None of these
            # raise -- the call succeeds and returns a string saying nothing
            # happened -- so until now a dead click left the run PASSING unless
            # some later assertion happened to catch it. The tool's own words
            # already carry the cause and the recovery; repeating them beats
            # reporting `counted 0, recorded 5` two steps later (#33).
            _ref = refused(result)
            if _ref:
                return self._stop(FAILED,
                                  f"step {self.i} ({step.name}) reported that it did "
                                  f"NOT act — the flow stopped rather than asserting "
                                  f"against a page nothing was done to.\n  the tool "
                                  f"said: {str(result).strip()[:400]}")

            # ...AND A STEP THAT ASSERTS NOTHING CANNOT CATCH A DEAD CLICK ON
            # ITS OWN. The extension compares URL, DOM and text around the
            # dispatch and says so when none of them moved; with no
            # postcondition there was nothing else to notice, so the step
            # passed. 23% of the steps in this repo's own flows are in that
            # population.
            #
            # Gated on `not step.expect` deliberately: "no DETECTABLE effect"
            # is not "no effect" -- a native select opening, a focus change, a
            # canvas repaint all produce it -- so where a real assertion
            # exists it is the better judge and gets to decide.
            #
            # ...AND A STEP WHOSE EVERY CHECK IS UNEVIDENCED IS IN THE SAME
            # POSITION AS ONE WITH NO CHECKS. `not step.expect` is false for a
            # hollow assertion -- it is a truthy dict -- so this guard skipped
            # exactly the population #57 and #68 were built to find: a check
            # that was already true before the step, or that nothing was ever
            # observed to contradict. The recorder marks that case at record
            # time (`unevidenced:` in `review`), so this reads a decided fact
            # rather than re-deriving it from prose.
            _unevidenced = any(str(r).startswith("unevidenced:")
                               for r in (getattr(step, "review", None) or []))
            if (not step.expect or _unevidenced) and no_effect(result):
                _why = ("this step asserts nothing" if not step.expect else
                        "every check on this step is hollow or unproven, so none of "
                        "them is known to be able to fail")
                return self._stop(FAILED,
                                  f"step {self.i} ({step.name}) reported NO DETECTABLE "
                                  f"EFFECT and {_why}, so there is "
                                  f"nothing else that could have caught it. The element "
                                  f"may be disabled, covered, or wired to handlers that "
                                  f"synthetic events do not reach; the click may also "
                                  f"have done something this comparison cannot see, in "
                                  f"which case re-record the step with an assertion "
                                  f"after it.\n  the tool said: "
                                  f"{str(result).strip()[:400]}")

            # A TAB THIS FLOW JUST MADE IS THE TAB THIS FLOW MEANT -- the same
            # rule browser_batch threads (#46), and deliberately the same shape:
            # only `tabs_create_mcp` sets it, because it returns exactly one id
            # it just created, where `tabs_context_mcp` returns the whole group
            # and choosing among several would be a guess.
            if step.name == "tabs_create_mcp":
                made = _created_tab(result)
                if made is None:
                    return self._stop(FAILED,
                                      f"step {self.i} (tabs_create_mcp): no tab id came "
                                      f"back, so every later step would have run in the "
                                      f"previous tab without saying so.")
                self.cur_tab = made

            try:
                bad = await self._check(step)
            except Unanswerable as exc:
                # THE STEP ALREADY RAN. Saying which one, and that its
                # postcondition was never evaluated, is the difference between
                # this and the uncaught traceback it replaces -- on a flow that
                # mutates, "how far did it get" is the first question.
                return self._stop(FAILED,
                                  f"step {self.i} ({step.name}) RAN, and its "
                                  f"postcondition could not be evaluated, so "
                                  f"whether it worked is UNKNOWN.\n  {exc}")
            if bad:
                # NOT escalated, on purpose. A failed postcondition is the
                # RESULT of the run, not an obstacle to getting through it.
                return self._stop(FAILED, f"step {self.i} ({step.name}): {bad}")

            self.log.append({"step": self.i, "name": step.name, "ok": True,
                             "healed": healed,
                             "asserted": sorted(step.expect) or None})
            self.i += 1

        return self._stop(PASSED, " ".join(
            x for x in (self._moved_note(), self._positional_note()) if x))

    def _missing_vars(self, *objs) -> list:
        """Every {{name}} in these that this run has no value for."""
        out: list = []
        for o in objs:
            _, m = resolve_vars(o or {}, self.vars)
            out += m
        return sorted(set(out))

    @staticmethod
    def _no_value(missing: list, where: str) -> str:
        return (f"{where} references {', '.join(missing)}, which has no "
                f"recorded or supplied value — pass it to run_flow, or "
                f"re-record. Nothing was "
                f"substituted, so the placeholder would have been typed, searched "
                f"for or looked up as written.")

    def _positional_note(self) -> str:
        """Steps that PASSED while pinned by position alone, said at replay.

        THE RECORDER ALREADY KNOWS THIS AND THE RUNNER NEVER SAID IT. #72/#83
        leave ~53% of ordinal-bearing descriptors with nothing to witness them,
        and the recorder writes a `positional:` review line naming the three
        mechanisms that break one without a user — a re-sort, CHURN, and a
        VIRTUALISED list, where the crowd is the rendered WINDOW so the
        composition check (`len(hits) != of`) can never fire at all. That line
        is in the file, where a reviewer reading a diff sees it. It was NOT in
        the run, which is the one moment a reader is asking "did this do what I
        think it did".

        A REFUSAL WAS MEASURED AND REJECTED FIRST, which is why this is a note.
        `tools/audit_scroll_window.py` over 96 frozen sites: 854 tied crowds,
        135 unwitnessed, 8 inside a declared `overflow:auto|scroll` ancestor
        with overflowing content — 5.9% of the unwitnessed population, i.e.
        under 1% of all descriptors, for three halves of plumbing across the
        extension, the descriptor and the runner. (The first reading, on 19
        sites, said 16.7% and would have justified building it. Running wider
        before acting is the only thing that caught that.)

        So this costs NOTHING — no collector field, no round trip, no
        threshold, no new vocabulary. It reads a decided fact off the step the
        same way the `unevidenced:` guard above does, and it converts "the
        replay acted on position and said nothing" into "the replay acted on
        position and said so".

        Silent when no step carries one, which is what keeps it from being the
        always-on warning #15 priced.
        """
        # THE STORED LINE IS RE-CHECKED, NOT TRUSTED. A `positional:` review line
        # records what was true WHEN THE FLOW WAS RECORDED, and a flow written
        # before the content witness existed carries one on a step that the
        # witness now resolves. Measured on `live-atoms-resort.flow.json`: its
        # step 2 carries the line AND `atoms=['Acme Ltd','INV-1001']`, and
        # `unwitnessed_ordinal()` returns False for that target -- so reporting
        # it would announce "pinned by POSITION alone" about a step that is
        # witnessed, which is the #15 noise FR28b's control exists to prevent,
        # arriving through the file instead of through the code.
        #
        # Asking the descriptor directly also makes this self-correcting for
        # every flow already on disk rather than only for re-recorded ones.
        hits = []
        for n, st in enumerate(self.flow.steps):
            _flagged = any(str(r).startswith("positional:")
                           for r in (getattr(st, "review", None) or []))
            if not _flagged:
                continue
            if not any(unwitnessed_ordinal(t) for t in (st.targets or {}).values()):
                continue
            hits.append(f"step {n} ({st.name})")
        self._positional = list(hits)
        if not hits:
            return ""
        return (f'{len(hits)} step(s) were pinned by POSITION alone and passed: '
                f'{", ".join(hits)}. Nothing distinguishes their target from its '
                f'siblings, so a re-sort, a churning list, or a virtualised '
                f'window moves what they act on WITHOUT changing the count — '
                f'which is the one thing this runner checks. A pass here is not '
                f'evidence the right element was acted on. The `positional:` '
                f'line on those steps in the flow file says which.')

    def _moved_note(self) -> str:
        if not self.moved:
            return ""
        bits = ", ".join(f'step {m["step"]} {m["name"]} {m["path"]} '
                         f'({m["was"]} -> {m["now"]})' for m in self.moved)
        return (f'{len(self.moved)} step(s) found their element at a DIFFERENT '
                f'position than the recording did, and bound to it because what '
                f'identifies it still names exactly one element: {bits}. The list '
                f'these sit in has been re-sorted or had rows added and removed. '
                f'Nothing was guessed, and the ordinal in the file is now stale — '
                f'the proposed patch below updates it.')

    async def _live_env(self) -> Optional[dict]:
        """The live page's viewport AND declared language, fetched ONCE.

        Both notes below read it, so a failing step pays one round trip between
        them rather than one each (#38). Cached for the run: a flow that fails
        twice is failing on the same page.
        """
        if self._env is not None:
            return self._env or None
        if not self.viewport_fn:
            self._env = {}
            return None
        try:
            self._env = await self.viewport_fn(self.cur_tab) or {}
        except Exception:
            self._env = {}
        return self._env or None

    async def _lang_note(self) -> str:
        """Name a LANGUAGE difference, on the same terms as the size one.

        The descriptor's identity rung IS the accessible name, so a localised
        render invalidates every step at once -- the playground's `ja` chaos
        flag comments that "the whole descriptor design rests on the accessible
        name". Measured: a target recorded as name='Sign in', replayed against
        a Japanese render, reported "no element on the page matches this step's
        target" and nothing else, while the SAME failure at a different window
        width appended a cause. The page DECLARES the fact in <html lang>; the
        recorded half simply did not exist.

        Same three rules as `_viewport_note`: no threshold (any difference is
        reported, because "material" would be a chosen number), only on a
        resolve FAILURE where the reader is already looking for causes, and
        a CAUSE rather than a diagnosis -- a page can be translated without
        every name moving, and a name can move for other reasons (#33).

        Compared on the PRIMARY SUBTAG only. BCP 47 says `en-GB` and `en-US`
        are both English, and a region change does not retranslate a UI, so
        comparing the full tag would fire on a page that merely switched
        locale -- the noise #15 priced, and the same mistake the HEIGHT half of
        the viewport note made before #59 corrected it.
        """
        rec = (self.flow.lang or "").strip()
        if not rec:
            return ""
        live = await self._live_env()
        now = str((live or {}).get("lang") or "").strip()
        if not now:
            return ""
        base = lambda t: t.lower().replace("_", "-").split("-")[0]
        if base(now) == base(rec):
            return ""
        return (f" The page also declares a different LANGUAGE than when this was "
                f"recorded: <html lang=\"{now}\"> now against \"{rec}\" then. A "
                f"target is matched on its accessible NAME, so a translated render "
                f"invalidates every step at once; re-record against this language, "
                f"or switch the app back.")

    def _recorded_location(self) -> str:
        """The path the RECORDING was on when it performed the current step.

        OBSERVED locations only: the nearest preceding step's `expect.url` /
        `expect.path`, or the flow's `require`, which is the landing state.
        Nothing is derived from the live page, so this is what the recording
        claims rather than a guess.

        A `navigate` ENDS the scan and contributes NOTHING ITSELF, and the
        second half of that was a defect of mine caught by running the chaos
        arm rather than by reading. The first version also read the navigate's
        own url as a fallback -- which is an INTENT, not an observation. On
        `acme-nav-badge` (`navigate("/logout")`, and /logout redirects to
        /login) a genuine failure three steps later was decorated with

            The tab is also at a different PATH than the recording was when it
            performed this step: 'http://127.0.0.1:8787/login' now against
            '/logout' then

        -- a false cause, on a flow that was doing exactly what it recorded,
        and it would fire on every login flow, every canonical redirect and
        every trailing-slash rewrite. Principle 6, inside the note written to
        serve principle 6. A navigate still TERMINATES the scan, because an
        earlier step's location describes a page this flow has since left.
        """
        for st in reversed(self.flow.steps[:self.i]):
            exp, _ = resolve_vars(st.expect or {}, self.vars)
            for k in ("url", "path"):
                if exp.get(k):
                    return _path_of(exp[k])
            if st.name in NAVIGATIONAL:
                return ""
        req, _ = resolve_vars(self.flow.require or {}, self.vars)
        for k in ("url", "path"):
            if req.get(k):
                return _path_of(req[k])
        return ""

    async def _location_note(self) -> str:
        """Name the page the tab is actually on, when it is not the recorded one.

        THE REALISTIC OVERNIGHT FAILURE is a session that expires mid-flow: the
        app answers every later request with its sign-in page, at a 200 and a
        plausible url, and the step that fails reports *"no element on the page
        matches this step's target: tag='button' name='Delete record'"* -- true,
        and a description of the symptom rather than the cause. The same
        sentence covers a redirect, a navigation that did not commit (#40), and
        a flow started from the wrong place.

        The fact is DECLARED on both sides: the recording says where it was
        (`_recorded_location`) and `get_url` says where the tab is. Reported as
        a CAUSE among causes, never as a diagnosis (principle 6) -- a page can
        legitimately redirect without the step being wrong.

        Through `get_url` rather than the fingerprint `_live_env` uses, for a
        reason that matters precisely here: `get_url` is ungated and injects
        nothing into the page, so it keeps answering when the page's main thread
        is blocked by a dialog -- which is one of the states in which a resolve
        failure is most confusing. Asked only on the failure path, so a passing
        flow pays nothing (#38).
        """
        want = self._recorded_location()
        if not want:
            return ""
        try:
            res = await self.call("get_url", {"tabId": self.cur_tab})
        except Exception:
            return ""
        m = re.search(r'"url"\s*:\s*"([^"]+)"', str(res))
        if not m:
            return ""
        raw = m.group(1)
        if _path_of(raw) == want:
            return ""
        return (f" The tab is also at a different PATH than the recording was when "
                f"it performed this step: {raw!r} now against {want!r} then. A "
                f"session that expired and bounced to a sign-in page, a redirect, a "
                f"navigation that did not commit, and a flow started somewhere other "
                f"than where it was recorded all produce this.")

    async def _viewport_note(self) -> str:
        """Name a size difference, but only while explaining a failure.

        A flow recorded wide and replayed narrow can meet a responsive layout
        where the target genuinely does not exist -- a nav bar that became a
        hamburger -- and "no element matches" is then true and useless, the same
        shape `_surface_note` exists for.

        NO THRESHOLD, and that is deliberate: a "material" difference would be a
        chosen number, and #27/#28 took those out of the paths that decide
        things. Any difference is reported, and it is only reported HERE, on a
        resolve failure, where the reader is already looking for causes. A note
        that fired on every run because the window was two pixels narrower would
        be the noise #15 priced.

        Fetched lazily and only on failure, so a passing flow pays nothing --
        #38's rule that a round trip is taken where its answer can change what
        happens next.
        """
        rec = self.flow.viewport or {}
        if not rec.get("width"):
            return ""
        live = await self._live_env()
        if not live or not live.get("width"):
            return ""
        # WIDTH ONLY, and that is the whole correction. Comparing both fired on a
        # 56px HEIGHT difference between two tabs of the same window (1512x812
        # against 1512x868) -- browser chrome, not a responsive break -- which is
        # the noise #15 priced, produced by my own no-threshold choice in exactly
        # the commonest case. Width is still threshold-free: CSS media queries
        # are overwhelmingly width-based, so width is the dimension that decides
        # whether a control EXISTS, and it does not drift between tabs.
        if int(live["width"]) == int(rec["width"]):
            return ""
        return (f" The window is also a different WIDTH than when this was recorded: "
                f"{int(live['width'])}px now against {int(rec['width'])}px then. A "
                f"responsive layout can genuinely not have this control at one of "
                f"those widths.")

    def _surface_note(self) -> str:
        """Name the cause when it is sitting in our own output.

        "no element matches tag='textarea'" is a true and useless sentence when
        the real answer is "a dropdown is open". An open listbox/menu/dialog
        marks the REST of the document aria-hidden, so the collector correctly
        drops everything behind it and every descriptor stops resolving at once
        -- #23 and #33 both record live agents being sent hunting by exactly
        this. #33's rule is the one applied here: look for the popup surface in
        what is ALREADY listed, name it when it is there, and say nothing when
        it is not. Never assert a cause that has not been observed (C15).

        MEASURED LIVE on the first replay of the first recorded flow: a
        form_input on a Radix combobox left its listbox open, the next run
        failed at step 0 on an unrelated textarea, and the message named
        neither the popover nor the recovery.
        """
        try:
            # ...AND THE SURFACE ITSELF IS NOT ALWAYS THE THING LISTED. A
            # consent sheet or an onboarding overlay that appears only on the
            # REPLAY (a fresh profile has no cookie saying it was dismissed) is
            # frequently a plain <div> with no role at all -- but the collector
            # has already DECIDED it is a dialog, by #25's rule that a visible
            # dialog whose siblings are aria-hidden is modal, and it stamps
            # `section=dialog` on everything inside it. Reading that is asking
            # the collector's own answer rather than forming a second opinion
            # about what a dialog is, which is #18's asymmetry and has cost
            # this project three times.
            open_surfaces = [e for e in (self._last_entries or [])
                             if (e.get("role") or "") in ("listbox", "menu", "dialog")
                             or (e.get("section") or "") == "dialog"]
        except Exception:
            return ""
        if not open_surfaces:
            return ""
        roles = sorted({e.get("role") or "dialog" for e in open_surfaces})
        return (f" — NOTE: an open {'/'.join(roles)} IS listed on this page, and an "
                f"open popup surface marks the rest of the document aria-hidden, so "
                f"every other descriptor stops resolving at once. Dismiss it (Escape) "
                f"and re-run before concluding the control is gone.")

    # ------------------------------------------------------------------
    async def _bind(self, step: Step, binding: Optional[str],
                    allow_alt: bool = True) -> tuple:
        if not step.targets:
            return dict(step.input), False
        entries = await self.entries_fn(self.cur_tab)
        self._last_entries = entries
        inp = dict(step.input)
        healed = False
        # THE TARGET TAKES THE OVERRIDE TOO. Completeness was checked before
        # the settle window opened, so nothing is missing here; what is left is
        # the substitution itself, and it has to happen on every attempt
        # because the descriptor is what `resolve` is handed.
        targets, _ = resolve_vars(step.targets, self.vars)
        for path, target in targets.items():
            key = (self.i, path)
            if binding is not None and path == self.pending_path:
                # THE BINDING ANSWERS THE QUESTION THAT WAS ASKED, and only
                # that one. Consuming it on the first path meant an agent's
                # "I mean ref_2" was applied to a target that had resolved
                # perfectly well, while the one that stopped the run was
                # re-resolved and failed again -- an escalation that could
                # never be escalated out of.
                ref = re.sub(r"^ref_", "", str(binding)).strip()
                # A BINDING IS AN ANSWER, NOT AN INSTRUCTION, SO IT IS CHECKED
                # AGAINST THE PAGE. It used to be substituted verbatim: measured
                # by `tools/audit_flow_trust.py --self-test`, `bind="ref_4242"`
                # on a page that has no such ref ACTED and reported PASSED, and
                # so did a binding naming a control the runner had never offered
                # ("Archive everything"). Worse, `_propose_patch` then built a
                # patch from it and `record_flow(action="patch")` writes that to
                # the file — the only mode in this feature whose consequence
                # SURVIVES the run. And it needs no page change to bite: mmids
                # are additive, so a stale ref names a DIFFERENT control rather
                # than nothing.
                #
                # The test is the collector's own pool — is this ref a
                # targetable entry on the page right now — which is a
                # declaration rather than a judgement. It deliberately does NOT
                # require the ref to be among the candidates the pause OFFERED:
                # that list is capped, so "not offered" does not mean "not
                # valid", and refusing there would make a correct answer
                # unusable on a crowded page.
                if not _is_targetable(ref, entries):
                    raise Unresolved(
                        f"binding ref_{ref} names no targetable element on the page. "
                        f"Nothing was done. Re-read the page and bind to a ref from "
                        f"THIS listing — a ref from an earlier read can name a "
                        f"different control, because mmids are additive."
                        + _candidate_hint(entries))
                self.bound[key] = ref
                healed = True
                self._propose_patch(step, path, ref, entries)
                binding = None
            elif key in self.bound:
                # Already answered on an earlier pause of this same step.
                ref, healed = self.bound[key], True
            else:
                # `notes` is passed on EVERY attempt, including the ones that
                # withhold the href fallback. The gate belongs to the fallback
                # (resolve() applies it itself), not to the reporting: the
                # position-moved note is produced by the RECORDED descriptor
                # resolving, which is exactly what these attempts do, so
                # withholding the list here lost the report on the common path
                # while keeping the behaviour.
                notes: list = []
                try:
                    ref = resolve(target, entries, notes, allow_alt=allow_alt)
                except Unresolved as exc:
                    # WHICH target could not be pinned. Stamped here because
                    # resolve() is handed one descriptor and has no idea where
                    # in the step's input it sits.
                    exc.path = path
                    raise
                for n in notes:
                    # TWO FAMILIES, and this `else` used to assume there was
                    # only one of each. A note is either "the recorded target,
                    # found at a DIFFERENT INDEX" -- which both witnesses
                    # produce, by different evidence -- or "matched on a
                    # different KEY than the one recorded", which is the href
                    # alternate. When the content witness was added it emitted
                    # `via: "atoms"`, fell into the else, and raised
                    # `KeyError: 'alt'` INSIDE a replay. Caught on the first
                    # live run, not by any fixture: every check drove
                    # `resolve()` directly and none came back through here,
                    # which is #19/#30's untested link one layer over.
                    if n["via"] in ("position", "atoms"):
                        # The crowd was re-sorted and the recorded witness
                        # still names exactly one member, so the step bound
                        # correctly at a DIFFERENT index. Deterministic, and
                        # not a clean pass -- the list has moved under the
                        # flow, and the ordinal in the file is now wrong.
                        self.moved.append({"step": self.i, "name": step.name,
                                           "path": path, "was": n["nth"],
                                           "now": n["now"], "via": n["via"]})
                    elif n["via"] == "href":
                        # The other family: matched on a different KEY than the
                        # one recorded. NAMED rather than left to the else --
                        # it worked only because href notes happen to carry
                        # `alt`, which is the same luck the atoms note did not
                        # have. FD21 pins every kind the descriptor emits
                        # against this dispatch.
                        self.drifted.append({"step": self.i, "name": step.name,
                                             "path": path, "via": n["via"],
                                             "was": n.get("was"),
                                             "alt": n.get("alt")})
                    else:
                        # `.get`, not `[...]`: a variant this consumer has not
                        # been taught should degrade to a reported drift, not
                        # take the whole replay down.
                        self.drifted.append({"step": self.i, "name": step.name,
                                             "path": path, "via": n["via"],
                                             "was": n.get("was"),
                                             "alt": n.get("alt")})
                    self._propose_patch(step, path, ref, entries)
            set_ref(inp, path, f"ref_{ref}")
        return inp, healed

    def _propose_patch(self, step: Step, path: str, ref: str, entries: list) -> None:
        """Write down what the descriptor WOULD become. Never apply it.

        ONE PROPOSAL PER (step, path). `_bind` runs again on every attempt of
        the settle window, so appending blindly offered the same rewrite
        several times -- and `record_flow(action="patch")` applies them in
        order, so a duplicate is only harmless by accident.
        """
        e = next((x for x in entries if str(x.get("mmid")) == str(ref)), None)
        if e is None:
            return
        built = self._reparam(build(e, entries),
                              step.targets.get(path) or {})
        self.patches = [p for p in self.patches
                        if not (p["step"] == self.i and p["path"] == path)]
        self.patches.append({
            "step": self.i, "name": step.name, "path": path,
            "was": step.targets.get(path, {}).get("desc"),
            "now": built.get("desc"),
            # THE WHOLE REBUILT TARGET, not only the part shown. A patch that
            # carries the display diff and nothing else cannot be APPLIED --
            # `full`, the ordinal and the href alternate all move with the
            # descriptor, and replacing only `desc` would leave a target
            # describing two different page states at once.
            "target": built,
        })

    def _reparam(self, built: dict, was: dict) -> dict:
        """Put a variable's placeholder back where its live value now sits.

        A patch is BUILT from the page, so every field in it is a literal --
        and `record_flow(action="patch")` writes the whole target. Applying one
        to a step the recorder had parameterised would hard-code the value of
        this run's `vars` into the file, deleting the override silently. That
        is the half-contract shape (rule 14) reached from the other end: the
        recorder writes a placeholder and the repair loop would quietly unwrite
        it.

        Only the names the ORIGINAL target already carried are substituted
        back, so this cannot invent a parameterisation the recorder did not
        make -- the same exactness that makes `_paramize` safe, applied in
        reverse.
        """
        used = set(VAR_RE.findall(json.dumps(was, ensure_ascii=False)))
        if not used:
            return built

        def walk(v):
            if isinstance(v, str):
                for nm in used:
                    val = self.vars.get(nm)
                    if isinstance(val, str) and val and v == val:
                        return "{{" + nm + "}}"
                return v
            if isinstance(v, dict):
                return {k: walk(x) for k, x in v.items()}
            if isinstance(v, list):
                return [walk(x) for x in v]
            return v

        return walk(built)

    # ------------------------------------------------------------------
    # How long a POSTCONDITION may take to become true, and how often it is
    # re-asked. Not a settle delay: a check that holds immediately costs one
    # evaluation and no wait at all.
    SETTLE_MS = 6000
    POLL_MS = 400

    async def _await_checks(self, exp: dict, extra_ms: int = 0) -> str:
        """Ask a set of checks until they hold, or the window is spent.

        ONE SPELLING, used by the postcondition AND by the precondition. The
        precondition called `_verify` directly, so it was asked exactly once
        -- and on an SPA that paints 400ms in, a flow failed before step 0
        with "the app is not in the state this flow starts from" while the app
        was merely still rendering. That is #55's defect in its THIRD site,
        after postconditions (#55) and target resolution (#59); two copies of
        a retry rule would drift and each would be exercised by half the tests
        (#21).
        """
        if not exp:
            return ""
        deadline = time.time() + (self.SETTLE_MS + (extra_ms or 0)) / 1000.0
        while True:
            bad = await self._verify(exp)
            if not bad or time.time() >= deadline:
                return bad
            await asyncio.sleep(self.POLL_MS / 1000.0)

    async def _check(self, step: Step) -> str:
        """A postcondition gets a bounded window to BECOME true.

        Found by recording against a real app. The recorder captures what the
        agent observed, which is necessarily after the agent took a moment; the
        runner asked instantly, so a flow recorded on saucedemo failed every
        replay with `search_page('Sauce Labs Backpack') found 0, recorded at
        least 1` -- the login had worked and the SPA simply had not painted the
        grid yet. The url and row-count checks passed because they are true the
        moment the document commits; the text search is true a few hundred
        milliseconds later. Server-rendered fixtures never show this, which is
        why a year of playground flows did not.
        
        THIS DOES NOT WEAKEN THE ASSERTION. It must still become true, and
        within a bound; what changes is that "not yet" stops being reported as
        "not at all". Every retrying test runner works this way (Playwright's
        auto-waiting assertions, Cypress's retry-ability) for the same reason.
        The falsifier is unaffected -- a login that genuinely failed never
        reaches the recorded url, so it still fails, just later.
        """
        # THE DEFAULT PLUS WHAT THIS APP ACTUALLY NEEDED. `settle_ms` is the
        # time the recording measured between this action and its checks
        # holding, so an app that answered instantly keeps the plain default
        # and a slow one gets the margin it demonstrated. A flow recorded
        # before this existed carries 0 and is unchanged.
        return await self._await_checks(step.expect or {}, step.settle_ms or 0)

    async def _ask(self, tool: str, call: dict):
        """Make an assertion call, or say the check never ran.

        The ACT path has caught a raising tool since FR16; the two VERIFY
        paths caught nothing, so a bridge drop or a gate revoked mid-run
        escaped `start()` as a bare traceback with no step named, no `at`, no
        log and no elapsed -- on a flow whose earlier steps had already
        changed the app. Same reasoning, same place in the call, one concept
        with one spelling (#21).
        """
        try:
            return await self.call(tool, call)
        except Exception as exc:
            raise Unanswerable(f"{tool} could not be called at all: "
                               f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _unparsed(tool: str, wanted: str, res) -> None:
        """Explain an unreadable result when the result explains itself.

        ASKED ONLY WHEN THE PARSE FAILED, which is what makes it free of false
        positives: a tool that answered normally parses, so a page whose own
        text contains one of these markers (`search_page` quotes the context it
        matched) never reaches here. Checking before the parse would have been
        the open-ended-list hazard the markers were introduced to remove (#66),
        pointed at page content.
        """
        why = refused(str(res))
        if why:
            raise Unanswerable(
                f"{tool} was REFUSED, so it never looked for {wanted} and this "
                f"assertion did not run.\n  the tool said: "
                f"{str(res).strip()[:400]}")

    async def _verify(self, exp: dict) -> str:
        """Every assertion, live. Returns '' when they all hold.

        Used for BOTH the flow's precondition and each step's postcondition:
        the same declared checks, asked at two different moments. Two copies
        would drift and each would be exercised by only half the tests (#21).

        VARIABLES ARE RESOLVED HERE TOO, not only in the inputs. An assertion
        that kept the recorded literal while the input took an override is a
        flow that types one thing and checks for another -- which is how
        `run_flow(vars={"project_name": "beta-svc"})` failed on the very flow
        that feature exists for. Resolved at the same point and in the same
        order as the input (variables, then the live call), so there is one
        rule rather than two.
        """
        exp, _unknown = resolve_vars(exp or {}, self.vars)
        if "url" in exp:
            res = await self._ask("get_url", {"tabId": self.cur_tab})
            m = re.search(r'"url"\s*:\s*"([^"]+)"', str(res))
            if not m:
                self._unparsed("get_url", "a url", res)
            got = m.group(1) if m else str(res)
            if got != exp["url"]:
                return f'url is {got!r}, recorded {exp["url"]!r}'
        if "path" in exp:
            # The PATH, compared to the PATH. `read_page` prints
            # `location.pathname + location.search`; this reduces get_url's
            # absolute url the same way, in one place, so the two halves of the
            # comparison cannot drift into two spellings of one fact. Weaker
            # than `url` on purpose: a host or port change must not fail a step
            # that is really asking "is the app on the right screen".
            res = await self._ask("get_url", {"tabId": self.cur_tab})
            m = re.search(r'"url"\s*:\s*"([^"]+)"', str(res))
            if not m:
                self._unparsed("get_url", "a url", res)
            _raw = m.group(1) if m else str(res)
            _u = urlsplit(_raw)
            got = _u.path + (f"?{_u.query}" if _u.query else "")
            # `about:blank` splits to scheme="about", path="blank", so a bare
            # path comparison reported `path is 'blank'` -- true, and unreadable
            # as the thing it means. A url with no authority is not a page with
            # a path; print it whole. Observed on the one failure this check
            # exists for: a flow replayed into a tab nobody had navigated.
            _shown = _raw if not _u.netloc else got
            if got != exp["path"]:
                return f'path is {_shown!r}, recorded {exp["path"]!r}'
        for s in _as_list(exp.get("search")):
            _call = {"tabId": self.cur_tab, "pattern": s["pattern"]}
            for _k in ("regex", "css_scope", "case_sensitive"):
                if s.get(_k):
                    _call[_k] = s[_k]
            res = await self._ask("search_page", _call)
            hits = search_hits(str(res))
            if hits is None:
                self._unparsed("search_page", f'a hit count for {s["pattern"]!r}', res)
                return (f'could not read a hit count out of search_page for '
                        f'{s["pattern"]!r} — the result-string contract moved')
            # ABSENCE IS AN ASSERTION. Recorded when the agent looked and found
            # nothing, which is half of what a UI test checks -- a dialog
            # closed, an error cleared, a row deleted (#63/D13).
            if s.get("absent"):
                if hits:
                    return (f'search_page({s["pattern"]!r}) found {hits}, and the '
                            f'recording found NONE — this step is supposed to make '
                            f'that text go away')
                continue
            if hits < s.get("min", 1):
                return (f'search_page({s["pattern"]!r}) found {hits}, '
                        f'recorded at least {s["min"]}')
        for q in _as_list(exp.get("query")):
            _qc = {"tabId": self.cur_tab, "selector": q["selector"], "max_results": 1}
            if q.get("attrs"):
                _qc["attributes"] = sorted(q["attrs"])
            res = await self._ask("query_elements", _qc)
            tot = query_total(str(res))
            if tot is None:
                self._unparsed("query_elements", f'a total for {q["selector"]!r}', res)
                return (f'could not read a total out of query_elements for '
                        f'{q["selector"]!r} — the result-string contract moved')
            # THE TEXT THAT WAS READ, when one was recorded. Without this a
            # content check degrades to an existence check and the step cannot
            # fail (#63/D17).
            #
            # COMPARED FOR EQUALITY, not containment, and the comment that used
            # to sit here argued the opposite: `in` was justified as tolerance
            # for "a surrounding label the page adds later". It is unanchored
            # at BOTH ends, so it accepts the inversion of the thing it checks.
            # Measured through this function: recorded 'active' passes against
            # a live 'inactive'; 'Approved' passes against 'Not Approved'; 'In
            # stock' against 'Not In stock'; '3 items' against '13 items';
            # '10.00' against '110.00'. A status assertion that cannot see a
            # negation is not a status assertion.
            #
            # Whitespace is normalised rather than stripped, which keeps the
            # real case the tolerance was for: HTML collapses runs of
            # whitespace when it renders, so two strings differing only in
            # indentation or a line break are the same string on the screen.
            # That is a declared fact about rendering, not a guess about how
            # much difference is acceptable.
            if q.get("text") is not None and tot:
                got = query_first_text(str(res))
                if got is None or _flat(got) != _flat(q["text"]):
                    return (f'query_elements({q["selector"]!r}) reads '
                            f'{(got if got is not None else "(no text)")!r}, '
                            f'recorded {q["text"]!r}')
            # AND THE ATTRIBUTES THAT WERE READ. Where `text` covers an element
            # that shows its state, this covers the one that holds it -- a
            # field's `value` is an attribute, not a text node, so without this
            # every typing step asserts only that the field exists.
            if q.get("attrs") and tot:
                got = query_first_attrs(str(res))
                for _k, _v in q["attrs"].items():
                    if got.get(_k) != _v:
                        return (f'query_elements({q["selector"]!r}) reads '
                                f'{_k}={got.get(_k)!r}, recorded {_v!r}')
            # `count` is the recorded observation and must match exactly;
            # `min` is the hand-relaxed form for a list that legitimately grows.
            if "count" in q and tot != q["count"]:
                # A COUNT THAT GREW IS THE COMMONEST WAY A FLOW FAILS ON ITS
                # SECOND RUN, and the bare numbers do not say so. A flow that
                # CREATES something changes the count it recorded, so replaying
                # it in place leaves the app one row further on every time --
                # measured: run 1 passes, run 2 fails here with 5 against 4.
                # That is not a defect in the flow, it is what a mutating test
                # needs a fixture reset for (`run_flows.py --playground` does
                # one, which is why CI never sees it).
                #
                # STATED AS A CAUSE AMONG CAUSES, never as the diagnosis: the
                # count also grows when someone else is using the app, when a
                # seed changed, or when the page genuinely regressed. #33's
                # rule, and the one C15 exists to enforce -- a note that picks
                # a cause is how three earlier messages sent agents the wrong
                # way.
                grew = ("  The count GREW. Causes that need different answers: "
                        "a previous run of this flow left its own rows behind "
                        "(replay against a reset fixture, or record a flow that "
                        "cleans up after itself); the data changed underneath; "
                        "or the page really does render more now."
                        if tot > q["count"] else "")
                return (f'query_elements({q["selector"]!r}) counted {tot}, '
                        f'recorded exactly {q["count"]}' + grew)
            if "min" in q and tot < q["min"]:
                return (f'query_elements({q["selector"]!r}) counted {tot}, '
                        f'recorded at least {q["min"]}')
        return ""

    # ------------------------------------------------------------------
    def _stop(self, status: str, reason: str, candidates: Optional[list] = None) -> dict:
        self.elapsed += time.time() - getattr(self, "_t0", time.time())
        # WHY THE STEP IS THERE, in the words of whoever wrote the flow. `note`
        # was declared, serialized and deserialized from the first commit and
        # read by nothing, so a person could annotate a step and the annotation
        # would never be shown to anybody. The moment a step stops the run is
        # exactly when that sentence is the one being asked for.
        if status in (FAILED, NEEDS) and self.i < len(self.flow.steps):
            _note = (self.flow.steps[self.i].note or "").strip()
            if _note:
                reason = f"{reason}\n  the flow says this step is here to: {_note}"
        if status != NEEDS:
            RUNS.pop(self.id, None)
        else:
            RUNS[self.id] = self
        return {
            "status": status, "run_id": self.id, "flow": self.flow.name,
            "at": self.i, "of": len(self.flow.steps), "reason": reason,
            "candidates": candidates or [],
            "log": self.log, "patches": self.patches, "drifted": self.drifted,
            "moved": self.moved, "positional": list(getattr(self, "_positional", [])),
            "seconds": round(self.elapsed, 2),
        }


async def start(flow: Flow, tab_id: int, call: Callable, entries_fn: Callable,
                overrides: Optional[dict] = None,
                viewport_fn: Optional[Callable] = None,
                stop_after: Optional[int] = None) -> dict:
    r = Run(flow, tab_id, call, entries_fn, overrides, viewport_fn)
    r.stop_after = stop_after
    return await r.go()


async def resume(run_id: str, binding: str) -> dict:
    run = RUNS.get(run_id)
    if run is None:
        raise KeyError(
            f"no paused run {run_id!r} — it finished, or the server restarted. "
            f"Start the flow again.")
    return await run.go(binding=binding)
