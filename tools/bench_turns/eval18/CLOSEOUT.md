# eval18 — closeout

Pre-registration: `PREREG.md`, **committed before either arm ran**. Task, read
by both arms from the same file: `TASK.md`.

## Result

| | ChromeBridge | Claude-in-Chrome |
|---|---|---|
| all three projects, right region and plan | **yes** | **yes** |
| total browser calls | **12** | **16** |
| …on the login | 2 | 6 |
| **…net of the login** | **10** | **10** |

Correctness is checked against the app's own `GET /api/state`, never a
self-report. Each arm reported its own split, in the same words.

**NET OF THE LOGIN THE TWO ARMS ARE EXACTLY LEVEL.** That is the result, and it
is the cleanest test yet of eval17's honest reading — that most of its 7-vs-21
was one Chrome obstacle and the arms were close underneath. They are not close
here, they are identical.

## Predictions, scored

- **P1 both correct.** HIT.
- **P2 net of the login the gap is NARROW.** HIT, and more strongly than
  written: it is zero. The prereg said that if the net gap came out large,
  eval17's reading was wrong and this entry had to say so. It did not.
- **P3 the other arm hits the sentinel trap.** **MISS.** It never met it. The
  plan control is a native `<select>` and that arm's listing renders its
  options and selected state correctly — its own note says so. The prereg
  flagged P3 in advance as the one most likely to be wrong, and the reason it
  gave (an agent can simply be careful) was not even the reason it failed: the
  trap was aimed at a control that was never the hard one.
- **P4 the login costs that arm substantially more again.** HIT, 6 against 2,
  same obstacle as eval17 — a password manager injecting a frame so Chrome
  refuses the debugger attach tab-wide. Its agent spent four calls proving it
  was tab-wide and recovering by opening a fresh tab, and wrote that *"nothing
  in the tooling hinted at the cause or at 'open a new tab'; I only got there
  by elimination."* Ours met the same thing, said *"trusted input is blocked on
  this tab by another extension's injected iframe; used the untrusted
  pointer-event path instead"*, and carried on.

## A TIE ON THE NUMBER IS NOT A TIE ON THE MECHANISM

The two arms paid 10 calls each for different things, and that is worth more
than the equality.

**What the other arm paid for**, in its own words:

- The region popup's options are absent from the only listing that hands out
  clickable refs: *"the listing came back byte-identical to before the click,
  so I concluded the click had silently no-opped. It had not."* It found them
  via text and a screenshot, then clicked all three by pixel coordinate.
- The region control's listing is its LABEL, not its state: *"identical whether
  the field reads 'Select a region' or 'eu-west-1', so there is no way to
  verify from `read_page` that a region was ever selected."* One extra call per
  create.
- An unlabelled checkbox rendered as `checkbox "on"` — the DOM default, not a
  label. *"On a form that had instead been 'I accept the terms', guessing would
  have been the only option."* That is fix #6, the oldest entry in our log.

**What ours paid for:** one call, to carrying refs across a navigation. See
below, because the interesting part is that it is not a defect.

## The ref question, reproduced rather than relayed

Our arm reported that refs from a previous dialog read had shifted —
*"ref_76 (the name input) was now a `<td>`"* — and theorised that mmids are
restamped in document order on every read, so a table gaining a row renumbers
everything below it.

**That theory is wrong about our collector, and the measurement says so.** A
row added above a dialog, same document: the input keeps mmid 16, **zero mmids
change identity**, and the new row's controls get fresh numbers. The documented
additive design holds.

**The real mechanism is a navigation.** This fixture is server-rendered, so a
create is POST then redirect then a FULL PAGE LOAD. A new document means a new
registry counting from zero, and with the table one row longer, that position
names something else. Measured: after the reload, the old ref names **nothing**
in the listing — and a `<td>` can carry a stamped mmid without being a listed
entry, which is exactly the `<td>` the agent saw.

Refs being per-document is documented (#1). What stopped it mattering is
`fill_form`'s writability guard (#40): it refused all three fields with
*"it is a `<td>`, which declares neither text entry nor contenteditable —
nothing was written"*, so the cost was one call rather than a corrupt project.
The agent said as much itself.

**No defect, and nothing shipped for it.** The one thing we cannot cheaply do
is distinguish "this ref is from a previous document" from "this ref names a
`<td>` in this one" — after a reload both look identical from inside a single
`fill_form` call, and the guard already prevents the harm.

## What this does not establish

Everything the prereg said in advance: **n = 1 again**, no p-value, order not
rotated, the app is a fixture I wrote, and the login obstacle is a property of
this browser profile. **Two single-task evals are not a series**, and eval18
agreeing with eval17 is one task agreeing with another task, not a replication
in any sense worth leaning on. Wall clock is not reported.

The sentinel trap this eval was partly designed around never fired, so it
measured nothing about #25's family. That half of the design was wasted and the
prereg's own ranking of P3 is the only reason it is visible rather than quietly
dropped.
