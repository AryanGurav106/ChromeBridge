# What is left that can act wrongly and report a pass

**Seven modes, six of them new, and the ranking is not the one the open items
imply: the worst remaining silent wrong answer is not in the resolver at all —
it is that a RESUME BINDING is substituted into the step without being checked
against the page, and the patch built from it is then written to the file.**

Read `FLOWS-CONCEPTUAL-BREAKS-2026-11.md` and `FLOWS-FAILURE-SURFACE.md` first.
This extends them; a mode listed there is not repeated unless a measurement
moved it. Everything here is a replay that **acts on something other than what
was recorded and reports a pass** — the only unacceptable outcome. Failures
that fail honestly are out of scope and are named only where a measurement put
them there.

| | |
|---|---|
| probes | 5, each with `--self-test` that PLANTS the defect and shows it reported |
| reproductions | 7 modes, all run, all output pasted below |
| corpus | 24 of 25 flow files; 36 of 37 frozen sites / 3,808 targets; 42 synthetic cells |
| measurement bugs of my own, caught and recorded | **4** |
| suites | `test_flows.py` 311/311, `test_contracts.py` 126/126 — no product code changed |

---

## 0. The headline, and the two corrections that matter most

**THE BRIEF'S PREMISE WAS RIGHT ABOUT THE RESOLVER AND WRONG ABOUT WHERE THE
RANKING LEADS.** The resolver has been measured four times (#49, #72, #83, #99)
and it is in good shape: on the end-to-end sweep below, a descriptor with a
content witness is **0 SILENT in 18 cells** including a churn arm nothing had
run before. What is not measured anywhere is the layer either side of it — the
RESUME path that feeds it, and the stored review lines the runner reads back —
and both of those are where the remaining silent passes are.

**THE FIRST CORRECTION: the hollow-assertion class is EMPTY on the corpus, and
I expected it not to be.** I built `audit_flow_mutation.py` to find steps whose
assertions were already true before them. Across 105 steps in 24 files,
**SILENT = 0 in all four arms**. #57 and #68 did their job. What is there
instead is 39 of 105 steps whose checks the recording never observed
BEFORE the step, so the file cannot say whether they could have failed — which
is #68's `unproven` re-derived from the file by an independent route, and
agreeing with it is the cross-check (principle 8), not the finding.

**THE SECOND CORRECTION: `OPEN.md` item 22 is NOT a break path for record and
replay, and the probe that settles it is 40 lines.** The coordinator asked
whether a `<tr>` losing its printed label breaks a descriptor. It does not:
`descriptor.fields()` reads the STRUCTURED entry, which keeps the name that the
row does not print. Item 22's own text says the collector knows the label; the
consequence for this feature is that the defect stops at the listing. §6 has the
run. What the same probe DID find is adjacent and worse, and it is the one
place item 22 reaches this feature — see M6.

---

## 1. The enumeration, by verdict

Every row was REPRODUCED before it was written down, and the reproduction is a
committed probe rather than a scratch file.

### 1.1 SILENT — acts wrongly, reports a pass

| # | mode | probe |
|---|---|---|
| **M1** | **A resume BINDING is substituted without being checked, and the patch built from it is written to the file.** `run_flow(resume_id=…, bind="ref_N")` is taken as given. A ref that is on no listing, or that names a control the runner did not offer, is used anyway; the step acts on it; the run reports PASSED; and `record_flow(action="patch")` then writes the descriptor of whatever that mmid named. | `audit_flow_trust.py` T1 |
| **M2** | **A COUNT postcondition cannot localise.** The assertion an agent records after a deletion is invariant under WHICH row was deleted, so a wrong bind passes. Known in prose (`OPEN.md` item 2: "a step with no postcondition would have reported PASSED"); measured end to end here, including for steps that DO carry the postcondition. | `audit_flow_locality.py` |
| **M3** | **CHURN — one row in at the top, the oldest out.** Count identical, order identical, every index shifted by one, so no composition check can fire. The shipped `positional:` warning names this mechanism; nothing had run it. | `audit_flow_locality.py` |
| **M4** | **The cheap descriptor goes ambiguous and `full` picks a TWIN.** When the recorded control MOVES landmark and a same-named one takes the place it left, the twin matches every declaration the recording holds and the original does not. | `audit_flow_level_witness.py` |
| **M6** | **A row-action button in a DIV grid falls to an unwitnessed ordinal where the identical `<tr>` grid does not.** `recordAtoms` comes from `el.closest('tr,li,dl,article,figure,fieldset')`, so MUI DataGrid / AG Grid rows carry none, and the step lands in the #83 silent population. Same table, same data, same tie: `<tr>` 0 unwitnessed, `div[role=row]` 2 of 2. | `audit_flow_rowlabel.py` Q3c |

### 1.2 The guard that was supposed to catch it is absent or disarmed

| # | mode | probe |
|---|---|---|
| **M5a** | **The `positional:` warning is gated on a STORED review line.** The runner re-derives the predicate (which makes a STALE line harmless, as its comment claims) and then ANDs it with the line being present — which does nothing for a MISSING one. **It reaches 0 of the 2 at-risk steps in `flows/`.** | `audit_flow_trust.py` T2 |
| **M5b** | **The `NO EFFECT` guard is gated on a STORED `unevidenced:` line, trusted not re-derived.** Absent → a dead click on a hollow step passes. Stale → a step that DOES have a falsifier is failed. One file on disk carries a line the current recorder would not write. | `audit_flow_trust.py` T3 |
| **M7** | **A `stop_after` run never computes the positional note at all.** It returns through a branch that does not call `_positional_note()`, so `positional` is `[]` and the reason carries nothing. | `audit_flow_trust.py` T4 |

### 1.3 Measured and found SOUND — no change

| | verdict | evidence |
|---|---|---|
| hollow assertions on the files on disk | **0 of 105 steps** | `audit_flow_mutation.py` |
| a content-witnessed descriptor under re-sort, churn, drop-other, insert-above | **0 SILENT of 18 cells** | `audit_flow_locality.py` |
| `drop-target` (#99's gate) | **100% REFUSED, 3,808 targets, all three resolver arms** | `audit_flow_level_witness.py` |
| a `<tr>` whose printed label is empty (item 22) | descriptor keeps the name, resolves at level 1, round-trips | `audit_flow_rowlabel.py` Q1 |
| `near=` as a descriptor key when the cell it names is EDITED | **REFUSED — loud, not silent** | `audit_flow_rowlabel.py` Q3a |

---

## 2. The ranking, and the measurement that justifies it

The ordering rule is the brief's: *acts wrongly and persists* outranks *acts
wrongly once*, which outranks *a warning that does not fire*.

| rank | mode | why it sits there |
|---|---|---|
| **1** | **M1** | The only mode whose consequence SURVIVES THE RUN. Every other silent pass is one bad replay; this one writes the wrong element into the flow file, after which every future replay acts on it and nothing anywhere will say so again. It also needs no page change to fire — a typo or a ref read one turn too early is enough, and mmids are additive so a stale number names a DIFFERENT control rather than nothing (limitation #1). |
| **2** | **M6** | A silent mis-bind on the commonest enterprise table shape there is, and it is a one-line declaration away from being witnessed. Measured: identical data, `<tr>` 0 unwitnessed / `div[role=row]` 2 of 2. #111 already measured the shipped record rule at **18.6%** coverage against **41.0%** for a structural one, and named this the largest actionable lever; this is the sub-case where ARIA declares the answer outright. |
| **3** | **M2 / M3** | Wrong action, one run, and the population is known (`OPEN.md` item 2's ~53%). Ranked below M6 because M6 *moves targets into* this population, and below M1 because it does not persist. M3 is ranked with M2 rather than under it: it is the arm where **no composition check can fire at all**, so it is the harder half and it had never been run. |
| **4** | **M4** | Wrong action, one run, and 90.2% WRONG under its own mutation — but the mutation is a conjunction I constructed and its field prevalence is **unmeasured and not measurable from a static corpus**. Ranked here on that uncertainty, not on the percentage. |
| **5** | **M5a / M5b** | No new wrong action: they are the mitigation failing to fire. M5a's blast radius **on this repo's files is zero** — see §5, where both at-risk steps turn out to be protected by something the warning cannot see. Kept at 5 and not lower because the fix is one word. |
| **6** | **M7** | A partial run only, and `stop_after` exists for one measurement (`OPEN.md` item 12). |

### What the end-to-end sweep actually says

`audit_flow_locality.py`, 42 cells: a 4-row invoice list, a flow that deletes
row 2, and the postcondition an agent records. The page is a MODEL — a click
removes the row the resolved mmid belongs to — so "which row went" is observed,
not inferred, and the verdict comes from that fact and the runner's status
together. `ANNOUNCED` is PASSED-and-wrong-but-the-run-said-so (#83's
`positional:` note), counted apart from SILENT so a shipped mitigation is not
scored as absent.

```
witnessed    {'CORRECT': 13, 'ANNOUNCED': 0, 'SILENT': 0, 'REFUSED': 3, 'DETECTED': 2}
texty+line   {'CORRECT': 3,  'ANNOUNCED': 4, 'SILENT': 0, 'REFUSED': 9, 'DETECTED': 2}
texty        {'CORRECT': 3,  'ANNOUNCED': 0, 'SILENT': 4, 'REFUSED': 9, 'DETECTED': 2}
bare+line    {'CORRECT': 2,  'ANNOUNCED': 4, 'SILENT': 0, 'REFUSED': 6, 'DETECTED': 0}
bare         {'CORRECT': 2,  'ANNOUNCED': 0, 'SILENT': 4, 'REFUSED': 6, 'DETECTED': 0}

count        {'CORRECT': 7, 'ANNOUNCED': 4, 'SILENT': 4, 'REFUSED': 13, 'DETECTED': 2}
none         {'CORRECT': 9, 'ANNOUNCED': 4, 'SILENT': 4, 'REFUSED': 13, 'DETECTED': 0}
identity     {'CORRECT': 7, 'ANNOUNCED': 0, 'SILENT': 0, 'REFUSED': 7,  'DETECTED': 4}

base         {'CORRECT': 13, ...everything else 0}          <- the control
resort       {'CORRECT': 3, 'ANNOUNCED': 4, 'SILENT': 4, 'DETECTED': 2}
churn        {'CORRECT': 3, 'ANNOUNCED': 4, 'SILENT': 4, 'DETECTED': 2}
drop-other   {'CORRECT': 2, 'REFUSED': 10, 'DETECTED': 1}
drop-target  {'REFUSED': 13}
insert-above {'CORRECT': 2, 'REFUSED': 10, 'DETECTED': 1}
```

Four things in that table are worth more than the counts.

**The assertion agents actually record is both the most brittle and the least
localising.** `count` is the only assertion producing DETECTED — and **both of
its DETECTED cells are FALSE ALARMS**: the correct row was deleted and the
check failed because the list changed shape around it. The same assertion is
SILENT on 4 cells where the WRONG row went. `identity` — a `search_page` for
the deleted row's own text, recorded as an absence — is **0 SILENT and 4
DETECTED**, and produces no false alarm anywhere.

**CHURN is exactly as dangerous as a re-sort and had never been run.** Both are
4 SILENT. The recorder's own `positional:` text names churn as the third
mechanism; this is the first time anything executed it.

**The shipped mitigation works, and the only difference between the rows that
carry it and the rows that do not is a stored review line** — `bare` vs
`bare+line` are the same page, the same descriptor and the same assertion, and
one says so while the other does not. That is M5a, priced.

**`drop-target` is 13/13 REFUSED**, which is #99's gate holding, and it is the
control that stops "refuse more" being read as the fix for everything above.

---

## 3. The three designs

### D1 — check the binding against the page (for M1, rank 1)

**The defect, run:**

```
T1  a resume binding is substituted without being checked
      candidates offered: ['ref_10 | button name="Delete"', 'ref_11 | button name="Delete"']
  bind to a ref that is NOT on the page          passed / acted on ref_4242
  bind to a control that is NOT a candidate      passed / acted on ref_99
  ...and the patch it proposes names             Archive everything
  CONTROL a real candidate still binds           passed / acted on ref_11
```

`_bind` does `ref = re.sub(r"^ref_", "", str(binding)).strip()` and then
`set_ref`. There is no lookup. `_propose_patch` *does* look the mmid up — and
returns silently when it is absent — so a bogus bind acts with no patch, while
a bind to a REAL but wrong control acts **and** proposes rewriting the step's
target to it. `mcp_server.py`'s `patch` branch checks only that the step index
and target path still exist (`if where not in tgts: skipped`), so it writes.

**The design.** Refuse a binding that does not name a TARGETABLE ENTRY in the
listing the runner just fetched, and re-offer the candidates. The entry pool is
the collector's own `clickable || editable` verdict — a declaration, not a
second opinion (`_targetable`'s docstring: #18 measured two rules disagreeing
about what a control is as 60% of an accuracy gap). This is #24/#49's own rule
applied to the resume path, which is the one path it was never applied to.

**Deliberately NOT refusing a binding outside the CANDIDATE list.** `_candidates`
caps at 12 and appends `... and N more`, so an agent binding to the 13th is
answering correctly. The entry test is exact and has no such cost.

**Cost: zero for a correct binding**, which the control above pins. The cost is
one refusal where the agent named something the page does not have — the case
that today acts and lies. No measurement is owed because there is no trade:
a ref that is on no listing cannot be the ref the agent meant.

**Falsifier if built:** T1's CONTROL must stay `passed / acted on ref_11`.

### D2 — widen the record selector by the ARIA role (for M6, rank 2)

**The defect, run** — the SAME invoice table, the same tie, two markups:

```
Q3b  <tr> rows
      mmid=11   near='$250.00'   level=3 nth/of=0/2 atoms=True
      mmid=19   near='$250.00'   level=3 nth/of=1/2 atoms=True
    descriptors that fell to an ORDINAL                      2
    ...of those, UNWITNESSED (nothing confirms the position) 0

Q3c  THE SAME TABLE BUILT FROM DIVS (MUI DataGrid, AG Grid)
      mmid=10   near='$250.00'   level=3 nth/of=0/2 recordAtoms=[]
      mmid=18   near='$250.00'   level=3 nth/of=1/2 recordAtoms=[]
    descriptors that fell to an ORDINAL                      2
    ...of those, UNWITNESSED  <-- the #83 silent population  2
```

**The design.** `el.closest('tr,li,dl,article,figure,fieldset')` is a list of
HTML tags that declare a record. ARIA declares the same thing with
`role="row"`, `role="listitem"` and `role="article"`, and the WAI-ARIA host
language mapping makes those the role `<tr>`, `<li>` and `<article>` already
have. Adding them is the ARIA half of a list that currently has only the HTML
half — the same move as #30's `<main>` tie-break and #24's `type=submit`. No
class name, no framework name, no threshold.

**Cost, verified rather than assumed: `recordAtoms` is read by
`core/flows/descriptor.py` and by nothing else.** Checked across `core/`,
`mcp_server.py` and `extension/background.js`: three reads, all in
`descriptor.py`. So this changes no listing character, no token figure and none
of the four rulers.

**The one honest complication, and it is why this is a design and not a
one-liner.** The identical selector is spelled at `background.js:1081` and
`:11608` inside `_obsSig`, which is the observe→act guard (`OPEN.md` item 1).
Widening THAT copy makes a div-row control's signature include its row's text,
which would make the guard stricter and needs its own both-halves measurement
(#41/#44). **Widen the `recordAtoms` copy at `:10249` alone**; the three sites
are a forced duplicate of two different concepts and should be tagged as such
so a future widening cannot drift them apart silently (principle 17, `MC2`).

**Benefit:** every tied crowd in a div-built grid moves from the unwitnessed
population into the witnessed one. On the fixture that is 2 of 2. The corpus
number this would move is #111's 18.6%, and **measuring that is the close
condition** — rerun `audit_record_definition.py` with the widened selector and
report the coverage delta beside the WRONG rate on its mutation arms, because
#111 also measured a record rule that looks obviously right on coverage and is
WRONG more often than the one that ships.

### D3 — stop gating the two warnings on a stored line (for M5a/M5b, rank 5)

**The defect, run:**

```
T2  the positional warning is gated on a STORED line
  unwitnessed ordinal, line present -> warned    True
  unwitnessed ordinal, line ABSENT  -> warned    False
      at-risk steps in flows/ and whether they carry the line:
        ev-bootstrap-modal-demo.flow.json  step 2   line=False
        ev-todomvc-react.flow.json         step 7   line=False
  ...so the warning reaches N of 2 on disk       0

T3  the NO EFFECT guard is gated on a STORED line
  hollow expect, line ABSENT  -> run             passed
  hollow expect, line present -> run             failed
  CONTROL no expect, no line  -> run             failed
```

`_positional_note` requires `_flagged AND unwitnessed_ordinal(t)`. The recorder
writes the line **iff** `unwitnessed_ordinal(_t)` — the same predicate — so for
a flow recorded by the current recorder the conjunct is pure overhead, and for
every older or hand-edited file it is a gate that cannot open. Its own comment
says asking the descriptor directly "makes this self-correcting for every flow
already on disk"; the conjunct is what stops that being true.

**The design: delete the `_flagged` conjunct.** The re-derivation already does
the whole job, and it is the half that makes a stale line harmless. Verified
both ways: with the line forced on, both at-risk files produce
`1 step(s) were pinned by POSITION alone and passed: step 2 (computer). …`.

**M5b is the same shape and a bigger change.** The `NO EFFECT` guard reads
`unevidenced:` and cannot re-derive it, because the predicate needs the state
before the step. The file DOES carry that: the fold of `require` and the
earlier steps' `expect`s is exactly what `audit_flow_mutation.py` computes, in
~20 lines, with no page and no round trip. **Recorded as a design, not
recommended yet**, because the honest reach is unmeasurable from the file
(§4) and because getting it wrong in the over-claim direction fails a working
step.

---

## 4. DON'T BUILD, each with its number

### The aggressive content witness — +1.0pp over the conservative one

`audit_flow_level_witness.py`, 36 frozen sites, 3,808 targets, all three
resolver arms scored on the SAME entries in the SAME pass (#19):

```
mutation           arm       CORRECT  REFUSED    WRONG
base               shipped     99.9%     0.1%     0.0%   n=3808
                   tiebreak    99.9%     0.1%     0.0%
                   primary     99.9%     0.1%     0.0%
move-and-twin      shipped      0.0%     9.8%    90.2%   n=3529
                   tiebreak    12.1%     9.8%    78.1%
                   primary     13.1%     9.8%    77.1%
edit-cell          shipped     92.2%     7.8%     0.0%   n=1911
                   tiebreak    92.2%     7.8%     0.0%
                   primary     92.2%     7.8%     0.0%
drop-target        shipped      0.0%   100.0%     0.0%   n=3808
                   tiebreak     0.0%   100.0%     0.0%
                   primary      0.0%   100.0%     0.0%
twin-elsewhere     shipped     99.9%     0.1%     0.1%   n=3808
                   tiebreak    99.9%     0.1%     0.1%
                   primary     99.9%     0.1%     0.1%
rename-neighbour   shipped     99.6%     0.4%     0.0%   n=3808
                   tiebreak    99.6%     0.4%     0.0%
                   primary     99.6%     0.4%     0.0%

SPLIT on whether the tie-break CAN fire (move-and-twin only)
  tie=True  shipped      0.0% CORRECT   0.0% REFUSED  100.0% WRONG  n=2168
  tie=True  tiebreak    19.7% CORRECT   0.0% REFUSED   80.3% WRONG
  tie=True  primary     19.7% CORRECT   0.0% REFUSED   80.3% WRONG
  tie=False shipped      0.0% CORRECT  25.3% REFUSED   74.7% WRONG  n=1361
  tie=False tiebreak     0.0% CORRECT  25.3% REFUSED   74.7% WRONG
  tie=False primary      2.6% CORRECT  25.3% REFUSED   72.0% WRONG
```

**`primary` — the content witness as a key at every level, which is what the
ordinal path already does — buys +1.0pp over `tiebreak` and reaches the half
where no tie exists at 2.6%.** Not worth the second rule and the #99 hazard it
would carry with no `of` to gate on. DON'T BUILD.

### `tiebreak` is a CANDIDATE, not a recommendation, and the reason is the mutation

`tiebreak` records the element's page-unique `recordAtoms` on a NON-ordinal
descriptor and uses it to break a tie among the cheap descriptor's hits,
falling through to today's rule with the atoms stripped when there is no tie.
It is **zero cost on five control arms** and recovers **19.7% of the
tie-eligible population — essentially all of the 18.5% that has a witness.**

What stops it being a recommendation is that its only benefit arm is
`move-and-twin`, which is a conjunction I constructed and whose field
prevalence is unmeasured. **The close condition is a prevalence number, not
another resolver arm**: two captures of one real app across a UI change, with
the question "did a control change landmark while a same-named one appeared
where it was". A static corpus cannot answer it (#25), and #26's rule against
patching on a constructed n applies.

### Refusing an unwitnessed ordinal — already decided, restated so it is not re-opened

`OPEN.md` item 2 measured it: ~14% of all descriptors would pause on an
UNCHANGED page. That is losing the feature, not a safety cost. §2's table is
consistent with it — `base` is 13/13 CORRECT and every REFUSED cell is a page
that really changed.

---

## 5. Where I was wrong, and where the brief was

**Four measurement bugs of mine, all caught by re-deriving (principle 8):**

1. **`audit_flow_mutation.py` fabricated a url.** When the fold had no
   pre-value for `("url",)` the bridge answered `http://flow.test/`, which
   never equals a recorded absolute url — so the check failed and the step was
   scored WITNESSED. It credited **4 steps with a falsifier the model cannot
   support**, in the flattering direction. Every other kind went through
   `_get`, which answers with the recorded value and marks the key unknown;
   this one did not (principle 17, in my own harness). Fixing it moved
   `downstream_silent` WITNESSED from 87 to 58.
2. **`audit_flow_level_witness.py`'s twin copied the target's `recordAtoms`**,
   so the content witness could not fire by construction and the corpus arm
   reported the variant recovering nothing — while the pure-Python firing proof
   passed. #72's lesson on my own harness: when an arm reports no effect, the
   next question is what the mutation models.
3. **The same probe's aggressive arm stripped atoms from ORDINAL targets too**,
   disabling #83's shipped witness — which read as that arm IMPROVING
   `edit-cell` from 92.2% to 100%. A probe bug in the flattering direction for
   the arm I was most inclined to recommend.
4. **I read a stale artefact as a current one.** `lvl.json` from the pre-fix run
   was still on disk when the post-fix run had not finished; the numbers I was
   about to quote were the old ones. The tell was that `edit-cell` still showed
   an improvement that the fixed code cannot produce. #59's rule — check a saved
   artefact before trusting a live result — inverted.

**Two corrections to the brief:**

- **"the 52.6% of ordinal-bearing descriptors cannot be witnessed" understates
  what the corpus can do, and `audit_flow_level_witness.py` is why.** 61.0% of
  targets are TIE-ELIGIBLE (no ordinal, no section in the key) and **18.5% of
  those have a page-unique content witness that is currently not stored at
  all** — because `build()` attaches `atoms` only on the ordinal path. The
  unwitnessed figure is about the population that HAS an ordinal; there is a
  second, larger population that could carry a witness and does not.
- **M5a's blast radius on this repo's files is ZERO, and I nearly reported
  otherwise.** The warning reaches 0 of 2 at-risk steps — but reading those two
  steps shows neither needs it: `ev-todomvc-react` step 7 asserts
  `.todo-list li.completed text="{{new_todo_input}}"`, which is an IDENTITY
  assertion and catches a wrong bind; and `ev-bootstrap-modal-demo` step 2
  binds one of two `Close` buttons that close the same modal, which are
  interchangeable. **The two steps that lack the warning do not need it, for
  reasons the warning cannot see.** It is a detector that cannot fire
  (principle 15), not a live wrong answer here.

---

## 6. `OPEN.md` item 22, answered

The coordinator asked whether a `<tr>` losing its own label when one of its
cells is interactive is a break path for record and replay.

```
Q1  item 22's three-row table: does the <tr> entry carry a NAME?
      mmid=6    descriptor-name='Alpha J. Smith Shipped'
      mmid=10   descriptor-name='Beta K. Johnson Processing'
      mmid=14   descriptor-name='Gamma Unassigned✎ Pending'     <- the editable row
    the editable row is collected as a <tr>              True
    ...and its descriptor has a non-empty name           True
    ...which resolves back to it                         True
    ...at level                                          1
```

**No.** A descriptor is built from the structured entry, and `_name_of` falls
through name → label → placeholder → text, so the editable row's identity is
intact and resolves at the cheapest rung. Item 22 is a `_fmtLine` defect; it
stops at the listing.

Its THIRD sighting does reach this feature, and the answer there is that the
failure is **loud**:

```
Q2  mmid=11  name=''  near='$250.00'  level=3    <- the key IS near=
Q3a one amount is corrected
    row 1042 (the edited one)            REFUSED
    CONTROL rows 1043/1044 (untouched)   ['CORRECT', 'CORRECT']
```

So a row-action button's descriptor **is** keyed on `near=` — the field the
legend disclaims — and when the cell `near=` named is edited, the step REFUSES
rather than mis-binding. A refusal costs a model turn (#38) and is the right
direction.

**What is NOT fine is M6**, and it is the one thing item 22 should carry
forward into this feature: the `<tr>` shape is the BEST case for the content
witness, and the identical grid built from `div[role=row]` — which is what the
libraries the sighting names actually emit — loses `recordAtoms` entirely and
lands in the silent population. §3's D2 is the fix and it is a declaration.

---

## 7. Prior art: what moved

Checked against `FLOW-UNBREAKABLE-2026-11.md` §prior-art and `SURVEY-2026-11b`,
which is the November pass. **Nothing in record/replay moved in the window.**

- **Playwright** — a search surfaced nothing dated November or December 2026
  and the third-party release feed it found was last updated 2026-10-15. That
  is an absence of evidence from one search, not a verified absence, and it is
  worth one look at `playwright.dev/docs/release-notes` before anyone restates
  it. One item in reach IS adjacent, and it is PARITY rather than a gap: the
  release notes record 1.65 making actions wait for an element to be **not
  inert**, which our collector already answers by dropping `[inert]` elements
  (verified: `inert` is in `test_ledger.py`'s `SPEC_DELETES`), so a descriptor
  cannot resolve to one. `locator.filter({visible})` is 1.51 and the Healer
  agent 1.58, both already recorded.
- **Cypress, Chrome Recorder, workflow-use, Midscene, Stagehand** — nothing new.
- **ONE PAPER BOTH SURVEYS MISSED, and it is in our space.**
  **`arXiv:2603.20340v3` — "ContractSkill: Repairable Contract-Based Skills for
  Multimodal Web Agents"**, 7 authors, v1 2026-03-20, v3 2026-04-15. It converts
  a draft skill into an executable artefact with explicit procedural structure
  to enable **deterministic verification**, **fault localization** and
  **minimal local repair** — which is, in those three words, our postcondition,
  our `at`/`log` and our patch proposal. It predates both surveys and neither
  cites it. **Flagged, not imported:** the abstract page gives no detail on what
  a contract contains, and `FLOW-UNBREAKABLE`'s claim that nothing in the space
  does promoted postconditions should be re-checked against the full text before
  it is restated. Note also that "minimal local repair" sounds like an automatic
  EDIT, which is what runner rule 3 forbids — if so, that is a contrast worth
  recording rather than a gap. No number from it is used anywhere here.
- **Not imported, per #109's rule:** `arXiv:2603.20358` (single author; already
  dispositioned in `SURVEY-2026-11b` as a weaker cousin) and `arXiv:2505.17716`
  (AgentRR), which records and replays agent EXPERIENCE rather than a
  verifiable flow and has no assertion half.

---

## 8. What this sample does NOT cover

- **The corpus is this repo's own 25 flow files, and `run_flows.py` resets the
  fixture before every one.** `audit_flow_mutation.py` therefore measures
  flows written by people who knew how the recorder works, against apps built
  for them. 1 of 25 is unusable to it at all (`shadcn-playground-idempotent`,
  whose step-1 search assertion the fold model cannot reproduce), and 13 need a
  stubbed `CB_SECRET_*` to get past `secrets.resolve`.
- **`audit_flow_mutation.py` cannot see any state the recording did not turn
  into a CHECK.** `_checks` understands three tools, so an observation the agent
  made and the recorder discarded is invisible to the fold — which is why 39 of
  105 steps come back UNKNOWN rather than SILENT or WITNESSED, and why the
  `guard_disarmed` count of 28 is **NOT reported as a finding**: it rests
  entirely on those UNKNOWN cells, i.e. on the model's own blindness. The one
  cell that does not (`txt-pg-validation` step 3, where the file shows a
  falsifier and the stored line claims there is none) is one step, and it is a
  stale line the current recorder would not write.
- **`audit_flow_locality.py` is 42 synthetic cells, not a corpus.** It is a
  mechanism demonstration with its controls; the populations it names
  (`witnessed` / `texty` / `bare`) are real and their SHARES are not measured
  here — #111's 18.6% is the nearest number and it is about a different
  denominator.
- **`move-and-twin` is a conjunction I constructed.** Its 90.2% WRONG measures
  the mutation as much as the code, which is why D3's conservative variant is a
  candidate rather than a recommendation.
- **`audit_flow_level_witness.py` inherits the frozen corpus's limits** — 36 of
  45 sites scored, the rest non-deterministic on replay (#16 names 18 of 108),
  and the between-RUN drift shows as `base` reading 99.9% rather than 100%. The
  three arms are compared WITHIN one run on the same targets, so that drift
  does not reach the comparison (#19), but it does reach any figure quoted
  across runs.
- **No live pass.** Everything here runs offline against the real runner, the
  real descriptor and the real collector; nothing was driven through a real
  Chrome and the extension. Principle 12 says that is owed before any of these
  designs ships, and `tools/run_flows.py --playground --local-only` is the
  stack to do it on.
- **The oracle problem is untouched** (`FLOWS-FAILURE-SURFACE` "not covered"
  §1). Every probe here asks whether a flow could FAIL. None asks whether what
  it asserts is the RIGHT thing, and no amount of this kind of measurement
  reaches that.

---

## 9. How to re-derive any of it

```bash
# every probe's firing proof -- each PLANTS the defect and shows it reported
python tools/audit_flow_mutation.py --self-test
python tools/audit_flow_locality.py --self-test
python tools/audit_flow_trust.py --self-test
python tools/audit_flow_rowlabel.py --self-test
python tools/audit_flow_level_witness.py --self-test   # needs no browser

# the corpus runs
python tools/audit_flow_mutation.py                    # 25 flow files, no browser
python tools/audit_flow_locality.py                    # 42 cells, no browser
python tools/audit_flow_trust.py                       # reproductions, no browser
python tools/audit_flow_rowlabel.py                    # needs playwright
python tools/audit_flow_level_witness.py --sites 45    # needs playwright + temp/frozen
```

`audit_flow_level_witness.py` reuses `audit_flow_resolve.py`'s HAR machinery
rather than copying it, so a change to the corpus or the collector reaches both
(principle 17). `temp/frozen` is gitignored; a worktree needs it symlinked from
the main checkout.

No product code was changed by this work. `tools/test_flows.py` is 311/311 and
`tools/test_contracts.py` is 126/126 on the tree these probes were written
against.
