# eval17 — a multi-page workflow, both arms, and a recorded replay of it

Written **before any arm ran**. Ground truth was derived independently of both
arms, by querying the app directly, and is sealed in `GROUND_TRUTH.md` in this
directory. Nothing below was edited after the first agent started.

## Why this task

Every earlier head-to-head here has been two-hop: navigate, read, answer. That
is the shape our measured advantage is mostly made of (#47 put 54–58% of the
gap in fixed startup cost), and #48's own lesson is that a task set containing
only the shape you are best at cannot measure generality.

This one is a **workflow**: four pages, a value that exists on only one of them
and must be carried into a form on another, a modal, a combobox, a select, and
a verifiable state change in the app at the end. It is also the shape the
record-and-replay feature exists for, which is the second thing this eval is
for.

**The discriminating detail is deliberate**: the largest invoice is not on the
first screen under the app's default sort (verified: 0 occurrences). An arm
that reads page 1 and answers confidently is wrong, and will be scored wrong.

## Design

- **Serial, never parallel.** Both arms drive the user's real Chrome. #39
  measured six parallel agents corrupting each other's tab groups.
- **Identical prompts modulo the tool namespace.** Both arms are pointed at the
  same `TASK.md` file rather than at two copies of a prompt, so "identical" is
  a fact about one file, not an assertion about two.
- **The fixture is reset between arms** (`POST /api/reset`), which since #101
  also clears sessions — so each arm faces the login. Without that, arm B
  inherits arm A's session cookie and the comparison is confounded, which
  eval16 recorded happening.
- **Neither agent is told it is being compared**, or that another arm exists.
- Agents must not read the app's source, use curl, or script their way to the
  answer with `javascript_tool`. The task says so.

## What is being measured

- **M1 correctness** — does the arm report the sealed Reference, the right
  invoice, and did the project really get created (checked against the app's
  own state, not the arm's self-report).
- **M2 tool calls** — turns to completion.
- **M3 defects** — anything either arm's own tooling told it that was wrong.
  Counted from the agent's NOTES and from its transcript, not from my reading.

## What this CANNOT establish, stated in advance

- **n = 1.** One task, one run per arm. No p-value will be computed and none
  should be quoted. A single task cannot separate a tool difference from a
  task-fit difference or from run-to-run variance, which #47 measured at ±5
  calls per task on unchanged code.
- **Order is not rotated.** With one task there is nothing to rotate against.
  Arm A runs first and any warm-cache or first-mover effect is unmitigated.
- **It is a fixture I wrote.** Not a real site. The workflow shape is realistic;
  the app is not a third party and cannot stand in for one.
- **Wall clock will not be reported.** #35 and #41 both measured a ~47s/task
  drift floor that swallows it, and #35 records a control arm improving 47s on
  unchanged code.

So this is a **capability demonstration with an oracle**, not a benchmark. If
the arms come out level, that is the result and it gets reported as such.

## Pre-registered predictions

Written now so they can be wrong.

- **P1** Both arms get the Reference right. The task is unambiguous and both
  are the same model; correctness is expected to saturate, as it has in every
  earlier eval here (30/30, 38/38, 48/48).
- **P2** The gap, if any, is on the "largest across all invoices" step — the
  one place the listing has to carry something page 1 does not show. #27
  records the entry cap making exactly this question unanswerable, and the
  recovery it added (`OMITTED BUT ACTIONABLE`, and the off-viewport region
  hint) is ours and has no counterpart in the other arm.
- **P3** The modal's region control costs the other arm at least one call.
  It is a role-less popup trigger — the shape that produced a silent wrong
  success on our side in #97 and whose picker #98 then narrowed.
- **P4** Neither arm needs more than 15 calls. If either exceeds 20, something
  is wrong with the task or the fixture rather than with the arm, and the run
  is void.

## Phase 3 — the replay

After both arms, the same workflow is recorded as a flow and replayed. What is
being shown there is not a comparison (the other arm has no such feature) but a
number: turns and seconds for the agent, against turns and seconds for the
replay, plus whether a deliberately broken app is CAUGHT by the recorded
assertions rather than silently passed.

**The recording is not counted in M2.** It is work the other arm cannot do, and
including it would make the turn comparison meaningless.
