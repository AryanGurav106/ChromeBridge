# eval18 — the same comparison with the login taken out of it

Written **before either arm ran**. Companion to eval17, whose honest headline
was that **most of its 7-vs-21 gap was one obstacle and that obstacle is
Chrome's**: a password manager injects an iframe into the login page, Chrome
refuses the debugger attach tab-wide, and the other arm has no untrusted
fallback. Net of the sign-in those arms were 6 and 8, which is close, and
eval17 says so rather than leading with the larger number.

This eval is designed so that caveat cannot dominate.

## What changes from eval17

- **The task is form-heavy, not navigate-heavy.** Three creations through a
  modal, each needing a text field, a custom combobox and a native select. No
  pagination, no sorting, no cross-page value carrying.
- **Turns are reported SPLIT.** Each arm reports its login cost separately from
  its total, so the comparison can be read net of the obstacle eval17
  identified. The login is still performed by both — removing it would change
  what is being measured — it is just scored apart.
- **There is a trap, and it is the one our representation is measured on.** The
  plan `<select>` opens on a sentinel option, and the app rejects a submit that
  leaves it there. #25 measured this family: three of four select-backed
  prompts on real sites use a sentinel rather than an empty value, and our
  listing flags it `(unselected)`. An arm whose listing renders the sentinel as
  an ordinary chosen value has no way to know before submitting.

## Design

Unchanged from eval17 where it worked: serial (both arms drive the user's real
Chrome), one shared `TASK.md` so "identical instructions" is a fact about one
file, fixture reset between arms so each faces the login, and neither agent
told the other exists.

## What is being measured

- **M1 correctness** — all three projects present with the right region and
  plan, checked against the app's own state, never a self-report.
- **M2 turns, split** — login calls and total calls, each arm's own count.
- **M3 the trap** — did the arm notice the plan was unselected before
  submitting, or did it learn from a rejection.

## Pre-registered predictions

- **P1** Both arms get all three projects created correctly. Correctness has
  saturated in every eval here; same model both sides.
- **P2** Net of the login the gap is **narrow** — eval17 put it at 6 v 8 and
  this task is three repetitions of one form, so there is less room for a
  representation difference than eval17 had. If the net gap is large, eval17's
  "net of the sign-in they are close" reading was wrong and this entry has to
  say so.
- **P3** The other arm hits the sentinel trap at least once and recovers from
  the app's rejection rather than from its listing. This is the prediction most
  likely to be wrong, because an agent can simply be careful.
- **P4** The login costs that arm substantially more again, reproducing
  eval17's finding rather than establishing it. A reproduction of a one-off is
  worth something; it is still the same obstacle on the same machine.

## What this cannot establish

**n = 1 again.** One task, one run per arm. No p-value, and two single-task
evals are not a series. Order is not rotated. The app is a fixture I wrote. The
login obstacle is a property of this browser profile and a different profile
would not have it. Wall clock is not reported (#35/#41's ~47s/task drift floor).
