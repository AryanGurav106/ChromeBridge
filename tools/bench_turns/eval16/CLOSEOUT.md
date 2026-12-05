# Eval 16 — the first Claude-in-Chrome arm that RAN, and the block was stale

**Date:** 2026-12-05. **Site:** the local fixture `tools/saas_playground.py`
(`localhost:8787`). **Both arms drive the SAME browser profile**, which is a
confound and is named below rather than discovered later.

> **HEADLINE: `docs/OPEN.md` item 20 was WRONG, and I had been deferring the
> whole of Outcome 2 on it.** It records, from 2026-11-19, that
> Claude-in-Chrome "cannot reach `http://localhost:8787`" and that every
> page-touching tool fails with `Frame with ID 0 is showing error page`. Tested
> today: it navigates there and reads the page correctly — four controls, the
> right title. **The limitation was listed from a two-week-old measurement and
> never re-run**, which is the failure #25 and #67 both name, and it cost the
> session its comparison for hours.

---

## 1. What is attributable, and what is confounded

**CONFOUNDED, and not scored:** both arms share the user's real Chrome profile,
so the session cookie ChromeBridge's login set was visible to the other arm.
Its later "logged-in" reads may be riding our session. Any call count that
includes signing in is therefore not a comparison, and is not reported as one.

**ATTRIBUTABLE, because it happened on the same tab, the same page, within one
minute of itself:** how each arm handled limitation #12, and what each arm's
listing says about the same four controls.

## 2. Limitation #12 hit BOTH arms. One recovered in-call.

A password manager injects an iframe when a login field takes focus, and Chrome
then refuses `chrome.debugger.attach` across the tab's whole frame tree
(CLAUDE.md #12). Both arms met it on the same form.

**ChromeBridge** — one call, completed:

```
Filled 2/2 field(s). Submit: submit OK (trusted input is blocked on this tab by
another extension's injected iframe; used the untrusted pointer-event path
instead); navigated http://localhost:8787/ -> http://localhost:8787/projects
```

It named the cause, named the mechanism, fell back to the untrusted pointer
path, and said which path it used.

**Claude-in-Chrome** — two batches lost, then a new tab:

```
actions[2] (computer:left_click) failed: Error clicking: Cannot access a
chrome-extension:// URL of different extension (2 completed, 2 remaining)

actions[0] (computer:key) failed: Error pressing key: Cannot access a
chrome-extension:// URL of different extension (0 completed, 2 remaining)
```

The error names neither the tab nor the cause, and the tab's URL is plainly
`http://localhost:8787/`. Keyboard is blocked too, which is #12's own
prediction — the refusal is tab-wide, not per-op — so there was no input it
could dispatch on that tab at all. **It has no untrusted fallback**, so the
recovery is a new tab, which is the recovery our own documentation names.

Cost: **3 calls** (two failed batches plus the tab create), against **0** on
our side.

## 3. The same four controls, two listings

ChromeBridge:

```
ref_16 | input[email] name="Work email" placeholder="you@company.com" (required)
ref_19 | input[password] name="Password" placeholder="••••••••" (required)
ref_21 | input[checkbox] name="Keep me signed in"
ref_24 | button[submit] "Sign in"
```

Claude-in-Chrome:

```
textbox "you@company.com" [ref_1] type="email" placeholder="you@company.com"
textbox "••••••••" [ref_2] type="password" placeholder="••••••••"
checkbox "on" [ref_3] type="checkbox"
button "Sign in" [ref_4] type="submit"
```

Three differences on four rows, each one a defect this project fixed years ago
in its own arm:

- **The name is the PLACEHOLDER.** Both text fields have a real `<label>` and
  the other arm prints the placeholder in the identity slot. That is fix #6 —
  the name/value/placeholder split — which exists because `example.com` in that
  slot could be a label, a current value or a format hint.
- **`checkbox "on"`.** `on` is the DOM's default `value` for a checkbox with no
  explicit one. It is never written by the page and it is not a label. #42
  records fixing exactly this. **The checkbox's actual purpose — "Keep me
  signed in" — is unrecoverable from that listing.**
- **`(required)` is declared on both inputs and printed by only one arm.**

**And one the other way, stated because leaving it out would make this an
advert:** their listing carries `href=` on every link by default, where ours
needs `detail="brief"`. On the invoices page that let them read the sort
direction off `href="...&dir=desc"` without a second call.

## 4. The task itself: both arms correct

Sorted ascending, the lowest invoice is **INV-1011 / Weyland / 540**, 12
invoices over 3 pages. Both arms reported it. ChromeBridge reached it in **one
round trip** from the login page (`fill_form` + `navigate` + `read_page` in one
batch); the other arm's count is confounded by the shared session and is not
given.

## 5. What this eval does NOT establish

- **No turn comparison.** The shared profile confounds the login, the task is
  one page deep, and n=1. This is a capability demonstration, not a benchmark.
- **Our own new `(sort=…)` flag did not fire here**, because the fixture marks
  its sorted column with a text arrow and declares no `aria-sort`. Printing
  nothing is correct, and it is the measured-harmless reality (#122): the flag
  costs nothing where nothing is declared, and this page declares nothing.
- The fixture is an app we wrote. A public-site comparison still needs a grant
  for ChromeBridge, which is the user's to give — Wikipedia was refused by the
  gate during this run, which is the consent model working.

---

# Part 2 — the PUBLIC-SITE run, once the grant arrived

The user granted `en.wikipedia.org` mid-session, which removes the last block.
**No shared-session confound here**: the task needs no login, so nothing one arm
did could help the other.

**Task.** On *List of largest companies by revenue* — a 66-row sortable table —
identify the company at rank 5, open its own article, and report its
headquarters. Two pages, a large table, and a drill-down.

**Ground truth:** rank 5 is Saudi Aramco; headquarters Dhahran, Saudi Arabia.
Both arms reached it.

## The table read is where they separate

**ChromeBridge, one call:**

```
query_elements("table.wikitable tbody tr", max_results=7)
-> 66 element(s) match, showing the first 7:
   (65 of them RENDERED; 1 match the selector but are not visible)
   <tr> "5 Saudi Aramco Oil and gas 446 92.8 76,660 Saudi Arabia Yes [8][2]"
```

~250 tokens, the TRUE total reported separately from what was shown, and a
caveat that one matching row does not render — which a count assertion built on
the total alone could not tell apart.

**Claude-in-Chrome, one call:** `get_page_text` returned the whole article —
all 50 rows, the by-country breakdown, all 53 references and the see-also list.
Roughly **6,000 tokens for one fact**. That is not a defect in their tool; it is
the only shape available, because **their surface has no `query_elements` and no
`search_page`**. For "what is in row 5 of this table" the options are a
whole-page text dump, a whole-page accessibility tree, a lexical `find`, or
`javascript_tool`. CLAUDE.md #32 built those two tools for exactly this gap, and
#14 records three agents being forced into `javascript_tool` before they existed.

## And the fact extraction separates again

**ChromeBridge:** `search_page("Headquarters")` returned, as its first match:

```
<th "Headquarters"@0> Headquarters | Dhahran, Saudi Arabia[1]
```

Label and value in one call, with ` | ` marking the boundary the page itself
declared between the cells, so they cannot be read as one string.

**Claude-in-Chrome:** `find("Headquarters")` returned
`ref_642: generic "Headquarters" (text)` — the LABEL element, not the value.
The obvious next move, a scoped read of that ref, returns
`generic "Headquarters" [ref_642]` and nothing else. The value is in a sibling
the ref does not reach.

## Scoring, stated narrowly

**ChromeBridge 3 calls, Claude-in-Chrome 5.** I first stopped at 3-and-unanswered
rather than spend more budget widening the gap; that left the comparison
truncated, so it was finished. The two extra calls are ref guesses, which is
exactly the cost: `ref_642` is the label, a scoped read of it returns the label
alone, `ref_640` turns out to be an unrelated history link, and `ref_643` is
where the value lives.

**And the value arrives in two fragments.** `ref_643` is a generic whose own
text is `", Saudi Arabia"` — a string beginning with a comma — with
`ref_644 link "Dhahran"` nested inside it. The reader has to reassemble
`Dhahran` + `, Saudi Arabia` and know which order. Ours returned
`Headquarters | Dhahran, Saudi Arabia` as one string in one call, because
`search_page` quotes the match's enclosing RECORD and marks the boundary the
page declared. That is #26's table work and #42's record climb doing the
reassembly instead of the reader.

n=1, one site, one task. This is a capability demonstration, not a benchmark —
the same framing as Part 1. What it does show, on a real public page with no
confound: the two tools #32 added are the difference between 250 tokens and
6,000 for the same table fact, and the declared-boundary marking in
`search_page` is the difference between getting a value and getting its label.

---

# Part 3 — the recorded flow against every edge case the fixture can produce

`acme-invoice-deepdive` is 5 steps across 4 pages: navigate, log in, filter,
drill into one invoice, verify. Replayed once per chaos flag, each run against a
freshly reset fixture.

| chaos flag | what it does to the app | result |
|---|---|---|
| `reorder` | rows come back in a different order | **PASS** 5/5 |
| `insert` | extra rows appear | **PASS** 5/5 |
| `remove` | rows disappear | **PASS** 5/5 |
| `paginate` | the list becomes paginated | **PASS** 5/5 |
| `badge` | the nav count changes (#59's live shape) | **PASS** 5/5 |
| `depends` | a field's dependency changes | **PASS** 5/5 |
| `rename` | the submit button becomes "Log in" | FAIL, at the target |
| `ja` | the whole UI is localised to Japanese | FAIL, at the target |
| `formwide` | the form's behaviour changes | FAIL, **at the postcondition** |
| `expire` | the session expires mid-run | FAIL, **at the postcondition** |

**Six of ten survive, and they are the right six** — every one is data drift,
which is what the descriptor ladder and the record-text witness exist for. A
re-sort is the case #72 measured at 94.4% WRONG before the witness landed.

**The four failures are the better half, and two of them are the strongest
evidence here.** `rename` and `ja` fail at target resolution, which is correct:
the submit button's declared name genuinely changed, and nothing else on the
page identifies it. Both name the exact target and say which of the step's
three it was.

`formwide` and `expire` fail at the **postcondition**, and that is the case a
weaker system reports as a PASS:

```
formwide  step 1 (fill_form): url is 'http://localhost:8787/',       recorded '…/projects'
expire    step 1 (fill_form): url is 'http://localhost:8787/login',  recorded '…/projects'
```

The fill ran. The submit reported no error. The login silently did not take, and
the only thing that knew was the assertion promoted from an observation the
agent made while recording. That is the whole argument for compiling
postconditions out of a recording rather than asking someone to write them.

## An honest note about my own work

The viewport clause fired on **2 of the 4 failures** — `rename` and `ja` — where
it is not the cause: *"The window is also a different WIDTH than when this was
recorded: 1280px now against 1094px then."* It is correctly framed as a
possibility rather than a verdict (#57 reports it only on a resolve failure, and
only ever as a cause), and on a 1280-vs-1094 difference it is a weak lead that
fired every time a resolve failed. Recorded rather than smoothed over: a clause
that appears on every failure of one kind is drifting toward the always-on
warning #15 priced, and it is mine.

---

# Part 4 — task 2, an INTERACTION rather than a read: sort a Wikipedia table

Same page, different shape: click the Employees header to sort, then report the
company with the fewest employees. n is now 2, and 2 is still not a benchmark.

**Both arms sorted it correctly** (Fannie Mae, 7,000).

## Their `find` beat ours, and that goes first

```
ChromeBridge   NO CONFIDENT MATCH for "Employees column header".
               The 1 below matched only weakly …
               ref_484 [th] "Employees" section=table-body under="List"

Claude-in-Chrome   Found 1 matching element
               ref_377: columnheader "Employees" (columnheader) — … in the table
               on the page, with a "Sort ascending" button associated with it.
```

Theirs was confident, named the role, and volunteered the sort affordance. Ours
flagged a weak match and routed to `query_elements`/`search_page` instead. On
this query theirs is simply better, and #20 already records why ours behaves
that way — it is a lexical matcher and "column header" shares no words with the
element's own name.

## Then the sort happens, and their column vocabulary disappears

MediaWiki sets `title="Sort ascending"` on **every** sortable `<th>` — verified
directly, not inferred:

```
<th ref_479> "Ranks"    class="headerSort" title="Sort ascending"
<th ref_480> "Name"     class="headerSort" title="Sort ascending"
<th ref_481> "Industry" class="headerSort" title="Sort ascending"
```

Their listing of that header row, after the click:

```
columnheader "Sort ascending"  [ref_375]
columnheader "Sort ascending"  [ref_376]
columnheader "Sort descending" [ref_377]
columnheader "Sort ascending"  [ref_378]
columnheader "Sort ascending"  [ref_379]
columnheader "Sort ascending"  [ref_380]
columnheader "Sort ascending"  [ref_381]
columnheader "Sort ascending"  [ref_384]
```

**Eight of nine headers read "Sort ascending".** Not one says Ranks, Name,
Industry, Revenue, Profit, Employees, Headquarters or State-owned. The table's
entire column vocabulary has been replaced by a tooltip describing what the
NEXT click would do — so "which column is this" is unanswerable from the
listing, on the most common sortable-table pattern on the web.

Ours on the same page keeps `th "Employees"`, `th "Ranks"`, `th "Name"`. The
reason is a decision this project made and measured: AccName takes
name-from-content over `title`, which is #37's ordering fix and #114's class F
— the half deliberately **not** changed, because Chrome's spec-correct answer
there is often the less useful string. This is that trade paying off on a real
page.

## Two other things, both costs on their side

Their post-click scoped read of ONE region returned **every row and every cell
of the table** — roughly 8,000 tokens — where a scoped read on our side returns
the scoped subtree. And our click reported the header changing under us
(`role "" -> "columnheader button"`, MediaWiki's sort script initialising
between the read and the click) and said the action was still performed on the
ref named; theirs reported `Clicked on element ref_377`.

## Honest scoring

Two tasks, two different shapes, same site. Ours: 3 calls and 3 calls. Theirs:
5 calls and 4. **n=2 is an anecdote with a mechanism attached, not a
benchmark**, and the mechanism is the part worth keeping: on task 1 it was the
absence of `query_elements`/`search_page`, and on task 2 it was `title`
outranking name-from-content. Both are design decisions with entries behind
them, and both are visible on a page anyone can open.
