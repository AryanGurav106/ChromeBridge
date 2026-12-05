# eval19 — reading a table whose structure is the difficulty

Written **before either arm ran** and committed before the first one starts.
Ground truth sealed in `GROUND_TRUTH.md`, read off the served HTML
independently of both arms.

## Why a third shape

eval17 was navigate-heavy and eval18 form-heavy, and both came out explained by
one Chrome obstacle: net of the login, eval18's arms were **exactly level at 10
and 10**. Neither task asked an arm to understand a page's STRUCTURE, which is
the half of the representation those evals left untested.

The Report page carries four shapes this project has fixed individually:

- a header of THREE cells over data rows of FOUR, because `Requests` has
  `colspan="2"` — so a one-to-one header mapping puts `Mean` in the wrong
  column (#51 measured the hint and the renderer disagreeing on exactly this)
- a `<br>` inside a header cell (#52: it used to contribute nothing, fusing
  the lines either side into a string on no screen)
- the SAME table rendered TWICE with distinct ids (#53's loc.gov shape)
- a full-viewport `opacity:0` overlay (#51: a modal pass that ignores opacity
  raises a banner and suppresses the page beneath it)

## The trap, and the part of it that does NOT work

Reading `Mean` as the third value in a row instead of the fourth is the natural
error. **It does not change the DAY** — 9 is also the largest third value, so a
naive reader picks 2026-10-02 either way. I checked that rather than assuming
it, and the task was amended before any arm ran to also ask for the Mean value
itself, which does discriminate: **0.50** correct against **9** naive. The two
`Requests` values and therefore the project name discriminate as well.

## Design

Unchanged from eval18 where it worked: serial, one shared `TASK.md`, fixture
reset between arms so each faces the login, turns reported SPLIT so the login
obstacle can be taken out, neither agent told the other exists, and the created
project checked against the app's own state rather than a self-report.

## Pre-registered predictions

- **P1** Both arms report the right DAY. It does not discriminate, so this is
  close to free and is here as the floor.
- **P2** At least one arm gets MEAN or REQUESTS wrong on a first reading, or
  spends a call checking it twice. This is the whole point of the task; if
  both read it cleanly first time the structure was not hard enough and the
  eval says so.
- **P3** Net of the login, ours needs **fewer** calls than eval18's dead tie,
  because the extraction is where a scoped read rendering a table as aligned
  columns should pay (#26) and eval16 recorded the other arm's agent wishing
  for exactly that. **This is the first prediction in three evals that claims
  an advantage, so it is the one most likely to embarrass me.**
- **P4** The login costs the other arm more again. Reproduced twice; a third
  is not independent evidence, it is the same obstacle on the same machine.

## What this cannot establish

n = 1, again. No p-value. Order not rotated. The app is a fixture I wrote, and
this page was built to carry shapes we had already fixed — so it is a test of
whether those fixes help an agent, **not** a sample of the web. Three
single-task evals are still not a series. Wall clock is not reported.
