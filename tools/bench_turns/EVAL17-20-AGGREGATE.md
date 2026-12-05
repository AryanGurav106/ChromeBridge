# evals 17–20 aggregated — what four single-task evals are actually worth

Each of those four closeouts ends with some form of *"n = 1; single-task evals
are not a series."* That is a disclaimer, and a disclaimer is weaker than a
number. This is the number.

**No new data.** Every figure is lifted from the four closeouts, which took
them from the arms' own counts and checked correctness against the app's state.

## The four

| eval | shape | total calls | net of the login |
|---|---|---|---|
| 17 | multi-page navigation | 7 v 21 | ~6 v 8 |
| 18 | repeated form creation | 12 v 16 | **10 v 10** |
| 19 | table structure | 9 v 19 | 7 v 10 |
| 20 | non-Latin interface | 8 v 19 | 6 v 10 |
| | **totals** | **36 v 75** | **29 v 38** |

eval17's net is marked `~` because its CB login cost was estimated rather than
reported; the other three are the arms' own split. **That makes eval17 the
weakest row in the net column, and it is one of the three decided pairs.**

## What a sign test can say about this, and what it cannot

The bar every eval in this repo uses is a two-tailed sign test at p < 0.05, on
paired tasks, fixed before data exists.

**On total calls: 4 of 4 to ChromeBridge, p = 0.125.** The best p reachable at
n = 4 is **0.125**, so a perfect sweep could not have cleared. This column is
also the one most contaminated: the login obstacle accounts for 7 calls against
37 across the four, and it is one Chrome rule on one browser profile met four
times, not four independent findings.

**On net calls: 3 decided pairs, 3 to ChromeBridge, p = 0.25.** eval18 is a
tie and drops out. The best p reachable at n = 3 is **0.25**.

So **neither column clears, and neither could have.** That is not a weak result
being dressed up — it is the arithmetic, and it was knowable before any of the
four ran.

## What it would take

Two-tailed sign test, all decided pairs one way:

| decided pairs | p |
|---|---|
| 3 (what we have) | 0.250 |
| 4 | 0.125 |
| 5 | 0.0625 |
| **6** | **0.031** |

**Six decided pairs, all one way, is the minimum that can clear.** We have
three. Two more shapes with a decided outcome would reach five and still fail;
three more would reach six and clear only on a perfect sweep.

And the earlier evals in this repo are the precedent for what that costs:
eval3 ran **19 tasks** and cleared at p = 0.0023; eval9 ran **9** and failed at
p = 1.0. A four-shape probe is a different instrument from a nineteen-task
benchmark, and should not be read as a small one.

## What these four ARE good for, which is not the p-value

Every one of them found something a turn count cannot show, and in three cases
the finding was ours:

- **eval17** — most of a 7-vs-21 gap was one Chrome obstacle, said in the
  first paragraph rather than buried.
- **eval18** — net of that obstacle the arms are **exactly level**, which is
  the cleanest refutation available of reading eval17's totals as a
  representation win.
- **eval19** — two flaws in my own fixture made the task easier, so its
  7-vs-10 is a lower bound and the eval did not measure what it was built to.
- **eval20** — a prediction I voided mid-run got measured anyway, and the
  resulting contrast (row association from tree nesting and `near=`, against
  document order and an agent saying it could not have known) is the only live
  observation of `DISCRIMINATION-2026-11.md`'s central claim.

Plus four product defects of ours, each fixed with an ablated check: a flow
asserting nothing about the control it pressed, a harness replaying at the
wrong width, a record notion spelled two ways, and a message naming a modal
that was not there.

**The honest summary: as a significance test these four are underpowered by
construction. As a defect-finding instrument they have been the most productive
thing in the session.** Those are different claims and the first should not be
made at all.
