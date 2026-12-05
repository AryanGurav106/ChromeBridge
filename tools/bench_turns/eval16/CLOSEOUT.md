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
