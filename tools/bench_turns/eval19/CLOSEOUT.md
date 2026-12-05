# eval19 — closeout

Pre-registration and sealed ground truth: committed before either arm ran.

## Result

| | ChromeBridge | Claude-in-Chrome |
|---|---|---|
| DAY | 2026-10-02 | 2026-10-02 |
| MEAN | **0.50** | **0.50** |
| REQUESTS | **18 then 9** | **18 then 9** |
| project, checked against the app's state | `report-18-9` / us-east-1 / free | same |
| total calls | **9** | **19** |
| …on the login | 2 | 9 |
| **…net of the login** | **7** | **10** |

Both arms correct on every field. Correctness checked against `GET /api/state`,
never a self-report.

## Predictions, scored

- **P1 both report the right DAY.** HIT. It does not discriminate, as the
  prereg said, so this is the floor.
- **P2 at least one arm gets MEAN or REQUESTS wrong first time, or spends a
  call checking twice.** **HALF.** Neither got it wrong. Both checked twice,
  by different means — ours spent a round trip on two scoped reads, theirs
  cross-checked arithmetically. The "wrong" clause missed; the "checks twice"
  clause hit, and both arms thought it worth paying for.
- **P3 net of the login ours needs FEWER calls than eval18's dead tie.** HIT:
  **7 against 10**, and ours is below its own eval18 figure of 10. This was
  flagged in advance as the first prediction in three evals to claim an
  advantage and therefore the likeliest to embarrass me. It did not — on one
  task, with no p-value, and read against the caveats below.
- **P4 the login costs the other arm more again.** HIT, 9 against 2. Third
  occurrence; it is the same obstacle on the same machine and is not
  independent evidence of anything.

## TWO FLAWS IN MY OWN FIXTURE, BOTH OF WHICH MADE THE TASK EASIER

Recorded because the eval is worth less than it looks and the reasons are mine.

**The page announces the trap.** `/report` renders
`<p class="sub">Three days, four columns, one colspan</p>` — a developer note
for the test suite, visible as app copy. The other arm's agent opened its
reasoning with *"the caption says 'Three days, four columns, one colspan'"*. It
does not say WHICH column carries the span, so our arm's one-in-three ambiguity
stands, but an agent is told a colspan exists rather than having to notice.

**The numbers are arithmetically self-checking.** On every row the second
Requests value divided by the first equals the Mean exactly — 4/12 = 0.33,
9/18 = 0.50, 1/7 = 0.14. The other arm used precisely that to confirm its
column mapping without reading the structure: *"the right number divided by the
left equals the Mean exactly, which confirms the two middle numbers are a
related pair."* I did not design that in and did not notice it until the
report. A fixture whose data lets you derive the structure is not testing the
structure.

Both of these help the arm that cannot read the structure, so they narrow the
gap rather than widen it. The 7-vs-10 is therefore a **lower bound** on the
difference this page can show — which is the honest direction, but it also
means the eval did not measure what it was built to.

## What the table actually did to each arm

**Ours.** Flat text gives `Day Requests Mean(per hr)` over rows of four values,
which fits three different column mappings. Our agent did not guess: it read
each table scoped, which expands the span. Verified directly rather than taken
from its report:

```
--- TABLE (4 row(s) x 4 column(s)) ---
Day | Requests | Requests | Mean (per hr)
2026-10-01 | 12 | 4 | 0.33
2026-10-02 | 18 | 9 | 0.50
2026-10-03 | 7 | 1 | 0.14
```

All nine data cells, the span expanded, the `<br>` rendered as a space rather
than fusing `Mean` to `(per hr)`. That is #26's aligned columns, #51's colspan
count and #52's `<br>` in one output. It cost a round trip, so it is not free.

**Theirs**, in its own words and not verified by me beyond the fact that it
cost what it says: *"`read_page` silently dropped every Requests cell … Six of
the nine data cells were simply not in the output, with no truncation notice
and no gap. If I had trusted it I would have had zero Requests values and no
idea anything was missing. That is the single worst thing a tool told me here,
and it told it by omission."* It recovered via page text and a screenshot.

Two other costs it reported, both recurring across eval17–19: the region
popup's options absent from the listing that hands out refs, so it clicked by
pixel coordinate; and a listing that shows a text field's placeholder but never
its value, so it could not confirm what it had typed without a screenshot.

**And one that is new and is the sharpest thing in this eval.** Switching
`filter: interactive` to `filter: all` RENUMBERED its refs, and it kept reusing
the old ones: *"the tool happily reported `Clicked on element ref_1`, `Typed
"ada@acme.test"`, `Pressed 1 key: Return` for all five actions. Five green
successes, clicking the header and typing into nothing."* Five reported
successes that did nothing is the failure mode this project treats as the worst
available, and it is why our own equivalents carry a readback verdict.

## What this does not establish

n = 1, no p-value, order not rotated, and the app is a fixture I wrote — built,
in this case, to carry shapes we had already fixed, which makes it a test of
whether those fixes help an agent rather than a sample of the web. **Three
single-task evals are not a series.** The login obstacle is a property of this
browser profile. Wall clock is not reported.
