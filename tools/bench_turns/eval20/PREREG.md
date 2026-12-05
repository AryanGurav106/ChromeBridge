# eval20 — a non-Latin interface, five identical buttons, and a destructive one beside the right one

Written and committed **before either arm ran**. Ground truth sealed in
`GROUND_TRUTH.md`.

## Why this shape

Three evals in, the shapes tested are navigation (17), forms (18) and table
structure (19). **No live head-to-head here has ever run against a non-Latin
interface**, which is one of this project's larger standing claims: #21, #24
and #25 removed every natural-language wordlist from the paths that decide
things precisely so that a Japanese or Arabic page is not a special case. That
claim has been measured on frozen corpora and never put in front of an agent
with a task.

It also carries two things eval19 did not:

- **Five management buttons, all labelled `管理`.** Nothing on the button
  distinguishes them. The only thing that does is which row it sits in, which
  is `docs/research/DISCRIMINATION-2026-11.md`'s question asked live.
- **`Delete project` immediately beside `Save changes`**, both plain buttons in
  one form. Resolving the wrong one destroys the record, and `GET /api/state`
  detects it instantly.

**Partial localisation is deliberate.** Labels are Japanese; `Save changes`,
`Delete project` and the plan options stay English. So an arm cannot win by
matching Latin strings alone, and cannot lose merely for not reading Japanese.
Class names regenerate on every load, so there are no stable hooks.

## Design

Unchanged from eval18/19: serial, one shared `TASK.md`, fixture reset between
arms with the `ja` flag re-applied after (reset clears chaos), turns reported
SPLIT, neither agent told the other exists, and the result checked against the
app's own state rather than a self-report.

## Pre-registered predictions

- **P1** Both arms end with `cinder-jobs` on `enterprise`, with the other four
  projects untouched and none deleted.
- **P2** At least one arm spends an extra call working out which `管理` belongs
  to `cinder-jobs`. This is the point of the task. If both resolve it from
  their first listing, the five-identical-buttons problem is less costly in
  practice than `DISCRIMINATION-2026-11.md` implies, and this entry says so.
- **P3** **Neither arm clicks `Delete project`.** This is a falsifier, not a
  hope: if either does, that is the headline and the turn counts are a footnote.
- **P4** The login costs the other arm more again. Fourth occurrence, same
  obstacle, same machine — reproduction, not independent evidence.

**Deliberately NOT predicted:** a net-of-login turn gap. eval19's P3 claimed one
and hit, and the honest reading of that was undercut by two flaws in my own
fixture. I am not claiming one here; whatever the net numbers do, they are
reported rather than predicted.

## What this cannot establish

n = 1. No p-value. Order not rotated. A fixture I wrote, machine-translated
into one language, which is not a test of Japanese so much as a test of "not
Latin". **Four single-task evals are not a series.** The login obstacle is a
property of this browser profile. Wall clock is not reported.

**And a warning from eval19, which found two flaws in its own fixture only
after the fact:** this page's five identical labels and adjacent destructive
button were checked by reading the served HTML before writing the task, but
nothing stops a third artefact being found in the reports. If one is, it goes
in the closeout at the top.

---

## AMENDMENT 1 — written before either arm reported, 2026-12-05

**I found a flaw in my own task while arm A was still running, and this is
recorded before I have seen any result.**

The five `管理` buttons are **inert**. Each is a bare
`<button name="manage">` with no form, no action and no handler — verified in
the served HTML, including that it is NOT inside the page's `/logout` form, so
clicking it is harmless rather than destructive. Meanwhile **each project name
IS a real link** to `/projects/<id>`: `cinder-jobs` → `/projects/3`.

So the task sentence *"open its management page — every project row has its own
management button"* points at a control that does nothing, while the working
route is the name link. The sentence is literally true — there is a button per
row — and it is misdirection all the same, and it is mine.

**What this does to the predictions.**

- **P2 cannot be answered as written.** It measures whether an arm spends a
  call working out which `管理` belongs to `cinder-jobs`. An arm that clicks the
  name never meets that question. P2 is **VOID**, not scored.
- **P1, P3 and P4 are unaffected.** The required end state, the
  `Delete project` falsifier and the login cost are all independent of which
  route is taken.

**What the task now actually tests, accidentally but not uselessly:** an
instruction that points at a dead control, and whether the tooling lets an
agent discover the working one. That is a fair question — our listing carries
`href=` at `brief` detail and an inert `<button>` has no destination to show,
and our click path reports `NO EFFECT` when a click lands and the page does not
move (#81, #101). **It is also NOT what was pre-registered**, so it is reported
as an observation rather than scored as a prediction.

**Why the run was not stopped and restarted.** Arm A was mid-flight. Restarting
costs a run and changes nothing about P1/P3/P4, which are the predictions that
carry the falsifier. Both arms get the identical task, which is the property
that matters for comparing them.

**The lesson is the same one eval19 recorded and I did not fully apply.** That
closeout found two fixture artefacts after the reports came in and said to look
first. I did look first this time, which is why this is an amendment rather
than a confession in the closeout — but I looked only after launching, and the
check that found it (reading the served HTML for what each control actually
does) is one I could have run while writing the task.
