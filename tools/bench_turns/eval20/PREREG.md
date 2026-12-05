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
