"""What is wrong with a recorded flow, asked WITHOUT running it.

A replay tells you about one broken step at a time, because it stops at the
first target it cannot resolve. That is the right behaviour -- continuing past
a skipped step would act against a state the flow never established, which is
the silent-wrong-action class this whole feature exists to avoid -- but it
means a flow with three problems costs three round trips to discover, and two
of those discoveries happen AFTER the app has been mutated.

Most of what breaks a replay needs no browser at all. A variable nobody set, an
assertion that cannot fail, a step that presses a control it says nothing
about, an ordinal with nothing to witness it: every one of those is in the
file. This reports all of them in one answer, so the expensive round trips are
spent only on the one thing that genuinely needs the page.

WHAT IT CANNOT TELL YOU, said here because a survey that implied otherwise
would be worse than none. Whether step 7's target still resolves depends on the
page step 6 leaves you on, and naming a control on that page means loading it.
No amount of file analysis reaches it. Target drift on a page you have not
reached is irreducibly one round trip per page, and this does not pretend to
close it -- it closes everything else, so that round trip is the only one.

ONE SPELLING. `run_flows.py --check-only` and the `run_flow(survey=True)` tool
both render from `survey()`. They used to be the same questions asked twice,
which is the shape #111 measured the cost of: a published 43.9% describing
nothing that ran, because a probe and the code disagreed about one word.
"""
from __future__ import annotations

import os
from typing import Optional

from . import secrets as FS
from .model import NAVIGATIONAL, resolve_vars

# What a review line's kind MEANS, in the words a reader needs rather than the
# token the recorder wrote. Kinds are data (`unproven:`, `hollow:` ...) and the
# recorder may add one, so an unknown kind is reported under its own name
# rather than dropped -- the same rule as #62's on_fail validation, pointed at
# a field that is deliberately open.
KIND_MEANING = {
    "hollow": "the check had this value BEFORE the step too, so the step could "
              "have done nothing and it would still pass",
    "unproven": "the recording never observed this check beforehand, so the "
                "file cannot say whether it could have failed. NOT the same as "
                "hollow, and not necessarily wrong",
    "unevidenced": "no check on this step is known to be able to fail",
    "positional": "this target is pinned by POSITION with nothing to witness "
                  "it, so a re-sort or churn binds it to a different element "
                  "with no refusal",
    "submit_unasserted": "the step pressed a submit it asserts nothing about, "
                         "because it let the submit auto-detect",
    "dropped": "the recorder discarded something it could not describe",
    "opaque-input": "a value this step sends cannot be read back",
    "echo": "an assertion repeats what the step itself typed",
    "unscoped": "a check was recorded without the scope it was observed in",
}


def survey(flow, overrides: Optional[dict] = None,
           env: Optional[dict] = None) -> dict:
    """Everything knowable about `flow` from the file plus the environment."""
    env = os.environ if env is None else env
    have = dict(flow.vars or {})
    have.update(overrides or {})

    # MISSING VARIABLES, ATTRIBUTED TO THE STEPS THAT NEED THEM. The runner
    # refuses on these before step 0 (FV11); naming them here is what lets a
    # caller supply them all in one go instead of learning them one failure at
    # a time.
    need: dict = {}
    for n, st in enumerate(flow.steps):
        for obj in (st.input, st.targets, st.expect):
            _, miss = resolve_vars(obj or {}, have)
            for nm in miss:
                need.setdefault(nm, []).append(n)
    for nm in list(need):
        need[nm] = sorted(set(need[nm]))

    # SECRETS ARE NOT VARIABLES and are reported apart from them. A secret is
    # env-backed by construction (`secrets.py`): the file names WHICH one it
    # needs and never what it is, so "unset" here is a fact about this machine
    # rather than about the recording, and the fix is an export, not a
    # re-record. Conflating the two would send the reader to the wrong place.
    want_secrets: dict = {}
    for n, st in enumerate(flow.steps):
        for blob in (st.input, st.expect, st.targets):
            for nm in _secret_names(blob):
                want_secrets.setdefault(nm, []).append(n)
    secrets = {nm: {"steps": sorted(set(ns)), "set": bool(env.get(nm))}
               for nm, ns in want_secrets.items()}

    # A STEP THAT NAMES A TARGET WITH NO DESCRIPTOR is a recording of nothing,
    # and it LOADS FINE -- the shape a compile bug leaves behind.
    holes = [i for i, st in enumerate(flow.steps)
             if st.targets and any(not (t or {}).get("desc")
                                   for t in st.targets.values())]

    review: list = []
    for i, st in enumerate(flow.steps):
        for line in (st.review or []):
            review.append({"step": i, "kind": line.split(":")[0].strip(),
                           "line": line})

    return {
        "flow": flow.name,
        "origin": flow.origin or "",
        "steps": len(flow.steps),
        "asserted": sum(1 for s in flow.steps if s.expect),
        # THE NAVIGATIONAL PREFIX IS EXCLUDED, and not as a convenience.
        # #79 MOVED a landing navigation's own checks into `require`, so a
        # `navigate` or `tabs_create_mcp` at the front of a flow carrying no
        # `expect` is the recorder working, not a gap. Counting them made this
        # line fire on every flow in the corpus, which is the always-on
        # warning #15 priced -- it would train the reader past the real ones.
        # A navigation LATER in the flow is a different matter and is kept.
        "unasserted": [i for i, st in enumerate(flow.steps)
                       if not st.expect
                       and not (st.name in NAVIGATIONAL and i < _prefix(flow))],
        "missing_vars": need,
        "secrets": secrets,
        "holes": holes,
        "review": review,
        "viewport": flow.viewport,
        "has_require": bool(flow.require),
    }


def _prefix(flow) -> int:
    """How many leading steps are the flow getting itself to the app.

    The runner derives the same boundary for its precondition rather than
    storing it, and this reads it the same way (rule 17): the first step that
    is not NAVIGATIONAL ends the prefix.
    """
    for n, st in enumerate(flow.steps):
        if st.name not in NAVIGATIONAL:
            return n
    return len(flow.steps)


def _secret_names(obj) -> list:
    """Every CB_SECRET_* this object references, at any depth."""
    out: list = []
    if isinstance(obj, dict):
        for v in obj.values():
            out += _secret_names(v)
    elif isinstance(obj, list):
        for v in obj:
            out += _secret_names(v)
    else:
        nm = FS.named(obj)
        if nm:
            out.append(nm)
    return out


def render(s: dict, indent: str = "  ", with_limit: bool = True) -> list:
    """`survey()` as lines. BOTH callers render from here (rule 17)."""
    L: list = []
    a = f'{s["asserted"]} of {s["steps"]} step(s) asserted'
    L.append(f'{indent}{s["flow"]}: {a}'
             + (f'  ({s["origin"]})' if s["origin"] else ""))

    if s["holes"]:
        L.append(f'{indent}BROKEN: step(s) {s["holes"]} name a target with no '
                 f'descriptor — this file is a recording of nothing there, and '
                 f'it loads fine. Re-record.')

    if s["missing_vars"]:
        where = "; ".join(f"{nm} (step{'s' if len(ns) > 1 else ''} "
                          f"{', '.join(str(x) for x in ns)})"
                          for nm, ns in sorted(s["missing_vars"].items()))
        L.append(f'{indent}WILL NOT RUN: no value for {where}. '
                 f'Pass them to run_flow(vars=...), or re-record.')

    unset = sorted(n for n, v in s["secrets"].items() if not v["set"])
    if unset:
        L.append(f'{indent}WILL NOT RUN: these secrets are unset on this '
                 f'machine: {", ".join(unset)}. They are environment-backed on '
                 f'purpose — the file names which secret it needs and never '
                 f'holds one — so the fix is to set them (a line in .env beside '
                 f'BRIDGE_TOKEN is read), not to re-record.')

    if s["unasserted"]:
        L.append(f'{indent}{len(s["unasserted"])} step(s) assert NOTHING: '
                 f'{s["unasserted"]}. Those steps can do nothing and the replay '
                 f'still passes.')

    by_kind: dict = {}
    for r in s["review"]:
        by_kind.setdefault(r["kind"], []).append(r["step"])
    for kind in sorted(by_kind):
        steps = sorted(set(by_kind[kind]))
        why = KIND_MEANING.get(kind, "(the recorder's own note)")
        L.append(f'{indent}{kind} on step(s) {steps} — {why}.')

    if not s["has_require"]:
        L.append(f'{indent}No precondition recorded, so nothing checks the app '
                 f'is in the state this flow starts from before it acts.')

    if with_limit:
        L.append(indent + LIMIT)
    return L


# THE LIMIT, SAID ONCE PER ANSWER rather than inferred from silence. A reader
# who takes a clean survey for "this flow will replay" has been misled by us,
# and that is the one outcome a survey must not produce. Printed per flow when
# one flow was asked about, and once at the end of a whole-corpus listing --
# repeating it 33 times is how a true sentence becomes scenery.
LIMIT = ("NOT CHECKED: whether each step's target still resolves. That needs "
         "the page the step before it leaves you on, so it costs a replay — "
         "a survey says only what is knowable without one.")
