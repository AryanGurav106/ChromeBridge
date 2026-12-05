"""Recording a flow: compile an agent's run into a replayable script.

Chrome's Recorder watches a HUMAN. A human demonstration says what was done
and nothing about what should then be true, which is why every record-replay
tool in this space makes you write the assertions by hand.

This records an AGENT, and an agent narrates its postconditions for free. When
Claude clicks Submit and then calls search_page("Thanks for signing up"), that
observation IS the expected state. The exploratory calls that look like noise
in a transcript are the assertion material -- ReUseIt (IUI '26) spends 15-52
minutes per task family re-running variations to synthesise the same guards,
and reports 24.2% -> 70.1% for having them.

So recording is a COMPILE, not a transcription:

    raw tool calls
      -> drop the dead ends (calls that errored)
      -> keep the state-changing steps
      -> promote the observations that FOLLOWED them into postconditions
      -> rewrite every per-document ref into a declared descriptor
      -> flow file

THE REF REWRITE HAPPENS BEFORE THE CALL, not after. A ref is only meaningful in
the document it came from, and the action is frequently what destroys that
document -- fix #5 is React orphaning mmids mid-form. Capturing the descriptor
afterwards would describe whatever replaced it.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from .descriptor import build, unwitnessed_ordinal
from . import secrets
from .model import (NAVIGATIONAL, UNRESOLVABLE_INPUTS, Flow, Step, created_tab,
                    get_ref, mutates, ref_paths, set_value, slug, value_paths)

# A REF INTO A CROSS-ORIGIN IFRAME, which `read_page` emits and `_flow_entries`
# cannot. The string listing appends cross-frame elements as `f<frameId>:<n>`
# (background.js `collectCrossFrames`); the STRUCTURED array the recorder
# describes refs from is built before that pass and never carries them. So an
# agent can read a consent dialog, click it, and have the recorder answer "not
# in the current listing" about a ref it had just read out of one -- which is
# true of the listing THIS side sees and reads as nonsense to the agent.
# The form is declared by the extension, so saying which it is costs a regex.
_CROSS_FRAME_REF = re.compile(r"^f\d+:")

# Result-string contracts. These parse the OUTPUT of two tools, which is a
# string contract with mcp_server -- exactly the thing #30 found dead for the
# whole life of `delta` because the server split on "Act on an element" while
# the extension emitted "Act on a row by its ref_N:". tools/test_flows.py FD17
# pins both against the real functions, and they are deliberately NOT anchored
# to the start of the string: a readiness banner (#15) is prepended whenever
# the page is still settling, which is exactly when a flow is most likely to
# be running.
_SEARCH_HITS = re.compile(r"(?m)^(\d+) match\(es\) for ")
_QUERY_TOTAL = re.compile(r"(?m)^(\d+) element\(s\) match ")


# WHEN A TOOL SAYS IT DID NOT DO THE THING. The runner only ever caught
# EXCEPTIONS, and none of these raise: every one is a STRING the tool returns
# while the call itself succeeds. Measured with a fake bridge -- a click
# reported `*** NOT DELIVERED` left the flow PASSING whenever that step carried
# no postcondition, which is a false green in a test runner and the worst
# direction there is. Where a postcondition did catch it, the reported reason
# was `query_elements('tr') counted 0, recorded exactly 5` -- true, useless, and
# #33's class exactly: the cause was sitting in our own output and the message
# did not name it.
#
# THIS IS NOT THE WORDLIST CLASS #24 DELETED, and the distinction is #39's.
# Those read PAGE TEXT, guessing an author's words in languages nobody
# enumerated. These are strings WE emit, in English, from code in this repo --
# a contract with ourselves, the same kind as the two parsers below, and
# mitigated the same way: FD19 pins every one against the file that emits it,
# so a reworded message fails a test instead of silently disarming the guard.
#
# Each phrase is the DISTINCTIVE part of its message rather than a fragment,
# because `fill_form` echoes the page's own validation errors and a short
# fragment could in principle arrive from a site.
# ONE TOKEN, NOT A LIST OF WORDINGS. The first version enumerated the prose a
# tool prints when it did not act, and was incomplete within a day:
# `form_input(radio, true)` answers "no radio in this group is labelled" and
# that was not in it, so a call that changed nothing was compiled into a test
# as a real step. Enumerating messages is the open-ended-list failure this
# codebase removes everywhere else -- the next wording is always one away.
#
# The fill ops already decide this: they return {ok: false, msg}. The router
# now renders that branch with a single `NOT DONE: ` token, so one marker
# covers every wording it will ever have. The bare word WARNING could not be
# the token because it is also APPENDED to clicks that DID land (the hit-test
# echo, and "click had NO detectable effect").
#
# What remains below is the set that is NOT a fill result -- a refusal from the
# gate, a dead input channel, a navigation that never committed. Each is a
# distinct op reporting a distinct fact, and FD19 pins every one against the
# file that emits it.
REFUSALS = (
    "NOT DONE: ",                                           # the fill family, one token
    "*** NOT DELIVERED:",                                   # #56, trusted input dropped
    "NAVIGATION DID NOT COMMIT",                            # #40
    "DID NOT MOVE — the tab is still at",                   # #40, back/forward
    "Permission required: ChromeBridge is not allowed",     # the gate
    "ChromeBridge is PAUSED",                               # the kill switch
)


def result_text(result) -> str:
    """The TEXT a tool returned, whatever shape it came back in.

    AN MCP TOOL MAY ANSWER WITH A STRING OR WITH A LIST OF CONTENT OBJECTS, and
    `computer` -- the tool that performs every click, drag, scroll and
    keystroke -- answers with the list. `Recorder.after` stored
    `result if isinstance(result, str) else ""`, so for that one tool the text
    was discarded before anything could read it.

    MEASURED: a click answering
        [TextContent(text="… *** NOT DELIVERED: the page recorded no event ***")]
    stored '', `refused()` returned None, and the step was compiled into the
    flow as a real action -- `dropped: 0 failed call(s)`. So the record-time
    guard against a step that silently did nothing has never once fired for the
    tool that does the clicking; it only ever worked for the fill family, which
    returns strings. #56's dead trusted-input channel and the `NO EFFECT`
    token were both invisible here.

    The RUNNER saw them, by accident: it passes the live object to `refused()`,
    which stringified it, and a list's repr happens to contain its items' text.
    Two halves of one project reading one result two different ways (rule 17),
    with the half that WRITES THE FILE being the blind one.

    Text parts only, never the repr: `computer(action="screenshot")` answers
    with an ImageContent whose repr carries the whole base64 payload, and the
    recorder holds every raw call for the length of the recording.
    """
    if isinstance(result, str):
        return result
    if isinstance(result, (list, tuple)):
        return "\n".join(result_text(x) for x in result)
    t = getattr(result, "text", None)
    return t if isinstance(t, str) else ""


def refused(result) -> Optional[str]:
    """The tool's own words, when it reported that nothing happened.

    Returns the matched marker, or None. Deliberately NOT a judgement about
    whether the step "worked" -- only whether the tool SAID it did not, which
    is a fact already in hand.
    """
    text = result_text(result)
    for m in REFUSALS:
        if m in text:
            return m
    return None


# A CLICK THE PAGE DID NOT VISIBLY REACT TO. A different fact from REFUSALS,
# and it needs a different answer, which is why it is a second token rather
# than a seventh member of that tuple: `NOT DONE` means the op REFUSED to act,
# while this means it acted and nothing observable followed. The extension
# already computes it -- it compares URL, DOM and text around the dispatch --
# and then flattened it into prose beginning with the bare word WARNING, which
# the comment above explains cannot be a marker because it is also appended to
# clicks that DID land.
#
# Measured with a fake bridge: a step whose click reported exactly that, with
# `expect={}`, PASSED. 19 of the 83 steps in this repo's own recorded flows
# (23%) carry no assertion at all, so that is the population it leaves green.
#
# THE RUNNER TREATS IT AS FATAL ONLY FOR A STEP THAT ASSERTS NOTHING, which is
# precisely the at-risk set. "No detectable effect" is not the same as "no
# effect" -- opening a native select, focusing a field, or a change the
# comparison cannot see all produce it -- so a step carrying a real
# postcondition is left to decide for itself, and the postcondition is a better
# judge than this string.
NO_EFFECT = "NO EFFECT: "


def no_effect(result) -> bool:
    return NO_EFFECT in result_text(result)


def search_hits(result: str) -> Optional[int]:
    m = _SEARCH_HITS.search(result or "")
    if m:
        return int(m.group(1))
    return 0 if "No match for" in (result or "") else None


_ROW = re.compile(r'(?m)^\s*<[^>\n]*>\s+(?=")')


def query_first_text(result: str) -> Optional[str]:
    """The TEXT of the first element query_elements printed, or None.

    The tool already returns it -- `<div ref_9> "Durian" aria-expanded="false"`
    -- and the recorder threw it away, so an agent that checked an element's
    CONTENT recorded only how many matched (#63/D17). Measured live: the flow
    with the strongest summary line in the whole eval ("5 of 5 steps had their
    postconditions checked") asserted `#combo1 == 1` on the two steps that pick
    an option, which is true on an untouched page.

    Parsed with a real JSON decoder rather than a quote-to-quote regex, because
    the renderer now emits the text json-quoted for exactly this reason: a
    label containing a double quote has to come back whole.
    """
    m = _ROW.search(result or "")
    if not m:
        return None
    try:
        txt, _ = json.JSONDecoder().raw_decode(result[m.end():])
    except ValueError:
        return None
    return txt if isinstance(txt, str) and txt.strip() else None


# The attribute row anchor is DELIBERATELY not `_ROW`: that one requires a
# quoted text immediately after the tag, and an <input> prints `(no text)` --
# which is exactly the element whose attributes matter most here.
_ROW_ANY = re.compile(r'(?m)^\s*<[^>\n]*>')
_ATTR = re.compile(r'\s([A-Za-z_][\w:.@-]*)=(?=")')


def query_first_attrs(result: str) -> dict:
    """The ATTRIBUTES query_elements printed for its first element.

    D1 made a typed value readable -- `attributes=["value"]` on a field holding
    typed text returns `value="Ada Lovelace"` -- and D17 made a single-match
    query keep what it read. The two were built separately and did not meet:
    D17 keeps `text`, and an <input> HAS no text, so its value arrived in the
    ATTRIBUTES and the recording stored existence. Measured in round two of the
    #63 eval: all three typing steps on the httpbin form recorded
    `{"selector": "input[name=custname]", "count": 1}`, which is true whether or
    not anything was typed, while the agent had the value in hand twice over.
    """
    m = _ROW_ANY.search(result or "")
    if not m:
        return {}
    line = (result[m.end():].split("\n") or [""])[0]
    # skip the element's own text, which the row prints first
    dec = json.JSONDecoder()
    try:
        _txt, off = dec.raw_decode(line)
        line = line[off:]
    except ValueError:
        pass
    out: dict = {}
    for am in _ATTR.finditer(line):
        try:
            val, _ = dec.raw_decode(line[am.end():])
        except ValueError:
            continue
        if isinstance(val, str):
            out[am.group(1)] = val
    return out


def query_total(result: str) -> Optional[int]:
    """Matches, or None when the answer could not be read at all.

    ZERO IS AN ANSWER. query_elements reports a miss in prose ("No element
    matches …") rather than as "0 element(s) match", so reading only the
    numeric line conflates "nothing matched" with "I could not parse this" --
    and the runner then blames the contract for a page that simply does not
    have the thing. Measured live: a session expiring mid-flow bounced the run
    to the login page, the flow correctly FAILED, and the reason it printed was
    "the result-string contract moved" instead of "counted 0, recorded at
    least 4". search_hits already handled its own miss; this did not, which is
    the asymmetry (#21) rather than a new idea.
    """
    m = _QUERY_TOTAL.search(result or "")
    if m:
        return int(m.group(1))
    return 0 if "No element matches" in (result or "") else None


class Recorder:
    """Buffers raw tool calls; `compile()` turns them into a Flow.

    `entries_fn(tabId) -> list[dict]` fetches the structured collector entries.
    It is injected rather than imported so this module never reaches for the
    bridge itself, and so a test can drive it with a fake that does NOT share
    this file's assumptions (#19).
    """

    def __init__(self, name: str, entries_fn: Callable, origin: str = "",
                 viewport: Optional[dict] = None, lang: str = ""):
        self.name = name
        self.origin = origin
        # Set by the caller at stop time: a page call, and the only
        # moment the answer is both known and cheap.
        self.viewport = viewport
        self.lang = lang
        self.entries_fn = entries_fn
        self.raw: list = []
        self.started = time.time()
        self.notes: list = []
        # DECLARED FACTS ABOUT THIS CALL'S TARGETS that do not belong in the
        # descriptor. `before` sees the collector entry and `after` records the
        # call; the wrapper always pairs them, so the handoff is a field rather
        # than a parameter neither signature wants. Cleared by whichever runs
        # next, so a test that calls `after` alone inherits nothing.
        self._pending: dict = {}

    # -- during the run ----------------------------------------------------
    async def before(self, tool: str, inp: dict) -> dict:
        """Describe every ref this call is about to consume, while it still means something."""
        self._pending = {}
        paths = ref_paths(tool, inp)
        if not paths:
            return {}
        tab = inp.get("tabId")
        try:
            entries = await self.entries_fn(tab)
        except Exception as exc:
            self.notes.append(f"could not describe refs for {tool}: {exc}")
            return {}
        by_mmid = {str(e.get("mmid")): e for e in entries if e.get("mmid") is not None}
        out = {}
        for p in paths:
            ref = get_ref(inp, p)
            mm = re.sub(r"^ref_", "", str(ref)).strip()
            e = by_mmid.get(mm)
            if e is None:
                self.notes.append(
                    f"{tool}: {ref} is not in the current listing, so this step "
                    f"cannot be described and will be dropped"
                    + (" — it names an element inside a CROSS-ORIGIN IFRAME "
                       "(consent dialog, embedded checkout, payment frame). "
                       "read_page reaches those and the structured listing a "
                       "recording is built from does not, so there is nothing "
                       "to describe the element with. A flow cannot replay a "
                       "step inside one."
                       if _CROSS_FRAME_REF.match(mm) else ""))
                continue
            out[p] = build(e, entries)
            # `target="_blank"` — a DECLARED attribute the collector already
            # reads. Kept for `compile`, which is where it can be told whether
            # the recording CONTINUED after this click and therefore whether
            # anything could have been driven in the tab it opens.
            if e.get("newTab"):
                self._pending.setdefault("newTab", []).append(p)
            # SAID WHILE THE AGENT IS STILL DRIVING, which is the only moment
            # either of these is cheap to act on: scoping the step differently,
            # or clicking a control that CAN be described, costs nothing now
            # and costs a re-record afterwards.
            if out[p].get("untargetable"):
                # `build` has set this flag since it was written and NOTHING
                # read it, so the "fails LOUDLY at replay" its own comment
                # promised never happened anywhere. It happens here.
                self.notes.append(
                    f"{tool}: {ref} is not an element the collector considers "
                    f"actionable, so a step naming it cannot be resolved at "
                    f"replay — act on the control itself rather than its "
                    f"container")
            elif unwitnessed_ordinal(out[p]):
                self.notes.append(
                    f"{tool}: {ref} is one of {out[p].get('of')} controls that "
                    f"are identical in every declared field AND in their "
                    f"surroundings, so this step can only be pinned by POSITION. "
                    f"If that list is ever re-sorted the step will act on a "
                    f"different one")
        return out

    def after(self, tool: str, inp: dict, result: Any, targets: dict,
              error: Optional[str] = None) -> None:
        self.raw.append({
            "name": tool,
            # OMITTED, NOT NULLED. An MCP client fills every optional parameter
            # with its default before the call arrives, so one `computer` click
            # was stored as nine explicit nulls around the one field that
            # mattered. A flow file is meant to be READ and DIFFED by a person
            # -- #49's whole argument for a declared descriptor over a DOM path
            # is that a human can see what a step means -- and a null for a
            # parameter the caller never passed carries no information. `None`
            # and absent mean the same thing to every tool here, so this
            # changes nothing but the noise.
            "input": {k: v for k, v in (inp or {}).items() if v is not None},
            "targets": targets or {},
            # THE TEXT, not "the string if it happens to be one". See
            # `result_text`: `computer` answers with a list of content objects,
            # so this discarded the result of every click the recorder ever saw.
            "result": result_text(result),
            "error": error,
            "mutates": mutates(tool, inp or {}),
            "flags": self._pending,
            "ts": time.time(),
        })
        self._pending = {}

    # -- afterwards --------------------------------------------------------
    def compile(self) -> tuple:
        """-> (Flow, report). The report says what was dropped and why."""
        kept, dropped_err, dropped_obs = [], 0, 0

        # An errored call is a dead end -- the agent tried something and it did
        # not work. Replaying it would replay the mistake. ReUseIt turns these
        # into pre-condition checks; that is the obvious next thing to build
        # here and is deliberately NOT guessed at now.
        # ...AND SO IS A CALL THAT RETURNED A WARNING INSTEAD OF ACTING. None
        # of those raise: the call succeeds and returns a string saying nothing
        # happened, so `form_input(ref, 25)` answering `WARNING: no option
        # matching "25.0"` was compiled into the flow TWICE as a real step,
        # while the report said `dropped: 0 failed call(s)` (#63/D7). #62
        # taught the RUNNER to stop on these strings; a string meaning "this
        # did not happen" has to mean the same thing at record time.
        live = [r for r in self.raw
                if not r.get("error") and not (r.get("mutates") and refused(r.get("result")))]
        dropped_err = len(self.raw) - len(live)

        # ...AND A CALL MADE IN A TAB THE REPLAY WILL NOT BE IN.
        #
        # The runner pins every step to ONE tab, and follows a tab only when the
        # flow itself created it with `tabs_create_mcp` (#58). A tab the PAGE
        # opened -- `target="_blank"`, a payment popup, an OAuth window -- is
        # reachable by the agent (it joins the group and becomes active) and
        # unreachable by the replay, which has no declared way to name it.
        #
        # MEASURED, and this is the silent half: a recording of
        #   navigate(tab 7) -> click a link(tab 7) -> click Download(tab 9)
        # replayed PASSED 3/3 having clicked the ORIGINAL tab's Download button.
        # A different element, in a different document, reported as a clean
        # pass -- the #10/#11/#12 family. Where the old tab has no match it
        # merely pauses, so whether it is loud or silent depends on the page.
        #
        # Decidable from the recording alone: every call carries the tabId it
        # was made with, `tabs_create_mcp` announces the one tab it made, and a
        # call naming any other tab is a call the replay cannot reproduce.
        # Dropped and NAMED, like the other two things a recording cannot carry
        # (an undescribable ref, a selector-addressed typed value) -- keeping it
        # would mean replaying it against the wrong document.
        #
        # OBSERVATIONS ARE DROPPED TOO, not only actions: an observation made in
        # the popup becomes the previous action's POSTCONDITION, so leaving them
        # in asserts the other tab's state against this one.
        live, off_tab, home_tab = self._single_tab(live)
        if off_tab:
            self.notes.append(
                f"{len(off_tab)} call(s) ({', '.join(sorted({n for n, _t in off_tab}))}) "
                f"were made in tab "
                f"{', '.join(sorted({str(t) for _n, t in off_tab}))} while this flow "
                f"runs in tab {home_tab} — a replay stays in one tab, and follows a "
                f"second one only when the flow itself opened it with "
                f"tabs_create_mcp. Those calls were DROPPED rather than replayed "
                f"against the wrong document. If that work belongs in a second tab, "
                f"re-record it as tabs_create_mcp + navigate; a tab the PAGE opened "
                f"(target=_blank, a popup) has no name a recording can carry.")

        # Focus is established by the last step that NAMED a ref. That is #43's
        # rule for the batch guard, reused here so `computer(action="type")` --
        # which names nothing and goes wherever focus is -- can be judged from
        # the recording instead of from a second probe of the page.
        focus_target = None
        redacted: list = []
        variables: dict = {}
        # WHICH KEPT STEP FIRST TYPED EACH VARIABLE. Read only by the TARGET
        # parameterisation below, which needs the causal direction: a step's
        # target exists BEFORE that step runs, so it can only be named after a
        # value an EARLIER step typed.
        var_at: dict = {}

        def _var(target, path, value):
            """Name a typed form value so replay can override it.

            workflow-use extracts variables from forms the same way. What it
            buys is that running the flow with a different project name is a
            run_flow argument instead of a re-record -- and it is DECLARED
            (the step named a form field), not a guess about which strings
            look parameter-shaped.
            """
            desc = (target or {}).get("full") or (target or {}).get("desc") or {}
            base = slug(desc.get("name") or "") or slug(path) or "value"
            nm, n = base, 2
            while nm in variables and variables[nm] != value:
                nm, n = f"{base}_{n}", n + 1
            variables[nm] = value
            var_at.setdefault(nm, len(kept))
            return "{{" + nm + "}}"

        action_ix: list = []   # live index each kept step came from
        hollow: list = []      # (step, checks) that were already true
        for i, r in enumerate(live):
            if not r["mutates"]:
                dropped_obs += 1
                continue
            paths = ref_paths(r["name"], r["input"])
            if paths and len(r["targets"]) != len(paths):
                # A ref we could not describe. Dropping the step is the honest
                # outcome: a step that cannot name its target cannot be
                # replayed, and silently emitting it would fail later with a
                # worse message.
                self.notes.append(
                    f"step {i} ({r['name']}) dropped — {len(paths)} ref(s) to "
                    f"describe, {len(r['targets'])} described")
                continue

            inp = {k: v for k, v in r["input"].items() if k not in ("tabId",)}
            for p in paths:
                if p.startswith("fields."):
                    idx = int(p.split(".", 1)[1])
                    flds = [dict(f) for f in (inp.get("fields") or [])]
                    for k in ("ref", "mmid", "selector"):
                        flds[idx].pop(k, None)
                    inp["fields"] = flds
                else:
                    inp.pop(p, None)

            # A PASSWORD IS NEVER WRITTEN TO THE FILE. Declared by HTML's own
            # type enum (secrets.is_secret), so there is no wordlist and no
            # entropy test; the placeholder names the environment variable the
            # replay must read, which is what makes the file safe to commit.
            # A VALUE WE CANNOT TYPE-CHECK IS NEVER WRITTEN TO THE FILE.
            # `ref_paths` excludes `selector` (it is not a per-document handle,
            # #48/B12), so a selector-addressed field has no target descriptor
            # and `is_secret` can only ever answer False for it. MEASURED: that
            # path wrote a live credential in PLAINTEXT into seven flow files.
            #
            # We cannot know whether such a field is a password, so the only
            # safe options are to refuse or to write the secret. Refusing is the
            # same treatment the undescribable-ref case above already gets, and
            # it is loud: the note names the step and says how to re-record it.
            # Silence is the one option that must not remain.
            _unchecked = [vp for vp in value_paths(r["name"], inp)
                          if vp not in paths]
            if _unchecked:
                self.notes.append(
                    f"step {i} ({r['name']}) dropped — field(s) {_unchecked} carry a "
                    f"typed value addressed by CSS selector, whose declared type "
                    f"cannot be read, so this recorder cannot tell a password from "
                    f"any other value. Re-record that step addressing the field by "
                    f"ref and the password redaction applies normally.")
                continue
            for p in paths:
                tgt = r["targets"].get(p)
                if secrets.is_secret(tgt):
                    nm = secrets.env_name(self.name, tgt, p)
                    set_value(inp, p, secrets.placeholder(nm))
                    redacted.append(nm)
                else:
                    from .model import get_value as _gv
                    val = _gv(inp, p)
                    if isinstance(val, str) and val != "":
                        set_value(inp, p, _var(tgt, p, val))
            if paths:
                focus_target = r["targets"].get(paths[-1])
            elif r["name"] == "computer" and \
                    str(r["input"].get("action") or "") in ("type", "key"):
                if secrets.is_secret(focus_target):
                    nm = secrets.env_name(self.name, focus_target, "typed")
                    inp["text"] = secrets.placeholder(nm)
                    redacted.append(nm)

            kept.append(Step(
                name=r["name"], input=inp, targets=r["targets"],
                expect=self._expect_after(live, i),
                on_fail="ask",
                settle_ms=self._settle_after(live, i),
            ))
            action_ix.append(i)

        # AN ASSERTION MUST FOLLOW THE VARIABLE ITS INPUT USES.
        #
        # `_var` parameterises the typed VALUE, and `_checks` records what was
        # OBSERVED -- and until now nothing connected them, so a flow recorded
        # creating "atlas-svc" asserted `search_page("atlas-svc")` forever.
        # Measured: run_flow(vars={"project_name": "beta-svc"}) typed beta-svc
        # and then failed with `search_page('atlas-svc') found 0, recorded at
        # least 1`. That is the headline use of the feature -- "running the
        # flow with a different project name is a run_flow argument instead of
        # a re-record" -- failing on its own example.
        #
        # EXACT EQUALITY ONLY, never substring. Replacing every occurrence of a
        # short value like "Team" inside unrelated prose or a CSS selector is a
        # guess, and the rule #27/#28 settled on is the one that cannot be
        # wrong. The cost is stated rather than hidden: a pattern that merely
        # CONTAINS the value (`search_page("Created atlas-svc")`) keeps the
        # literal and still needs a re-record.
        def _paramize(obj, only=None):
            if isinstance(obj, str):
                for nm, val in variables.items():
                    if only is not None and nm not in only:
                        continue
                    if isinstance(val, str) and val and obj == val:
                        return "{{" + nm + "}}"
                return obj
            if isinstance(obj, dict):
                return {k: _paramize(v, only) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_paramize(v, only) for v in obj]
            return obj

        # AN ASSERTION THAT WAS ALREADY TRUE WITNESSES NOTHING.
        #
        # The most dangerous thing this feature can produce is a flow that cannot
        # fail, and it does not look wrong: it passes, in CI, forever. I recorded
        # one TWICE while building this -- a playground flow asserting 4 table rows
        # BEFORE the create and 4 after (the form had silently refused, because two
        # required fields were unfilled), and a saucedemo flow asserting a product
        # name that is on that page whether or not anything was clicked.
        #
        # It is detectable at exactly the moment it can still be fixed cheaply:
        # the agent is here, driving. If a check had the SAME value immediately
        # before the action, that action did not change what the check measures.
        # Said as a warning, never as a refusal -- "already true" is not always
        # wrong (an idempotent step legitimately leaves state alone), and the
        # recorder does not get to overrule the person who drove it.
        # AN ABSENCE IS ONLY EVIDENCE IF THE THING WAS SEEN. D13 made a zero a
        # real answer so a disappearance could be asserted -- and the same
        # change promoted every MISTYPED search during recording to a
        # permanent contract. Measured in round two: an agent searched the
        # straight-apostrophe form of a sentence the page renders with a curly
        # one, got nothing, corrected itself, and the flow recorded
        # `{"pattern": "…you're…", "absent": true}` beside the working check.
        # A typo became a requirement that the typo must never appear.
        #
        # #57's rule separates them and needs no new signal: `.modal.show` was
        # observed at 1 BEFORE the Close, so its 0 afterwards witnesses a real
        # disappearance; the mistyped pattern was never seen non-zero anywhere,
        # so its absence witnesses nothing. Dropped and NAMED, never silently:
        # an agent that really meant it can re-record deliberately.
        unwitnessed: list = []
        unproven: list = []   # (step, kind, which, is_first_step)
        for _n, (idx, st) in enumerate(zip(action_ix, kept)):
            if st.expect:
                ever = self._checks([r for r in live[:idx] if not r["mutates"]])
                # ASKED EXPLICITLY, because `1 in (True, 0)` is True in Python
                # -- a terser emptiness test read a count of ONE as a miss and
                # dropped the very disappearance it was written to keep.
                seen = {k for k, v in self._check_items(ever).items()
                        if not self._is_empty(k, v)}
                drop = [key for key, val in self._check_items(st.expect).items()
                        if self._is_empty(key, val) and key not in seen]
                for key in drop:
                    unwitnessed.append((_n, key[0], key[1]))
                    self._drop_check(st.expect, key)
        for _n, (idx, st) in enumerate(zip(action_ix, kept)):
            if not st.expect:
                continue
            prior = self._checks_before(live, idx)
            # PER CHECK, not per KIND. Since a step may now carry several
            # checks of one kind, comparing `expect["query"]` wholesale missed
            # a step where only one of them was hollow -- and reporting a
            # partial hollow as "this flow would pass even if the step did
            # nothing" asserts more than is known (#63 round two, R2-D4).
            now, before = self._check_items(st.expect), self._check_items(prior)
            same = sorted(k for k, v in now.items() if k in before and before[k] == v)
            if same:
                hollow.append((_n, ", ".join(x[0] for x in same), len(same) == len(now)))

            # A CHECK WITH NO PRIOR OBSERVATION IS NOT WRONG; IT IS UNEVIDENCED,
            # AND UNTIL NOW IT PASSED THROUGH IN SILENCE.
            #
            # `hollow` catches an assertion that CANNOT fail (same value before
            # and after). It cannot catch one that is simply WRONG — if the
            # agent counts 5 where the truth was 6, that assertion is false,
            # stable, and replays green forever. Detecting a wrong observation
            # is an oracle problem and this recorder is not going to pretend to
            # solve it.
            #
            # What IS decidable is whether anything in the recording
            # establishes that the check can change at all. A check observed
            # earlier with a DIFFERENT value is witnessed: the step provably
            # moved it. A check never observed before is not — nothing here
            # says it would have failed on the page as it was. That is a fact
            # about the evidence, not a verdict on the value, and it is said
            # as exactly that.
            #
            # It makes review TARGETED rather than uniform, which is the whole
            # of the answer: the re-grader for a recorded assertion is a human
            # reading a small JSON diff, and this tells them which lines
            # actually need reading.
            for k in sorted(now):
                if k not in before:
                    unproven.append((_n, k[0], k[1] if len(k) > 1 else "", _n == 0))

        # AN ASSERTION MAY ONLY NAME A VALUE THAT HAD BEEN TYPED BY THE TIME IT
        # WAS OBSERVED, and the restriction was already written one step lower
        # for TARGETS while this half matched on bare string equality (#21 --
        # one concept, two spellings, and the untagged copy is the one that
        # drifted).
        #
        # Found live: a flow read an invoice's Reference at step 6 and typed
        # that same string as a project name at step 9, so `_paramize` rewrote
        # the step-6 assertion to `text: "{{project_name}}"`. A default replay
        # is fine and that is what makes it dangerous -- but
        # `run_flow(vars={"project_name": "x"})` then asserts that the
        # INVOICE's reference is "x", which is a claim about the app's own data
        # that the caller never made. App DATA THE FLOW READ had been turned
        # into a parameter because a later step happened to type the same
        # characters.
        #
        # `<=`, NOT `<`, and the difference is the whole of #54: a target
        # exists BEFORE its step runs, so it cannot carry a value that step
        # types; an expectation is observed AFTER, so a value typed BY THAT
        # STEP legitimately appears in it -- type a name, then assert the name
        # is on screen. Anything introduced LATER was not typed yet when this
        # was observed, so an equal string there is a coincidence.
        for _n, st in enumerate(kept):
            if st.expect:
                by_now = {nm for nm, at in var_at.items() if at <= _n}
                st.expect = _paramize(st.expect, only=by_now)

        # ...AND SO MUST THE TARGET, FOR THE SAME REASON ONE STEP LOWER.
        #
        # #54 connected the typed INPUT to the ASSERTION and left the TARGET
        # disconnected, which is the same defect one field over (#21). A flow
        # that types a name and then ACTS ON THE THING IT JUST NAMED carries
        # that name in a descriptor, and an override does not reach it:
        #
        #   run_flow(vars={"project_name": "beta-svc"})
        #     step 0  fill_form   value="{{project_name}}"   -> types beta-svc
        #     step 1  computer    target name="atlas-svc"    -> looks for the
        #                                                       RECORDED name
        #
        # Measured both directions with a fake bridge. Against a clean app the
        # step cannot resolve and the run pauses saying the control is gone --
        # loud, and a false description of what happened, since the flow itself
        # renamed it. Against an app that still holds the record a PREVIOUS run
        # made (no fixture reset, which is #54's own INHERENT 5.2), it resolves
        # to the OLD record, acts on it, and the url postcondition -- stale in
        # exactly the same way, because a url merely CONTAINS the value -- then
        # confirms it. PASSED, wrong record, no signal: the #10/#11/#12 family.
        #
        # It is not hypothetical. `crm-records-filter.flow.json`, recorded live
        # against a real app, has step 2 targeting `name='ZZ Flow'` -- the text
        # step 1 typed, which became that input's accessible NAME once the
        # placeholder was displaced. The flow's own variable breaks the flow.
        #
        # ONLY VARIABLES TYPED BY AN EARLIER STEP, and that restriction is what
        # keeps this from being a guess. A target exists BEFORE its step runs,
        # so it cannot have been named by a value that step (or a later one)
        # has not typed yet -- a coincidence like typing "Save" at step 5 and
        # clicking a "Save" button at step 2 is excluded by the recording's own
        # order. The residual coincidence -- type "Save", then click an
        # unrelated "Save" -- is named in `review` rather than hidden, because
        # the person who re-grades a recorded step is reading the diff (#68).
        #
        # EXACT EQUALITY, same rule as the assertion half: substituting a short
        # value inside a longer string is the guess #27/#28 removed from every
        # path that decides something.
        for _n, st in enumerate(kept):
            if not st.targets:
                continue
            earlier = {nm for nm, at in var_at.items() if at < _n}
            if not earlier:
                continue
            before = json.dumps(st.targets, sort_keys=True, ensure_ascii=False)
            st.targets = _paramize(st.targets, only=earlier)
            after = json.dumps(st.targets, sort_keys=True, ensure_ascii=False)
            if after != before:
                used = sorted(set(re.findall(r"\{\{([A-Za-z0-9_]+)\}\}", after))
                              & earlier)
                st.review.append(
                    f'parameterised: this step is targeted by '
                    f'{", ".join("{{" + u + "}}" for u in used)}, the value an '
                    f'earlier step types, so an override follows it here. If the '
                    f'control is named that by coincidence rather than because '
                    f'this flow produced it, re-record or edit the target back '
                    f'to the literal')

        _require = _paramize(self._require_before(live))

        # ONE OWNER FOR THE LANDING STATE. The observations that become the
        # precondition are, by construction, the ones that sat between the
        # last navigational call and the first real action -- which is exactly
        # the window `_expect_after` gave to that navigational STEP. Leaving
        # them in both places would make the step's postcondition fire first
        # and the precondition never speak, which is the shape that kept
        # `require` silent in the first place. They move.
        _first_real = next((n for n, st in enumerate(kept)
                            if st.name not in NAVIGATIONAL), None)
        if _first_real is None:
            # Every step is navigational, so there is no action for a
            # precondition to precede.
            _require = {}
        elif _require and _first_real > 0:
            _moved_ix = _first_real - 1
            kept[_moved_ix].expect = {}
            # ...AND ITS REVIEW LINES GO WITH THEM, or the step carries a
            # warning about a check it no longer has. The three lists above were
            # computed while that step still held its expect, and the loops that
            # WRITE them run below this, so without the filter a reviewer
            # reading the diff is pointed at a line that is not there.
            # REPRODUCED LIVE, not inferred: re-recording
            # acme-invoices-drilldown through the real MCP path left
            #   step 1 navigate  expect=[]  review=["unproven: location was
            #                                       first observed AFTER…"]
            #   require: {"path": "/login"}
            # It is not merely misplaced. `unproven` means "nothing earlier
            # observed this with a different value", which is TRIVIALLY true of
            # a precondition -- it IS the first thing observed -- so the line is
            # meaningless in the only place it could belong. Same for `hollow`.
            #
            # FILTERED BY INDEX, before those loops, rather than stripped by
            # prefix afterwards: a prefix list ("hollow:", "unproven:",
            # "dropped:") is the hand-kept list this project keeps deleting and
            # would go stale the next time a review line is added.
            hollow = [h for h in hollow if h[0] != _moved_ix]
            unwitnessed = [u for u in unwitnessed if u[0] != _moved_ix]
            unproven = [u for u in unproven if u[0] != _moved_ix]

        # ...AND `require` IS REVIEWED BY NOTHING AT ALL, which is the gap one
        # field over. The three loops above walk `kept`, so a precondition is
        # subject to no analysis of any kind.
        #
        # `hollow` and `unproven` are meaningless there for the reason just
        # given. An unwitnessed ABSENCE is not: #64's rule is that a search
        # which found nothing becomes a permanent "this must never appear", and
        # a mistyped pattern is absent for ever. In a precondition it cannot be
        # dropped by that rule -- nothing precedes the landing state, so NO
        # absence there can ever be witnessed, and dropping them all would
        # delete a real capability ("the cart is empty when this flow starts" is
        # only expressible as an absence, and one recorded flow on disk uses
        # exactly that). So it is NAMED rather than dropped, on the step the
        # precondition guards, which is where a reader of the diff is looking.
        if _require and _first_real is not None:
            _abs = [k for k, v in self._check_items(_require).items()
                    if self._is_empty(k, v)]
            if _abs:
                kept[_first_real].review.append(
                    f'require-absence: this flow STARTS by requiring that '
                    f'{", ".join(repr(k[1]) if len(k) > 1 else str(k[0]) for k in _abs)} '
                    f'be absent. Nothing precedes a precondition, so no absence in '
                    f'one can be witnessed the way #64 witnesses a step\'s: a '
                    f'mistyped pattern is absent for ever and this check then '
                    f'passes for ever. Keep it if the emptiness is the starting '
                    f'state you meant; it was not dropped, because that is the '
                    f'only way to say so.')

        # WHAT THE RECORDING COULD NOT VOUCH FOR, written INTO THE FILE. #68
        # worked out which assertions carry no evidence and then printed it
        # once, at stop, into a transcript -- while the person it was written
        # for is reading the JSON diff, where it was not. Same lines, now in
        # the artefact, so `--check-only` and CI can print them too.
        for _n, _which, _all in hollow:
            kept[_n].review.append(
                f'hollow: {"every check" if _all else _which} had this value '
                f'BEFORE this step ran, so the step could do nothing and still '
                f'pass')
        for _n, _kind, _which in unwitnessed:
            kept[_n].review.append(
                f'dropped: the {_kind} for {_which!r} found nothing and was never '
                f'seen present, so its absence witnesses nothing')
        for _n, _kind, _which, _first in unproven:
            kept[_n].review.append(
                f'unproven: {_kind}{" " + repr(_which) if _which else ""} was first '
                f'observed AFTER this step'
                + (' (inherent: nothing precedes the first step)' if _first else
                   ', so nothing here says it would have failed before'))

        # ...AND THE ONE THAT CATCHES A FALSE **PASS** RATHER THAN A WEAK ONE.
        #
        # DEMONSTRATED, on a flow recorded against a live grocery SPA and
        # shipped an hour earlier. Its target is
        #     name="Добавить" section=main under="Консервы"
        # and its assertion is `[aria-label="Убрать"] count 1`. Point the same
        # step at the THIRD «Добавить» under a different section -- a completely
        # different product -- and the replay reports PASS 3/3 in 0.86s, because
        # "one remove button exists" is true whichever product you add. The
        # precondition does not save it either: `search 'Оливки' min 1` is a
        # page-level fact, true whether or not the olives were the thing added.
        #
        # #57 catches an assertion that CANNOT fail and #68 one that carries no
        # evidence. Both are about the check's own history. This is a different
        # axis: the check is live, it changed, it is perfectly real -- and it
        # does not mention the thing the step acted on, so it cannot tell a
        # correct action from one that landed on a neighbour.
        #
        # GATED ON THE TARGET HAVING NEEDED DISAMBIGUATION, because that is what
        # makes a neighbour possible. A step whose target resolved on its own
        # name has nothing to be confused with, and warning there would fire on
        # the commonest shape there is -- click Submit, assert the url changed,
        # where the url has no reason to contain the word Submit. That is #15's
        # always-on warning, which this project has priced once and deleted
        # twice. "Needed disambiguation" is read from the recording rather than
        # guessed: an ordinal was stored (`of` is not None), or the level that
        # resolved it had to reach past tag+role+name+section into `under`/
        # `near` -- both facts the descriptor already carries.
        for _n, st in enumerate(kept):
            if not st.targets or not st.expect:
                continue
            _blob = json.dumps(st.expect, ensure_ascii=False)
            for _path, _t in st.targets.items():
                if not isinstance(_t, dict):
                    continue
                # THE DESCRIPTOR THAT RESOLVED IT, not the full one.
                # `build()` ALWAYS stores a `full` carrying under/near, so
                # reading it asks "does this page have a heading above the
                # control" rather than "did the ladder have to reach for one".
                # An uninformed audit measured the difference on the 28 real
                # recorded flows: reading `full` fires on 47 of 76 targets
                # (62%), including 42 of 69 targets that resolved at LEVEL 1 --
                # unique on their own name, the exact population the gate's own
                # comment says it exists to spare. Reading `desc` fires on 7%,
                # and the Добавить case this rule was derived from still fires,
                # because there `under` is in `desc`. One field, measured both
                # ways before changing it.
                _d = _t.get("desc") or {}
                _needed = _t.get("of") is not None or bool(
                    (_d.get("under") or "").strip() or (_d.get("near") or "").strip())
                if not _needed:
                    continue
                # Every token that says WHICH element this is, as opposed to
                # what KIND it is. tag/role/type/section are shared by the
                # neighbours, so they identify nothing here.
                _ident = [str(_d.get(k) or "").strip()
                          for k in ("name", "under", "near")]
                _ident = [t for t in _ident if len(t) >= 2]
                if not _ident or any(t in _blob for t in _ident):
                    continue
                st.review.append(
                    'unscoped: this step had to be disambiguated from similar '
                    'elements, and none of what identifies it '
                    f'({", ".join(repr(t) for t in _ident)}) appears in its '
                    'assertions -- so they would also pass if the action landed '
                    'on one of its neighbours. Assert something that names THIS '
                    'record, not just that something changed')

        # WHEN *EVERY* CHECK IS UNEVIDENCED, THE STEP IS AS UNGUARDED AS ONE
        # WITH NO CHECKS AT ALL -- and the runner's dead-click guard could not
        # see that, because it gates on `not step.expect` and a hollow check is
        # still a truthy expect. So the at-risk population #57 and #68 exist to
        # IDENTIFY was precisely the population that guard skipped.
        #
        # Decided HERE rather than by parsing these sentences at replay time:
        # the recorder already knows which checks were hollow or unproven, and
        # re-deriving it from prose would be a second spelling of a fact we
        # hold (#21). The runner keys on the `unevidenced:` prefix alone.
        #
        # NOT a failure by itself. Unevidenced is not wrong (#68), and a step
        # whose assertions merely lack evidence still passes on a normal run.
        # It only decides the tie when the tool ALSO reports it did nothing.
        # PER CHECK, NOT PER KIND -- the same correction the `hollow` branch 14
        # lines above already carries, and for the same reason (#63 R2-D4).
        # `_check_items` keys a check by (kind, which), so two `query` checks on
        # one step are two keys. Rolling them up to `str(_kind)` made ANY
        # unproven query mark EVERY query on that step as unevidenced.
        #
        # MEASURED on a real recording: a step carrying a WITNESSED
        # `query '.backdrop:not([hidden]) [role=dialog]' == 0` (seen at 1 the
        # step before) beside an unproven `query '.flash'` was reported
        # "every check on this step is hollow or unproven". Twice wrong: it
        # over-claims to a human reading `review`, and the runner keys on this
        # exact prefix to decide the dead-click tie, so a step that DOES have a
        # falsifier was being treated as one that does not.
        _unev: dict = {}
        for _n, _which, _all in hollow:
            _unev.setdefault(_n, set())
            _unev[_n] |= ({"*"} if _all else {x.strip() for x in _which.split(",")})
        for _n, _kind, _which, _first in unproven:
            # Register what the hollow side registers: the identifying string
            # when there is one, so the two halves compare like with like.
            _unev.setdefault(_n, set()).add(
                str(_which) if _which else str(_kind))
        for _n, _flagged in _unev.items():
            _keys = self._check_items(kept[_n].expect or {})
            if not _keys:
                continue
            # The check's own identifier, falling back to its kind for `url`,
            # which has no second element.
            _names = {str(k[1]) if len(k) > 1 and k[1] is not None else str(k[0])
                      for k in _keys}
            if "*" in _flagged or _names <= _flagged:
                kept[_n].review.append(
                    'unevidenced: every check on this step is hollow or unproven, '
                    'so none of them is known to be able to fail')
        # AN ABSENCE ALONE IS SATISFIED BY A BLANK PAGE. `absent: true` and
        # `count: 0` are both true of an empty document, of a crashed SPA, and
        # of a session that bounced the flow to a login screen -- so a step
        # whose ONLY assertions are disappearances passes when the app is
        # gone, which is the opposite of what it was recorded to check.
        #
        # And the settle window points the wrong way for it: a presence check
        # gets STRONGER as a page settles, an absence check gets weaker (#55's
        # window helps one and not the other).
        #
        # The fix needs no new signal, because the recorder already observed
        # one. The url at that moment is a POSITIVE co-assertion: a blank page
        # or a bounce to /login fails it, while the recorded disappearance
        # still has to happen. Added only when every check on the step is an
        # absence -- a step that already carries a positive check needs
        # nothing, and adding one there would be noise.
        for _n, (_ix, _st) in enumerate(zip(action_ix, kept)):
            _items = self._check_items(_st.expect or {})
            if _items and all(self._is_empty(k, v) for k, v in _items.items()):
                _url = (_st.expect or {}).get("url")
                if not _url:
                    # `_checks_before` returns an EXPECT-shaped dict, not the
                    # keyed `_check_items` shape -- so a ("url",) tuple lookup
                    # silently never matches. Same shape-confusion class as
                    # #16's rule: it produced a plausible "no url observed"
                    # rather than an error.
                    _url = self._checks_before(live, _ix).get("url")
                if _url:
                    _st.expect["url"] = _url
                    _st.review.append(
                        'anchored: every assertion on this step was a '
                        'disappearance, which a blank page also satisfies, so '
                        'the url observed at that moment was added as a '
                        'positive co-assertion')
                else:
                    _st.review.append(
                        'UNANCHORED ABSENCE: every assertion on this step is a '
                        'disappearance and no url was observed to anchor it, so '
                        'a blank page or a bounce to a login screen would also '
                        'pass. Re-record with an observation of something that '
                        'must still be PRESENT.')

        # A SEARCH FOR WHAT YOU TYPED IS SATISFIED BY THE APP REPEATING IT BACK.
        #
        # DEMONSTRATED on a real recorded flow: its only final assertion is
        # `search_page("{{investor_name}}") min 1`, and replaying it where the
        # Add silently fails and the page renders
        #     Could not add ZZ Flow Watch Two: … already exists
        # gives PASSED 5/5 with no record created. The name is in the ERROR, so
        # the check holds. Every `search` check in the corpus is `min: 1`
        # presence, and presence of a string you supplied is the one thing an
        # app will echo back whatever the outcome -- in a validation message, in
        # the field itself, in a confirmation, in a breadcrumb.
        #
        # Decidable from what the recorder already holds: `_paramize` has
        # rewritten the pattern to `{{name}}` exactly when it IS a value this
        # flow types. No guess about error wording, no vocabulary, and nothing
        # that needs to know what the app says.
        #
        # A WARNING, NOT A REFUSAL -- same posture as `hollow` and `unproven`.
        # Searching for what you typed is often the only thing a flow CAN assert,
        # and the recorder does not get to overrule the person who drove it.
        for _n, _st in enumerate(kept):
            _exp = _st.expect or {}
            _ss = _exp.get("search")
            for _one in (_ss if isinstance(_ss, list) else ([_ss] if _ss else [])):
                _pat = str((_one or {}).get("pattern") or "")
                _vars_in = re.findall(r"\{\{([A-Za-z0-9_]+)\}\}", _pat)
                if not _vars_in:
                    continue
                _st.review.append(
                    f'echo: this step asserts that the page CONTAINS '
                    f'{", ".join("{{" + v + "}}" for v in _vars_in)}, which is a '
                    f'value this flow TYPES. An app repeats your input back in a '
                    f'validation message, in the field itself and in a '
                    f'confirmation alike, so the check can hold whether the '
                    f'action succeeded or failed. Assert something the app '
                    f'PRODUCES — a row count, an id, a status — alongside it')

        for _n, _st in enumerate(kept):
            for _p, _t in (_st.targets or {}).items():
                if unwitnessed_ordinal(_t):
                    _st.review.append(
                        f'positional: {_p} is one of {_t.get("of")} controls that are '
                        f'identical in every declared field AND in their surroundings, '
                        f'so this step is pinned by POSITION alone — and it does not '
                        f'take a user to break it. A re-sort moves them; so does '
                        f'CHURN, a recency list that gains one row at the top and drops '
                        f'its oldest, which leaves the count and the order identical '
                        f'while every index shifts by one; and so does a VIRTUALISED '
                        f'list, where the crowd is the rendered WINDOW rather than the '
                        f'data, its size does not change when it scrolls, and therefore '
                        f'the composition check that catches a row being added or '
                        f'removed can never fire at all. Measured live on a 200-record '
                        f'window of ten: recorded REC-1003, replayed REC-1053, no '
                        f'refusal and no note. '
                        f'Measured on 20 frozen sites with a churn arm: the unwitnessed '
                        f'half bound to the WRONG element 100% of the time with 0% '
                        f'refusals. An inbox, an audit log or a Latest-invoices table '
                        f'churns between two CI runs on its own')
                if _t.get("untargetable"):
                    _st.review.append(
                        f'untargetable: {_p} was described from an element the '
                        f'collector does not consider actionable, so this step will '
                        f'fail to resolve at replay')

        # FOUR THINGS THE CALL ITSELF DECLARED, each said at the one moment it
        # is cheap to act on: the agent is still driving.
        _dead: list = []
        _blank: list = []
        _opaque: list = []
        _unasserted: list = []
        for _n, (_ix, _st) in enumerate(zip(action_ix, kept)):
            _r = live[_ix]

            # (a) THE TOOL SAID THE PAGE DID NOT REACT. `NOT DONE:` already
            #     drops a step at compile, and `NO EFFECT:` -- the other token
            #     the extension emits, from the same ok/not-ok branch -- was
            #     read only by the RUNNER. So a click the extension itself
            #     reported as having no detectable effect was compiled in as a
            #     real step and said nothing to the person recording it, who is
            #     the only one who can still re-click it or find out why.
            #     NOT a drop: "no DETECTABLE effect" is not "no effect" (a
            #     native select opening, a focus change, a canvas repaint all
            #     produce it), which is exactly why the runner treats it as
            #     fatal only for a step with nothing that could catch it.
            if no_effect(_r.get("result")):
                _dead.append(_n)
                _st.review.append(
                    'no-effect: the tool reported NO DETECTABLE EFFECT for this '
                    'step — it compared URL, DOM and text around the click and '
                    'none of them moved. That is not proof nothing happened (a '
                    'native select opening and a focus change both look like '
                    'this), but a step that really did nothing is a step this '
                    'flow will assert around for ever. Check it, then re-record')

            # (b) AN INPUT THAT IS NOT A DESCRIPTOR AND NEVER WILL BE. A
            #     coordinate is a point and an imageId is a handle into the
            #     recording session's own memory; both are written verbatim and
            #     both mean something different on the next run. The comment
            #     above REF_KEYS has claimed the recorder marks these since the
            #     day it was written, and nothing did (principle 18).
            for _k, _why in UNRESOLVABLE_INPUTS.items():
                if _k in (_st.input or {}):
                    _opaque.append((_n, _k))
                    _st.review.append(f'opaque-input: {_k} is {_why}')

            # (d) A CONTROL WAS PRESSED THAT THIS STEP RECORDED NOTHING ABOUT.
            #     `fill_form(submit=True)` with no `submit_ref` lets the submit
            #     AUTO-DETECT, which is correct and is #24's rule -- the picker
            #     answers from `type="submit"` or HTML's implicit submit, never
            #     from a label -- so a relabelled button is still the declared
            #     submit and the replay presses it. What is wrong is that the
            #     recording says nothing about the reduced assertion surface.
            #
            #     Found live: a ten-step flow recorded this way, and `--chaos
            #     rename` (which relabels the login button) PASSED it 10/10,
            #     while `acme-create-project`, recorded with an explicit
            #     `submit_ref`, fails at step 1 under the same flag. Measured
            #     here before the rule was written: with `submit_ref` the step
            #     carries targets `['fields.0', 'submit_ref']`, with bare
            #     `submit: true` it carries `['fields.0']` -- the same shape as
            #     a step that pressed nothing at all.
            #
            #     A REVIEW LINE, NEVER A REFUSAL, and gated on the step really
            #     having submitted: auto-detect is a legitimate choice (it is
            #     what survives a relabel), and the recorder does not get to
            #     overrule the person who drove it. Keyed on the step's own
            #     DECLARED input rather than on a list of tool names.
            #     THE TEST IS THE TARGET, NOT THE INPUT. By compile time a ref
            #     has been rewritten into a descriptor and removed from
            #     `input`, so `input.submit_ref` is absent in BOTH arms and the
            #     first version of this rule flagged the explicit one too.
            #     Caught by running all three arms rather than the one the rule
            #     was written for.
            _in = _st.input or {}
            if _in.get("submit") and "submit_ref" not in (_st.targets or {}):
                _unasserted.append(_n)
                _st.review.append(
                    'submit-unasserted: this step SUBMITTED by auto-detect, so '
                    'it recorded no descriptor for the control it pressed. The '
                    'replay re-picks that control from the document each run, '
                    'which is what makes it survive a relabel — and it also '
                    'means a change to that control is not something this step '
                    'can catch. Pass submit_ref to assert which control it is')

            # (c) A LINK THAT OPENS A TAB THIS FLOW CANNOT FOLLOW. `newTab` is
            #     `target="_blank"` read off the element, so it is declared
            #     rather than inferred -- and it is the mechanism behind the
            #     implicit half of the tab divergence `_single_tab` catches
            #     explicitly: once the popup is active, a call that names no
            #     tabId goes THERE while the replay stays here, and no tabId in
            #     the recording says so.
            #     Only when the recording CONTINUED: a flow that ends on the
            #     click has nothing left to mis-target, and warning there would
            #     be the always-on noise #15 priced.
            if _n < len(kept) - 1:
                for _p in ((_r.get("flags") or {}).get("newTab") or []):
                    _blank.append(_n)
                    _st.review.append(
                        f'opens-new-tab: {_p} names a link declaring '
                        f'target="_blank", so activating it opens a tab the PAGE '
                        f'owns. A replay stays in the tab it started in and '
                        f'follows only a tab the flow opened itself with '
                        f'tabs_create_mcp, so any later step that was driven in '
                        f'that new tab will replay against this one')

        # THE ORIGIN THE FLOW ACTS ON, which was a declared field that nothing
        # ever filled: `_FlowRecorder(name, entries_fn)` is constructed without
        # one, so every flow ever recorded shipped `origin: ""`. Harmless only
        # because run_flows._origins() falls back to parsing step urls -- i.e. a
        # field whose emptiness was covered by a workaround, which is how a
        # contract rots quietly (#30's `delta` and C12). Taken from the first
        # navigate, which is the step that decides where the flow runs.
        if not self.origin:
            for r in live:
                u = (r.get("input") or {}).get("url")
                if isinstance(u, str):
                    m = re.match(r"^(https?://[^/]+)", u)
                    if m:
                        self.origin = m.group(1)
                        break

        # A RECORDING THAT COMPILED DOWN TO NOTHING THAT ACTS. Four separate
        # rules drop a step -- an errored call, a tool that said it did not act,
        # a ref that could not be described, a typed value addressed by selector
        # -- and each names itself, but nothing said what was LEFT. Measured on
        # a fixture whose Delete goes through a native confirm(): the click
        # timed out behind the dialog, was dropped as an error, and the saved
        # flow was one `navigate` with a path assertion. It replays green for
        # ever and tests nothing about deleting.
        #
        # Zero steps is refused outright by the runner; this is the shape just
        # above it, where a landing-page smoke test is a legitimate if weak
        # thing to want, so it is said rather than refused.
        if kept and all(s.name in NAVIGATIONAL for s in kept):
            self.notes.append(
                f"every step that survived is a NAVIGATION, so this flow opens a "
                f"page and asserts what is on it and never acts on the app. If "
                f"that is the test you meant, it is a fine one; if an action was "
                f"dropped above, fix that and re-record.")

        flow = Flow(
            name=self.name, origin=self.origin,
            recorded_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
            viewport=self.viewport,
            lang=self.lang,
            vars=variables, require=_require,
            steps=kept,
        )
        report = {
            "steps": len(kept),
            "dropped_errors": dropped_err,
            "dropped_observations": dropped_obs,
            "asserted": sum(1 for s in kept if s.expect),
            # NAMES ONLY. The report is printed to the agent and lands in a
            # transcript, so it says which secret is needed and never which
            # value was typed.
            "secrets": sorted(set(redacted)),
            "vars": sorted(variables),
            "require": sorted(flow.require),
            "hollow": hollow,
            "unwitnessed_absence": unwitnessed,
            "unproven": unproven,
            "no_effect": _dead,
            "opaque_inputs": _opaque,
            "opens_new_tab": sorted(set(_blank)),
            "submit_unasserted": sorted(set(_unasserted)),
            "off_tab": off_tab,
            "notes": self.notes,
        }
        return flow, report

    @staticmethod
    def _single_tab(live: list) -> tuple:
        """Keep only the calls a one-tab replay can reproduce.

        -> (kept, [(tool, tabId) dropped], the tab the flow runs in)

        THE TAB IN FORCE is the first one any call names, and it changes only
        where the RUNNER's does: at a `tabs_create_mcp`, whose result announces
        exactly one id (#58, and the same rule the batch threads since #46).
        A call naming any other tab is a call the replay will make somewhere
        else, so it is not kept.

        A call that names NO tab says nothing either way -- it went to whatever
        was active, which the replay cannot know -- so it is kept and nothing is
        claimed about it. That is the residue, and it is the shape the `newTab`
        review line covers from the other end: the CLICK that opens the tab is
        declared even when the calls after it are not addressed explicitly.
        """
        cur = None
        keep, off = [], []
        for r in live:
            tab = (r.get("input") or {}).get("tabId")
            if cur is None and tab is not None:
                cur = tab
            if tab is not None and cur is not None and tab != cur:
                off.append((r["name"], tab))
                continue
            keep.append(r)
            if r["name"] == "tabs_create_mcp":
                made = created_tab(r.get("result"))
                if made is not None:
                    cur = made
        return keep, off, cur

    @staticmethod
    def _checks(records: list, keep_first: bool = False) -> dict:
        """Turn a run of OBSERVATIONS into declared checks.

        One function for both directions: the observations after an action are
        its postconditions, and the ones before the first action are what the
        flow expects to start from. Two copies would drift, and they would
        drift silently because each is only exercised by one half of the tests
        (#21).

        Only observations that SUCCEEDED become checks, and only ones whose
        answer is a number or a url -- never the prose of a listing, which
        changes for a hundred innocent reasons. A weak check is worse than
        none, because a flow that cannot fail still reports green.

        THREE THINGS THE GENERALITY EVAL (#63) FOUND HERE, all in `setdefault`:

        * ZERO IS AN ANSWER and it was being thrown away. `if hits`/`if tot`
          treats a miss as nothing observed, so an observation that something
          is GONE could not become an assertion -- an agent confirmed a modal
          had closed three separate ways and all three were discarded, leaving
          a step that passes if Close does nothing. `query_total`'s own
          docstring argues zero must be distinguishable from an unreadable
          result, and returns 0 rather than None for exactly that; this
          collapsed them again one function later.
        * THE FIRST OBSERVATION WON, so a stale read beat a fresh one. After a
          navigating click the first `get_url` read the document being
          REPLACED; the agent re-read it a moment later and got the right one;
          the recorder kept the first and baked a wrong url into the flow.
          Later is strictly more settled, and everything before the next ACTION
          still belongs to this step -- so last wins. `keep_first` is for
          `_checks_before`, which feeds records in REVERSE and therefore wants
          the first it encounters.
        * ONE SLOT PER KIND discarded the rest. Two `query_elements` after one
          action kept only the first, and the dropped one was the content check
          -- so the flow asserted a row COUNT where the agent had checked that
          every row said "Edinburgh". Checks are now keyed by what they look
          at, so different selectors and different patterns coexist.
        """
        exp: dict = {}
        _q: dict = {}
        _s: dict = {}

        def _put(d, k, v):
            if keep_first:
                d.setdefault(k, v)
            else:
                d[k] = v

        for r in records:
            name, res = r["name"], r["result"] or ""
            if name == "get_url":
                # AN OBSERVATION THAT SAYS IT READ THE WRONG PAGE IS NOT A
                # POSTCONDITION. #61 made get_url name an in-flight navigation;
                # compiling that read into an assertion is how the arXiv flow
                # came to assert the url it was navigating AWAY from.
                if "IN FLIGHT" in res:
                    continue
                m = re.search(r'"url"\s*:\s*"([^"]+)"', res)
                if m:
                    _put(exp, "url", m.group(1))
            elif name == "read_page":
                # THE ONE OBSERVATION EVERY AGENT MAKES, AND IT CONTRIBUTED
                # NOTHING. `require` is derived from the records between the
                # landing navigation and the first action, and the opening both
                # `instructions=` (#45) and browser_batch's description (#46)
                # teach is `tabs_create_mcp -> navigate -> read_page`. Measured
                # across flows/*.flow.json: 1 of 20 carried a `require`, and
                # that one was recorded to demonstrate the feature.
                # ONLY the first line, which is `location.pathname +
                # location.search`. The rest of a listing is prose that changes
                # for a hundred innocent reasons, and the docstring above is
                # explicit that prose must never become a check.
                # A readiness banner can precede it, so this does not anchor on
                # line 0 -- it finds the line, within a short head so a page
                # whose TEXT happens to contain the phrase cannot supply one.
                for _ln in res.split("\n", 6)[:6]:
                    if _ln.startswith("Current URL: "):
                        _pv = _ln[len("Current URL: "):].strip()
                        if _pv.startswith("/"):
                            _put(exp, "path", _pv)
                        break
            elif name == "search_page":
                hits = search_hits(res)
                inp = r["input"] or {}
                pat = inp.get("pattern")
                # THE FLAGS ARE PART OF THE ASSERTION, not of the call. A regex
                # recorded and replayed as a literal can never match: measured
                # in round two of #63, an agent asserted
                # `Showing 1[–-]50 of [\d,]+ results` with regex=True, got one
                # match, and the replay searched that string literally and
                # failed the flow. The agent reached for a regex deliberately,
                # because the header carries a COUNT that drifts -- so dropping
                # the flag silently downgrades the robust assertion to the
                # brittle one. `css_scope` was dropped the same way and made a
                # scoped check pass for the wrong reason, over the whole page.
                _flags = {k: inp[k] for k in ("regex", "css_scope", "case_sensitive")
                          if inp.get(k)}
                if hits == 0 and pat:
                    # ABSENCE, asserted as absence. The agent looked and it was
                    # not there, which is half of what a UI test checks.
                    _put(_s, pat, {"pattern": pat, "absent": True, **_flags})
                elif hits and pat:
                    # PRESENCE, not the exact tally. A page-wide text search is
                    # genuinely volatile -- a toast saying "Created X"
                    # legitimately turns 1 hit into 2 -- and the question this
                    # check is really asking is "is it there". The observed
                    # count is kept for the reader, not asserted on.
                    _put(_s, pat, {"pattern": pat, "min": 1, "observed": hits, **_flags})
            elif name == "query_elements":
                tot = query_total(res)
                sel = r["input"].get("selector")
                if tot is not None and sel:
                    # EXACT, because that is what was observed. "At least N" is
                    # a weaker claim than the run made and cannot see anything
                    # being ADDED: measured live, a row injected above the
                    # table left the flow green at min=4 against 5 rendered.
                    chk = {"selector": sel, "count": tot}
                    # THE TEXT THAT WAS READ, when the query named ONE element.
                    # Without it a content check compiles to an existence check:
                    # `#combo1 == 1` is true whatever the combobox displays.
                    # Only for a single match -- across several the text belongs
                    # to no particular one -- and never when the step's own
                    # input was what produced it, which `_paramize` turns into a
                    # variable so an override follows.
                    if tot == 1:
                        txt = query_first_text(res)
                        if txt:
                            chk["text"] = txt
                        # AND THE ATTRIBUTES, which is where a typed value
                        # lives. An <input> has no text, so `text` alone left
                        # every typing step asserting existence -- the one
                        # action a UI test performs most often (#63 round two).
                        att = query_first_attrs(res)
                        if att:
                            chk["attrs"] = att
                    _put(_q, sel, chk)
        if _s:
            exp["search"] = list(_s.values()) if len(_s) > 1 else next(iter(_s.values()))
        if _q:
            exp["query"] = list(_q.values()) if len(_q) > 1 else next(iter(_q.values()))
        # ONE FACT, ONE SPELLING (rule 17). `url` is strictly stronger -- it
        # carries the origin and any fragment -- so when the agent actually read
        # it, the weaker restatement of the same fact is dropped rather than
        # checked twice. `path` is the fallback for the common case where it
        # never asked.
        if "url" in exp:
            exp.pop("path", None)
        return exp

    @classmethod
    def _expect_after(cls, live: list, i: int) -> dict:
        """Postconditions = what the agent checked NEXT, before acting again."""
        run = []
        for r in live[i + 1:]:
            if r["mutates"]:
                break                       # the next action starts a new state
            run.append(r)
        return cls._checks(run)

    @classmethod
    def _settle_after(cls, live: list, i: int) -> int:
        """Milliseconds the agent actually waited for step i's checks to hold.

        MEASURED, not chosen. The shipped window was a flat 6s, and on a real
        app whose create -> table-refresh cycle takes ~11s the flow reported
        FAILED for an action that had SUCCEEDED -- the record was there, just
        not yet. A false negative is the safe direction and still a wrong
        answer, and the one number that would have fixed it was already in the
        recording: every call is timestamped.

        ONLY WHERE THE APP DEMONSTRATED IT WAS SLOW, which is the correction
        #63/D14 forced. The first version took the gap from the action to the
        last contributing observation -- which on a REAL recording is mostly
        the agent's own model turns (~3.6s each, #38), not the page. Measured:
        18,548ms recorded for a navigate and 16,465ms for a modal that opens in
        well under a second, so every replay then allowed ~18s of slack on
        steps needing none. The live-app figures #60 reported are inflated the
        same way.

        The fixture that motivated #60 had the right shape all along: an agent
        that checks, gets one answer, waits, and checks again and gets a
        DIFFERENT one. That change is the app saying "I was not ready yet". A
        single look says only that the agent got round to looking.

        So the bound is the gap from the action to the last moment any check
        CHANGED its answer, and with nothing changing it is zero. Note this had
        to be the answer CHANGING rather than a look that found nothing: since
        #63/D13 a zero IS an answer, so "found nothing" is a legitimate
        assertion rather than a failed attempt.
        """
        base = live[i].get("ts") or 0
        if not base:
            return 0
        first: dict = {}           # check key -> the FIRST answer seen for it
        best = 0.0
        for r in live[i + 1:]:
            if r["mutates"]:
                break
            for key, val in cls._check_items(cls._checks([r])).items():
                if key in first:
                    if first[key] != val:
                        best = max(best, r.get("ts") or 0)
                else:
                    first[key] = val
        return int(max(0.0, best - base) * 1000) if best else 0

    @staticmethod
    def _is_empty(key, val) -> bool:
        """Does this check say the thing was NOT there?"""
        if key[0] == "search":
            return val[0] is True                       # absent=True
        if key[0] == "query":
            return isinstance(val[0], int) and val[0] == 0 and val[0] is not True
        return False

    @staticmethod
    def _drop_check(exp: dict, key) -> None:
        kind, which = key[0], key[1] if len(key) > 1 else None
        if kind == "location":
            exp.pop("url", None)
            exp.pop("path", None)
            return
        cur = exp.get(kind)
        if cur is None:
            return
        field = "pattern" if kind == "search" else "selector"
        items = [c for c in (cur if isinstance(cur, list) else [cur])
                 if c.get(field) != which]
        if not items:
            exp.pop(kind, None)
        else:
            exp[kind] = items if len(items) > 1 else items[0]

    @staticmethod
    def _check_items(exp: dict) -> dict:
        """Each check as key -> answer, so two looks at one thing are comparable."""
        out: dict = {}
        # `url` AND `path` ARE ONE FACT, SO THEY SHARE ONE KEY (rule 17).
        # `path` is the newest check kind (#80) and this function predates it,
        # so it saw neither -- with two consequences, and the quiet one is the
        # worse. Loudly: a step whose path check is the only one that WITNESSES
        # anything was reported "every check on this step is hollow or
        # unproven, so none of them is known to be able to fail", which tells
        # the reviewer to distrust the soundest line on the step. Measured on a
        # six-step recording whose filter step carried exactly that shape, and
        # then falsified -- a `--vars` override made that run FAIL on precisely
        # the check the review had called incapable of failing. Quietly: a path
        # check that really IS hollow was never flagged at all, which is the
        # whole purpose of #57.
        #
        # Keyed together rather than separately because an earlier step that
        # read the URL and a later one that read the PATH are looking at the
        # same thing, and under two keys the second reads as never-before-seen.
        # Both reduce to pathname+search -- what `path` already is, and what
        # the runner reduces `get_url` to -- because comparing a whole url
        # against a path makes an UNCHANGED location look changed, which loses
        # a `hollow` warning. `_checks` drops `path` when `url` is present, so
        # the two never both appear on one step and nothing is overwritten.
        for _k in ("url", "path"):
            if _k in exp:
                _u = urlsplit(exp[_k])
                out[("location",)] = _u.path + (f"?{_u.query}" if _u.query else "")
        sv = exp.get("search")
        for s in (sv if isinstance(sv, list) else [sv] if sv else []):
            out[("search", s.get("pattern"))] = (s.get("absent"), s.get("observed"))
        qv = exp.get("query")
        for q in (qv if isinstance(qv, list) else [qv] if qv else []):
            out[("query", q.get("selector"))] = (q.get("count"), q.get("text"))
        return out

    @classmethod
    def _checks_before(cls, live: list, i: int) -> dict:
        """The most recent value the agent had seen for each check before step i.

        NOT "the run of observations immediately before", which was the first
        version and was too narrow to catch the case it was written for: the real
        shape is `count rows -> click to open a modal -> fill it -> count rows`,
        so the row count sits two steps back with an action in between, and
        stopping at that action found nothing to compare.

        Scans backwards across actions and takes the LATEST value per check --
        `_checks` uses setdefault, so feeding it reverse-chronologically keeps
        the most recent. The residual false positive is a value an intermediate
        action changed and another changed back, which is worth flagging anyway.
        Used ONLY to ask whether a postcondition witnesses anything.
        """
        return cls._checks([r for r in reversed(live[:i]) if not r["mutates"]],
                           keep_first=True)

    @classmethod
    def _require_before(cls, live: list) -> dict:
        """The state the flow EXPECTS TO FIND once it has got itself there.

        THIS USED TO BE STRUCTURALLY UNREACHABLE. It collected everything
        observed before the first MUTATING call -- and `tabs_create_mcp` and
        `navigate` both mutate, while the `instructions=` field (#45) and
        browser_batch's description (#46) both teach an agent to open with
        `tabs_create_mcp -> navigate -> read_page`. So the scan stopped before
        any observation could be made, and `require` is `{}` in all 19
        recorded flows and has never once fired. #50's headline capability
        ("nothing in the space does preconditions") had a reader and no
        writer.

        A NAVIGATIONAL call establishes WHERE the flow acts; it does not
        change the app. So it does not end the precondition -- it RESTARTS it,
        because an observation made before a navigation describes the page the
        flow is leaving. What is left is the landing state: what the agent saw
        after it had got itself to the app and before it first changed
        anything. That is the state #50 wanted -- a flow that begins at a
        login page, run while already signed in, is not at the login page once
        the navigate has happened, and saying so in one sentence beats failing
        at step 1 with "no element matches name='Sign in'".

        Still DERIVED rather than mandatory: an agent that acted without
        looking first records nothing here, and the flow runs as it always
        did.
        """
        run: list = []
        for r in live:
            if r["mutates"]:
                if r["name"] in NAVIGATIONAL:
                    run = []        # a navigation replaces where we are
                    continue
                break
            run.append(r)
        return cls._checks(run)
