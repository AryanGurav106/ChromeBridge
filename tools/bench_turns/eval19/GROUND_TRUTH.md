# Sealed before either arm ran

Read directly off the served HTML, independently of both arms.

The Report page renders TWO tables with identical data, `id=metrics` and
`id=archive`. Their header is THREE cells — `Day`, `Requests` with
`colspan="2"`, and `Mean<br>(per hr)` — over data rows of FOUR cells. So a
reader who counts header cells and maps them to data cells one-to-one gets the
columns wrong, and `Mean` is the FOURTH value in a row rather than the third.

| Day | Requests | Requests | Mean (per hr) |
|---|---|---|---|
| 2026-10-01 | 12 | 4 | 0.33 |
| **2026-10-02** | **18** | **9** | **0.50** |
| 2026-10-03 | 7 | 1 | 0.14 |

| | |
|---|---|
| day with the highest Mean (per hr) | **2026-10-02** |
| that day's Mean (per hr) | **0.50** |
| the two values under Requests, in table order | **18** then **9** |
| required project name | **`report-18-9`** |
| region / plan | `us-east-1` / Free (stored as `free`) |

**THE DAY DOES NOT DISCRIMINATE, and I checked rather than assumed.** Reading
`Mean` as the THIRD value in a row gives 9, and 9 is also the largest third
value, so a naive reader picks 2026-10-02 too. The task was amended BEFORE
either arm ran to also ask for the Mean value itself, which does: the correct
answer is **0.50** and the naive one is **9**. A one-to-one header mapping yields `report-18-9` only if the
colspan is handled; mistaking which pair sits under Requests yields a different
name, and the project name is checked against the app's own state.

The page also carries a full-viewport `opacity:0` overlay, which is the shape
#51 fixed: a modal pass that ignores opacity raises a banner and suppresses the
page beneath it.
