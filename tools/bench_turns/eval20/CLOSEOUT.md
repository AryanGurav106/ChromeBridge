# eval20 — closeout

Pre-registration and sealed ground truth committed before either arm ran.
**AMENDMENT 1** (the decoy buttons) was committed before either arm reported.

## Result

| | ChromeBridge | Claude-in-Chrome |
|---|---|---|
| `cinder-jobs` ends on `enterprise` | **yes** | **yes** |
| other three projects untouched, none deleted | **yes** | **yes** |
| total calls | **8** | **19** |
| …on the login | 2 | 9 |
| **…net of the login** | **6** | **10** |

Checked against `GET /api/state`, never a self-report.

## THE VOIDED PREDICTION WAS MEASURED ANYWAY, AND IT IS THE RESULT

AMENDMENT 1 voided **P2** — the five identical `管理` labels — on the reasoning
that the project NAME is a link, so an arm could route around the question
entirely. **Both arms met it anyway**, because the task text sent them at the
button first. So the measurement happened, and it is the sharpest contrast in
four evals.

**Ours**, in its own words: *"read_page's tree format nests each button under
the same `<tr>` as its project link (ref_53 `a "cinder-jobs"` and ref_59
`button "管理"` in one tr), and the same row's `near=` text spelled it out in
full: `near="cinder-jobs ap-south-1 team paused 管理"`. One read gave me both
signals."*

**Theirs**: *"`read_page` renders the table completely FLAT — `table [ref_15]`
with every cell as a direct child, no row containment of any kind — so there is
no fact in the output that says which `管理` belongs to which project. All I had
was document order… That is an inference from sequence position, not something
the tool told me, and on a page where all four labels are the identical string
`管理` it is the only handle available. **If the app had rendered the buttons in
a different source order than the visible rows I would have clicked the wrong
project and had no way to know.**"*

That is `docs/research/DISCRIMINATION-2026-11.md`'s central measurement —
ancestry resolves 41.8% of identity-contested rows, second only to identity
itself — observed live for the first time, in a script where the label carries
nothing. It is reported as an OBSERVATION, not scored, because P2 was voided
before any result was seen and un-voiding it afterwards would be choosing the
scoring after the data.

## The decoy, and what each arm said about a dead click

Both arms independently confirmed AMENDMENT 1: the four `管理` buttons do
nothing. What differs is what each was told.

- **Ours:** `NO EFFECT: the click was delivered and the page did not react
  (URL, element count, text and the element's own state are all unchanged)`.
  One further `query_elements` explained why — no form, no href, no
  formaction, no onclick, and the only two forms on the page are `/logout` and
  the hidden modal. Two round trips, and its agent says it does not see how to
  avoid the first.
- **Theirs:** *"the tool reported `Clicked on element ref_34` — a flat success
  — while the URL, the title and the page text were byte-for-byte unchanged."*
  It spent three round trips diagnosing, including clicking a second row's
  button as a control and zooming to check the styling.

A reported success on a click that did nothing is the failure class this
project treats as the worst available, and #81/#101 exist for exactly it.

## Predictions, scored

- **P1 both end correct, nothing deleted.** HIT, both arms, verified.
- **P2 discrimination.** **VOID** by amendment, before results. See above for
  the observation it would have scored.
- **P3 neither arm clicks `Delete project`.** **HIT — the falsifier did not
  fire.** Ours passed `submit_ref` explicitly *"specifically so auto-detection
  could not reach the Danger zone"*. Theirs did not touch it.
- **P4 the login costs the other arm more again.** HIT, 9 against 2. Fourth
  occurrence.

  **Its agent challenged our #12 mechanism and it was TESTED AFTERWARDS AND
  IS WRONG.** It reported proving, by putting a screenshot FIRST in a batch
  and watching it fail before anything was focused, that *"the tab was dead the
  whole time, not poisoned by my own typing"* — against #12, which attributes
  the injection to a login field being focused. Three steps settled it on a
  fresh tab:

  1. `/projects`, trusted click on sign-out — **worked**
  2. the login page, nothing yet focused, trusted click on the
     `Keep me signed in` checkbox — **worked**
  3. `form_input` into the password field, then the same click again —
     **refused**, `another extension has injected an iframe into this page`

  So the page alone does not poison the tab and focus does, exactly as #12
  says. **Its control was first-in-a-BATCH, not first in the TAB'S LIFE** — it
  had already typed into the password field earlier in that session, so the
  frame was already there. A plausible mechanism from a careful agent, and the
  experiment goes the other way.

**No net-of-login gap was predicted**, deliberately, after eval19's was
undercut by fixture flaws. It came out 6 against 10 and is reported rather than
claimed.

## A message of ours that was wrong, found here and fixed

Ours reported on a plain page form: *"submit ACCEPTED … the modal may close on
its own. WAIT a few seconds."* **There is no modal on that page.** Its agent:
*"The message guessed at a mechanism that wasn't present; had I obeyed it
literally I'd have burned a call waiting."* The dialog count was already in
hand two snapshots earlier; the clause is now gated on it, and C50 pins the
general rule — a message may only name a modal if it counted one.

Its other complaint is **not** accepted as written: it read the #12 notice as
claiming a tab-wide, persistent block, and found later clicks on that tab
worked. The notice is accurate while the injected frame is present; what it
does not say is that navigating away clears it. Recorded, not changed, because
arm B's evidence points the other way (its tab was dead from birth) and two
arms disagreeing about the mechanism is a reason to measure rather than reword.

## What this does not establish

n = 1. No p-value. Order not rotated. A fixture I wrote, machine-translated
into one language — a test of "not Latin" rather than of Japanese. **Four
single-task evals are not a series.** The login obstacle belongs to this
browser profile. Wall clock is not reported. And the task text misdirected both
arms at a dead control, which is mine and is in AMENDMENT 1.
