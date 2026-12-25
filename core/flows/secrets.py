"""A recorded flow must never carry a password.

`record_flow` stores the values a step typed, and flow files are tests, so they
live in git. Recording a login therefore wrote the user's password in plaintext
into a file whose entire purpose is to be committed and shared — and #31
removed exactly this leak from the other end, where `read_page` printed
`type=password` values into the listing and every tool downstream assumed a
listing was safe to carry. The recorder undid that. This closes it.

WHAT IS SECRET IS DECLARED, NOT GUESSED. `<input type="password">` is HTML's
own enum, the same declaration #31 reads and the same kind #24's submit picker
answers from. No entropy heuristic, no name wordlist ("pass", "pwd", "secret"),
because a wordlist here fails in both directions at once: it would miss a field
called `kennwort` and redact one called `password_hint`.

TWO PATHS CARRY A TYPED VALUE, and both are covered by declarations:

  form_input / fill_form   the step NAMES the field, so its recorded descriptor
                           carries the type. Exact.
  computer(action="type")  names nothing — it goes to whatever has FOCUS. The
                           answer is in the recording itself: focus was
                           established by the last step that named a ref, which
                           is #43's rule for the batch guard, reused rather than
                           re-derived. A `type` following a click on a password
                           field is redacted; following a click on a text field
                           it is not (FS5/FS5b).

WHAT IS STORED INSTEAD is a placeholder naming an environment variable, so the
flow file says WHICH secret it needs without containing it. Replay reads the
variable and REFUSES, naming it, when it is unset — it never substitutes an
empty string, because a login that silently submits a blank password is a
failure that looks like a bad credential rather than a missing one.
"""
from __future__ import annotations

import os
from typing import Optional

from .model import slug

# Explicit and greppable. A plain string rather than a dict so the flow file's
# value slot keeps one type, and a prefix no page value realistically collides
# with — and only values the recorder itself wrote are ever read back as one.
PREFIX = "${CHROMEBRIDGE_SECRET:"
SUFFIX = "}"
ENV_PREFIX = "CB_SECRET_"


def is_secret(target: dict) -> bool:
    """Does this step's target declare itself a password field?"""
    t = target or {}
    desc = t.get("full") or t.get("desc") or {}
    return (desc.get("type") or "").strip().lower() == "password"


def env_name(flow_name: str, target: dict, path: str) -> str:
    """CB_SECRET_<FLOW>_<FIELD> — says which secret, never what it is."""
    desc = (target or {}).get("full") or (target or {}).get("desc") or {}
    field = slug(desc.get("name") or "", upper=True)
    if not field:
        # A label in a script with no ASCII at all, or no label. Position is
        # stable within one flow file and is the only thing left that is.
        field = slug(path, upper=True) or "FIELD"
    flow = slug(flow_name, upper=True) or "FLOW"
    return f"{ENV_PREFIX}{flow}_{field}"


def placeholder(name: str) -> str:
    return f"{PREFIX}{name}{SUFFIX}"


def named(value) -> Optional[str]:
    """The env var this value stands for, or None if it is an ordinary value."""
    if isinstance(value, str) and value.startswith(PREFIX) and value.endswith(SUFFIX):
        return value[len(PREFIX):-len(SUFFIX)]
    return None


def resolve(obj):
    """Substitute every placeholder in a step's input. -> (input, missing names).

    Walks the structure rather than knowing where values live, so it covers
    form_input's `value`, fill_form's `fields[].value` and computer's `text`
    without a third list of field locations to keep in sync (#21).
    """
    missing: list = []

    def walk(v):
        if isinstance(v, str):
            name = named(v)
            if name is None:
                return v
            got = os.environ.get(name)
            if got is None or got == "":
                missing.append(name)
                return v
            return got
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    return walk(obj), missing


def missing_message(names: list, subject: str = "this step") -> str:
    """`subject` is who needs them: a step, or the whole flow at pre-flight.

    It used to be the literal "this step", which was right while the only
    caller was the per-step check. The runner now asks for every secret BEFORE
    step 0 -- an unset one was otherwise found at ITS step, after a login flow
    had already navigated to the app -- and a flow-level refusal that says
    "this step" names no step and reads as a bug in the message.
    """
    uniq = sorted(set(names))
    plural = "s" if len(uniq) > 1 else ""
    verb = "are" if len(uniq) > 1 else "is"
    return (
        f"{subject} needs {len(uniq)} secret{plural} that {verb} not set: "
        f"{', '.join(uniq)}. "
        f"The flow records WHICH secret a password field needs, never the value. "
        f"Two ways to supply it, and the second is the one that works from "
        f"inside an agent session: export the variable{plural} in the shell that "
        f"started the server, OR add {'lines' if len(uniq) > 1 else 'a line'} "
        f"like `{uniq[0]}=...` to the project's `.env`, beside BRIDGE_TOKEN — "
        f"that file is gitignored and the server already loads it, so the value "
        f"reaches this check without entering the flow file or this transcript. "
        f"`.env` is read when the server STARTS, so reconnect (/mcp) after "
        f"adding it. Refusing rather than typing an empty string, because a "
        f"blank password submits and then looks like a wrong credential instead "
        f"of a missing one."
    )
