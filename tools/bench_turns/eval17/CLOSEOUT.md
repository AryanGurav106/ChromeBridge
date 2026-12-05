# eval17 — closeout

Pre-registration: `PREREG.md`. Sealed ground truth: `GROUND_TRUTH.md`. Task,
read by both arms from the same file: `TASK.md`.

## The arms

Both arms were given the same `TASK.md` path. Their wrapper prompts differ only
in the tool namespace and the example `ToolSearch` line; both were told to open
a fresh tab, not to read the app's source, not to use curl, and not to script
their way to the answer with `javascript_tool`. Neither was told the other
existed or that anything was being compared.

The fixture was reset between arms (`POST /api/reset`), which since #101 also
clears sessions — so each arm faced the login. Without that, arm B inherits arm
A's cookie, which eval16 recorded happening.

## Result

| | ChromeBridge | Claude-in-Chrome |
|---|---|---|
| Reference reported | **REF-3381** | **REF-3381** |
| Invoice | INV-1008, 31,990 | INV-1008, 31,990 |
| project really created | **yes** | **yes** |
| **browser tool calls** | **7** | **21** |
| …of which on the sign-in | ~1 | **13** |
| …net of the sign-in | ~6 | 8 |

"Really created" is checked against the app's own `GET /api/state`, never
against the arm's self-report. Both arms are **correct**, which P1 predicted and
which every earlier eval here has also found — same model on both sides, so
correctness saturates and cannot discriminate.

**Counting is on one basis for both**: top-level browser tool calls, so a
`browser_batch` counts as one however many actions it wrapped. Both figures are
the arms' own counts of that quantity, asked for in the same words.

## The gap is one thing, and it is not what was predicted

**13 of arm B's 21 calls were the sign-in, and 12 of those 13 were failed or
diagnostic attempts at the same obstacle arm A met and paid about one call
for.** The obstacle is limitation #12: a password manager injects a
`chrome-extension://` iframe into the sign-in page's frame tree, and Chrome then
refuses `chrome.debugger.attach` for the whole tab. It is Chrome policy, it is
not either product's bug, and **both arms hit it on the same page in the same
session**.

What differs is what each did about it.

> **ChromeBridge, arm A:** *"`fill_form` on the sign-in form reported 'trusted
> input is blocked on this tab by another extension's injected iframe; used the
> untrusted pointer-event path instead'. It named the limitation, named the
> fallback it used, and the submit worked. That is the correct way to degrade —
> it did not claim a trusted click it had not made."*

> **Claude-in-Chrome, arm B:** *"Every CDP-backed action was refused with `Error
> clicking: Cannot access a chrome-extension:// URL of different extension`. The
> message is actively misleading: the tab's own URL is plainly
> `http://127.0.0.1:8787/`, and the error names neither the tab, the offending
> extension, nor the cause, nor what still works. I burned four attempts
> learning by experiment that … The toolset has no untrusted/scripted click to
> fall back on, so the entire sign-in hinges on winning that race."*

That is exactly the pair of behaviours #12 was written to produce on our side —
name the extension, explain the frame-tree rule, list what still works, and keep
an untrusted path — and it is the second time it has been observed: eval16
recorded the same limitation hitting both arms on the same form, ours naming the
cause and falling back in one call, theirs losing two batches to a raw Chrome
error. **So it replicates rather than being a one-off.**

Net of the sign-in entirely the arms are 6 against 8, which is close, and that
is the honest second line of this result.

## Predictions, scored

- **P1 — both correct.** HIT.
- **P2 — the gap would be on the "largest across all invoices" step.** **MISS,
  and completely.** Neither arm struggled there. Arm A read the whole link set
  once with `query_elements`, which exposed the `?sort=amount&dir=desc` URL
  scheme, and then navigated straight to the answer; it also cross-checked by
  reading the ascending last page. Arm B guessed `?page=N`, read all three
  pages, and cross-checked by sorting. Both got it in a couple of calls. The
  question I built the task around was not the discriminating one.
- **P3 — the modal's region control costs the other arm at least one call.**
  HIT, and worse than predicted. Arm B: *"`read_page filter="interactive"` was
  flatly wrong about the Region dropdown … the listing afterwards showed
  `button "Region"` with no expanded state and listed NO options — identical to
  the output before the click, so it read as 'the click did nothing'. A
  screenshot showed the dropdown was wide open with four options."* It then had
  to click by pixel coordinate because no ref for the option ever existed.
- **P4 — neither arm exceeds 15 calls; over 20 voids the run.** **FIRED, and
  its stated inference is wrong.** Arm B reached 21. P4 said that would mean
  "something is wrong with the task or the fixture rather than the arm". It was
  neither: it was the user's browser profile, a third possibility I did not
  anticipate when writing the rule. **The run is not voided**, and this
  paragraph exists so that decision is visible rather than quiet — a
  pre-registered rule that fires and is then set aside has to say so and say
  why.

## What arm B reported about its own tooling

Recorded because it is the qualitative half a turn count hides. Each is its
own words; none has been verified by me beyond the fact that it cost the calls
it says it cost.

- A multi-key `computer key` sequence **typed into the wrong field and reported
  success**: *"The tool reported `Pressed 16 keys` — a clean success — and the
  page did not move … 'Pressed 16 keys' is a report about dispatch, not about
  where anything landed."* That is the class #56 closed on our side by arming a
  counter in the page and reading it back.
- `read_page` prints a text input's **placeholder and not its value**: *"the row
  read `textbox "my-service"`, which is the placeholder … the same ambiguity
  exists on the login form."* That is fix #6, the oldest entry in our log, and
  rather than assert it I drove our collector over the same two shapes:

  ```
  ref_4 | input name="Project name" value="REF-3381" placeholder="my-service"
  ref_6 | input[email] name="Email" value="ada@acme.test" placeholder="you@company.com"
  ref_8 | input name="Notes" placeholder="optional"
  ```

  Three separate slots — identity, current contents, format hint — and an empty
  field carries no `value=` at all, so empty and filled are distinguishable.
- The open custom dropdown invisible to the listing (P3 above).

## What arm A reported about ours

Also its own words, and the first is the useful one.

- *"Readiness banners fired on essentially every read … None of them was wrong —
  the ages were small and real — but after five identical-looking banners I was
  skimming past them."* **Eighth independent sighting**, and it now has a
  number: `docs/research/READINESS-FIRING-RATE-2026-12.md` measures the STRONG
  tier at **100% of 29 sites at the moment a batched read reads**, holding at a
  250ms lookback — so the firing is correct, every page really is mutating
  there, and agents simply read at the one moment it always fires.
- The aria-hidden notice is *"roughly 1,100 characters of prose on a dialog
  whose entire payload is 6 rows"*, where the modal banner directly above it had
  already given the answer. **Partly checked and the figure does not hold as
  stated**: the aria-hidden legend line measures ~370 rendered characters, so
  the 1,100 bundles the modal banner and the adjacent legend lines the same read
  carried. The complaint — that the explanation outweighed the payload on a
  six-row dialog — is still fair; the attribution to one notice is not, and
  shipping a compression against the wrong 1,100 would have been optimising a
  number nobody measured.
- `fill_form` on the custom Region combobox *"declined to enumerate the options
  list, but the pick still landed via harvest-clickable"* — which is #98's
  clause 3 behaving as designed. It had to guess the region value, and said so:
  *"opening the dropdown first to read it would also have cost one, so it was a
  coin flip I happened to win."* **Investigated and not changed**: the row
  already prints `(opens menu/popup) (collapsed)`, so the page's own declaration
  that the options are not shown yet was present, and the agent made a
  cost-benefit call rather than being misled.

## What this does not establish

Everything `PREREG.md` said in advance, unchanged: **n = 1**, no p-value, order
not rotated, and the app is a fixture I wrote rather than a third party. Wall
clock is not reported, because #35 and #41 both measured a ~47s/task drift floor
that swallows it. The single largest component of the gap is an environment
condition — a password manager in the user's profile — that both arms met and
that a different profile would not have.

---

## Phase 3 — the same workflow, recorded and replayed

Not a comparison: the other arm has no such feature. It is a number.

`flows/acme-month-end.flow.json` — **10 steps, 8 carrying assertions**, 4
variables, the password redacted to an environment variable (`grep` for the
literal returns 0). Verified by reading the file, not from the report.

| | |
|---|---|
| the agent doing it live (arm A) | **7 browser calls** |
| the recorded flow replaying it | **10/10 steps, 5.1s, zero model calls** |

Reproduced three times. I ran the replay myself rather than taking it from the
report: `PASS acme-month-end 10/10 step(s) in 5.11s`, whole local suite 15/15.

**It fails when it should.** Three chaos arms, each breaking a different thing:

| flag | result | what it said |
|---|---|---|
| `remove` | FAIL 8/10 | `no element on the page matches this step's target: tag='button' name='New project'` |
| `insert` | FAIL 7/10 | `query_elements('table tbody tr') counted 5, recorded exactly 4` + the three causes |
| `reorder` | FAIL 7/10 | `query_elements('table tbody tr:last-child a') reads 'atlas-api', recorded 'delta-cache'` |

I verified `reorder` myself. It is the one that justifies the extra assertion:
a re-sort leaves the row COUNT unchanged, so only the last-row identity catches
it.

**`rename` did NOT break it, and that is a finding rather than a gap.** It
relabels the login button, and this flow records no descriptor for that button
at all because it passed `submit: true` and let the submit auto-detect. The
behaviour is correct — #24's picker answers from `type="submit"`, and a
relabelled button is still the declared submit — but it means **a flow recorded
with bare `submit: true` asserts nothing about the control it pressed, and the
stop report does not say so.** The contrast is in the repo: `acme-create-project`
passes `submit_ref` explicitly and `--chaos rename` fails it at step 1.

### A silent wrong assertion, found by recording this and now fixed

The flow's first recording turned the invoice's **Reference** — app data it had
READ — into `text: "{{project_name}}"`, because a later step happened to TYPE
the same characters and `_paramize` matched on bare string equality. A default
replay passes, which is what makes it dangerous: `run_flow(vars={"project_name":
"x"})` then asserts that the INVOICE's reference is "x", a claim about the app's
own data that the caller never made.

The restriction already existed one step lower, written out in full, for
TARGETS — and this half had drifted from it (#21). The cut is the recording's
own order: an assertion may name only a variable introduced **at or before** the
step it is attached to. `<=` and not `<`, because a target exists BEFORE its
step runs while an expectation is observed AFTER, so a value typed by that step
legitimately belongs in it — which is #54's whole point and is the control.

**FV10 fails against the pre-fix recorder with the live symptom verbatim**
(`step 0 asserts '{{project_name}}'`), **FV10b passes in both arms**, and #54's
own FV6/FV6c pass in both arms, so the boundary preserves them.

### What the recording agent said is brittle, in its own words

Kept because a showcase that only reports its wins is worth less than one that
does not.

- *"Step 5's target is the bare digit `3`"* — the pager link, no href alternate,
  and it carries a hand-written `note` saying so. Change the page size and that
  link does not exist.
- *"Four assertions encode fixture data … On a real app with moving data these
  are the lines that would fail weekly for reasons that are not regressions."*
- *"A real app rarely has 12 rows and 3 pages. The whole 'sort then jump to the
  last page' shape depends on the dataset being small and fixed."*
- **Every prior you establish costs a review line**, so a properly witnessed
  step leaves `dropped:` notes on the step before it, and nothing in the report
  connects the two.
- **No pager or column-header link got an href alternate**, because at `brief`
  detail the collector truncates long query strings to `?…` — so all four sort
  headers and all three pager links report the same href and none is unique at
  record time. That is the disambiguation rung that exists exactly for "the name
  moved", unavailable on precisely the links whose name carries sort state
  (`Amount` → `Amount ↑`). Unpriced; recorded here rather than fixed.
- A standing false lead in the harness: the recording runs in the user's real
  Chrome at 1512px and `run_flows` replays headless at 1280px, so **every**
  resolution failure carries the viewport-width clause #57 added. It is offered
  as a cause and not asserted, which is correct, but in this harness it is
  always present and will be wrong far more often than right.
