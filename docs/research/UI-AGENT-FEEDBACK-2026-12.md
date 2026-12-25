# On-page agent feedback, and the side panel — 2026-12

**The question.** Two asks from the owner: the side panel "seems a lot of ai
slop ui", and *"we need to make more aesthetic look when chromebridge is acting
on the page, do we have it or not like claude in chrome has where there is a
cursor that moves around or something."*

**The short answers, both of which are corrections.**

1. **The panel is not slop, and that impression is stale.** It was restyled in
   `9ad8a52` / `b0d4e6d` and now carries bundled Geist, a token system,
   gradient-border cards and a documented contract with `panel.js`. The
   screenshot is in §6. I made two targeted changes and deliberately did not
   restyle it.

2. **A cursor that moves around cannot work here, and the reason is measured
   rather than argued.** In the agent's real tab, `requestAnimationFrame`
   delivers **zero frames** and a CSS transition **never advances past its start
   value**. A glide would not look worse; it would be *frozen at the wrong
   place*. What shipped instead is a persistent, static overlay — which is also
   where the value is, because a 1-second pulse requires the user to be watching
   at that exact instant, and the tab is hidden by design.

---

## 1. What existed before

`_highlightPage` in `background.js`, called from 7 sites. It injected a
`@keyframes __ab_pulse__` stylesheet and then, on the **target element itself**:

```js
el.style.setProperty('--ab-color', color);
el.classList.add('__ab_highlight__');
setTimeout(() => el.classList.remove('__ab_highlight__'), 1000);
```

Not covered: `computer` coordinate actions (no selector, so no feedback at all),
navigation, scrolling, and any "a session is running here" state.

---

## 2. Three measured defects in it

`tools/audit_highlight_cost.py`, both arms from one page load (MEASUREMENT.md
R3), fixture served over HTTP because `add_init_script` + `set_content` runs
`listener_tag.js` on nothing (C14 / #31). Its `--selftest` refuses to report a
number from an arm it has not been shown able to answer, and **it caught two
vacuous arms on the first run** — a fold regex matching ASCII `x` where the
listing prints `×`, and an animation arm that headless Chromium cannot produce.

### D1 — it changed the listing

`shapeOf` keys a fold group on tag + role + type + **the sorted class list**.
Adding a class to one of twelve identical siblings ejected it:

| | biggest fold group |
|---|---|
| before the highlight | **12×** |
| after the highlight | **11×** + a loose row |

#27 records this exact defect from the other direction ("the chosen option's
extra state class split three siblings into runs of 2 and 1"). **A
representation that changes depending on what the agent clicked a moment ago is
a representation of the agent, not of the page.**

### D2 — it read as page churn

`listener_tag.js`'s net-zero rule collapses an attribute written and restored
**within one MutationObserver batch**. The highlight's add and remove are 1000ms
apart, i.e. two batches, so the rule cannot reach them. Measured per action:

```
delta=2  attrs={"class": 2, "style": 1}
```

#70 fixed precisely this class of defect for `get_page_text`'s
hide-read-restore ("24 `style` records whose net effect on the DOM is exactly
nothing"). This was the same bug one attribute over, in the code whose job is to
be *seen* rather than *noticed*.

### D3 — nothing it drew could move

This is the one that decides the design, and it is measured **in the user's real
Chrome, in a real agent tab, through the shipped extension** — not in a
simulator. A sampler was injected once and then read back with `search_page`,
which uses `chrome.scripting` and attaches no debugger, **so the read could not
change what it measured**:

```
VISPROBE t1216 vis-hidden foc0 df0 css0 / t2216 vis-hidden foc0 df0 css0
       / t3216 vis-hidden foc0 df0 css0 / t4216 vis-hidden foc0 df0 css0
       / t5215 vis-hidden foc0 df0 css0 / t6216 vis-hidden foc0 df0 css0
       / t7216 vis-hidden foc0 df0 css0
```

Over seven seconds: `visibilityState` **hidden**, `hasFocus()` **false**,
**zero rAF frames** in every 600ms window, and a 600ms CSS transition still
reading **0 of 300px**. The samples land exactly 1000ms apart though 600ms was
requested, so `setTimeout` is clamped too.

**This refuted my own hypothesis.** I had reasoned that a CSS transition is
time-based and would therefore advance unpainted, so a declarative animation
would degrade gracefully to its end state. It does not: with no frames the
transition never starts. A transition set while hidden would animate **late,
from a stale position**, the moment the user switches over.

Two further facts from the same session, both worth not re-deriving:

* `Emulation.setFocusEmulationEnabled` (#12's workaround) does **not** change
  `visibilityState` or `hasFocus()`. Checked on a fresh tab twice in one batch
  with the debugger attached: `hidden`/`false` both times.
* One tab out of four reported `visible`/`focus:true` with 120fps. It did not
  reproduce and is **not explained**. Per #50 an unreproducible intermittent is
  not fixed by guessing at it; the design below does not depend on which way it
  resolves, because it treats "frames may not arrive" as the normal case.

**Limitation #12 fired twice during this work**, on exactly the login page it is
documented to fire on, and its message did its whole job. That is a live
confirmation rather than an obstacle, and it is why the measurement had to move
to `/lab/shadow`, a route with no login field.

---

## 3. What comparable products do

| | mechanism | hidden tab |
|---|---|---|
| **open-claude-in-chrome** (reverse-engineered Claude in Chrome) | virtual cursor glides to each click/hover/scroll/drag with a ripple; viewport glow fading ~20s after the last action; `pointer-events:none`; hangs off `<html>` in a **closed shadow root**; hidden for the moment a screenshot is taken | not stated |
| **onyx** PR #19216 ("show the agent's cursor in the user's Chrome") | 64px arrow in the **top layer**, isolated world + closed shadow root, `aria-hidden`, `pointer-events:none`; glide 250–650ms; removes itself after 30s idle | **"the driver waits for the glide only while the tab is showing… A tab behind another one costs no time"** |
| **agentchrome** | blue page border, status pill with Stop, animated agent cursor | — |
| **OpenAI Operator / ChatGPT Agent** | runs in a hosted browser beside a chat panel — it does not have this problem | n/a |
| **Playwright inspector** | a developer tool in a visible window | n/a |

Sources: [open-claude-in-chrome](https://github.com/PaRaD1SE98/open-claude-in-chrome),
[onyx PR #19216](https://github.com/onyx-dot-app/onyx/pull/19216),
[agentchrome](https://github.com/kaijiabo/agentchrome),
[browser-mcp #106](https://github.com/agent360dev/browser-mcp/issues/106),
[MDN Page Visibility](https://github.com/mdn/content/blob/main/files/en-us/web/api/page_visibility_api/index.md).

**Three things to take from this.**

* **Nobody solves the hidden-tab animation problem. They skip the animation.**
  Onyx states it plainly. The glide is a *cost* (250–650ms) paid only when
  someone can see it. For ChromeBridge the tab is hidden *by design and
  permanently* (#12, PRINCIPLES 21), so the mode they treat as an optimisation
  is the only mode we have.
* **Both independently converged on a ~20–30s persistence window.** That is not
  decoration: it is the window in which a user who glances over can still see
  that something happened.
* **Their encapsulation trick does not transfer.** They hide the overlay in a
  closed shadow root because *their* reader cannot pierce one. **Ours can** —
  `listener_tag.js` captures every closed root at `attachShadow` and nine
  traversal sites read `|| el.__abClosedRoot` (#31). Measured here: a closed
  root's contents come back in our own collector's output. Copying them would
  have put the overlay straight into `read_page`.

---

## 4. What shipped

`_agentOverlayPage` replaces `_highlightPage`. Four elements, all static:

* **a ring** over the element that was acted on,
* **a cursor** at the point the action used — which *jumps*, and transitions
  only when `document.visibilityState === 'visible'`,
* **a label pill** naming the op, so switching to the tab answers "what
  happened" without the panel,
* **a session frame** at the viewport edge, cleared 20s after the last action —
  the one thing that answers "is Claude in this tab?" at a glance.

Colour is **the panel's own**: `k-read` blue / `k-act` accent / `k-nav` neutral /
`k-exec` warn, so the ring on the page and the chip in the Activity feed are the
same colour for the same operation. The code it replaced used an unrelated
palette in which `click` was blue on the page and orange in the panel.

### How it stays out of the representation

| property | mechanism | measured |
|---|---|---|
| absent from `read_page` and the structured array | `aria-hidden="true"` on the host, which the collector already drops as a permitted delete reason | OV1 |
| does not shatter folds | never touches the target element | OV2: 12× stays 12× |
| costs the readiness ring nothing | **every update after creation is CSSOM, not DOM** — geometry, colour, label and visibility are custom properties on a rule in our own stylesheet, and mutating `sheet.cssRules[i].style` changes no node and no attribute. The label is `content: var(--cb-label)` for the same reason | OV3: delta **0** |
| cannot break the click pre-flight | `pointer-events:none` throughout, so `elementsFromPoint` skips it | OV7 |
| cannot be injected into | the label goes through `JSON.stringify` after control characters are stripped | OV6 |

**`aria-hidden` is doing the work, not the shadow root.** The root is there for
CSS isolation from the page; the exclusion is a *declaration*, which is how
everything else in this codebase decides what exists (PRINCIPLES 1).

**Creation costs a handful of mutation records once per document; every action
after that costs zero**, against 2-per-action-forever. The host is hidden rather
than removed when idle, so the one `childList` record is paid once.

### A gap closed

`computer(left_click, coordinate=[x,y])` — the one action with no ref, and
therefore the one a watching user has least chance of explaining — drew nothing
at all before, because every call site took a selector. It now places the cursor
and the label at the coordinate.

---

## 5. Where I am guessing

* **The 20s window is inherited, not derived.** open-claude-in-chrome uses ~20s
  and onyx 30s; I took 20s to match. I have no measurement of what a user
  actually needs, and no instrument here can produce one.
* **The visual weighting is judgement.** Ring thickness, glow radius and the
  frame's opacity were chosen by looking at screenshots on light and dark pages.
  No metric scores them.
* **One tab reported `visible` and I cannot explain it** (§2, D3). If it turns
  out the agent's tab is sometimes genuinely visible, the design is unaffected —
  it already enables the transition exactly when `visibilityState` says visible.
* **I have not run this in the owner's own Chrome profile.** That extension is
  the main checkout's; loading a worktree needs a manual reload at
  `chrome://extensions`. What the change *has* had is a live pass in a real
  Chrome with the real unpacked extension — see §5a — so the gap is the owner's
  particular profile (their other extensions, their sites), not "untested in a
  browser".
* **The session frame across a real navigation is still unverified.** A new
  document has no overlay until the next action re-creates it. That is by
  design (§7) but nobody has watched it.

---

## 5a. The live pass, and the defect it found

PRINCIPLES 13 is explicit that the op router and the string contracts are where
features ship inert, and `tools/test_overlay.py` cannot reach either: it
extracts the injected function and calls it directly. So
`tools/audit_overlay_live.py` drives the **real MCP tool** in a **real Chrome**
with the **real unpacked extension** over a **real bridge** — `run_flows`'s
launch path, throwaway profile, grant written into that profile — and then asks
the page what is there.

**Its first run failed L1: nothing drew.** The cause was not the overlay.

> `fill_form` has never drawn on-page feedback for a TEXT field, in any version.

The per-field `highlightInTab` sits *after* `if (kind === 'text') … continue`,
because text writes are deliberately batched into one script (fix #5: typing
into field A orphans the mmids of B..N). So every text field skipped it —
confirmed present in `HEAD`, so it predates this work. **Filling in a form is
the single action a watching user most wants to see, and it was the one action
that showed nothing.** Fixed with ONE highlight after the batch, on the last
field written, labelled `fill_form N fields` — one injection, not N, so fix #5's
economy is not undone for decoration.

**L3 then failed on the fix.** `all: initial` on `:host` resets
`pointer-events` to `auto`. Nothing was actually hit — `all: initial` also makes
the host `display:inline`, so an empty host is zero-sized and
`elementsFromPoint` skipped it, which is why OV7 passed — but that is luck, and
the one property whose failure mode is *"the action path refuses every click"*
does not get to rest on it. The `:host` rule is now explicit.

Final: **5/5**, with the switch observed in both states, which is what makes L4
a control rather than a sentence.

```
L1 PASS  {"aria":"true","pe":"none","shadow":true}
L2 PASS  read_page 3873 chars, no mention of the host
L3 PASS  aria-hidden + pointer-events:none, closed root
L4 PASS  CONTROL  bridge_overlay=false -> nothing drawn
L5 PASS  CONTROL  the action still succeeds with it off
```

And `python tools/run_flows.py --playground --local-only` is **15/15** with the
changed extension loaded, which exercises `fill_form` + submit on real pages.

---

## 6. The side panel

The "AI slop" impression is stale. The current panel:

* bundles Geist and Geist Mono locally, with a stated reason (the panel tells
  the user nothing leaves their machine, and a webfont request would make that
  sentence false);
* has a real token system, gradient-border cards matching the project's site,
  and a documented contract with `panel.js`;
* collapses every card and remembers the fold state.

**Two apparent bugs I found in it were my own test seed, not the product** —
caught by re-deriving before believing (MEASUREMENT.md R1). The feed is `push`ed
oldest-first and `paintFeed` reverses it, so my newest-first seed made a correct
`.reverse()` look like a defect; and "Up 0s" came from the stub's `get_status`
returning `Date.now()`, overriding the seeded uptime. Both would have been
reported as defects.

### What I did change

* **A live dot on "Acting on."** A card showing an action from 40 minutes ago
  looked identical to one showing an action from two seconds ago: the only
  difference was a relative timestamp, which the eye does not read as state. The
  dot uses the **same 20s window** as the on-page session frame, so the panel and
  the tab are two views of one state rather than two numbers that can disagree.
  It is animated — and that asymmetry is the point: **the panel is a document
  the user is looking at, the agent's tab is not.**
* **A switch for the on-page overlay**, in Settings, default on, read from
  storage on every action rather than cached — so turning it off takes effect on
  the next *action*, not the next *worker*. Same rule the permission gate follows
  (PRINCIPLES 20).
* One CSS correction found on the way: `.switch[aria-checked="true"]` meant
  "checked is a WARNING", which is true of the pause switch and of nothing else.
  Scoped to `#pause_btn`, or the new switch would have told the user that having
  the overlay on is a caution state.

---

## 7. What I deliberately did not build

* **A gliding cursor.** Measured impossible (§2, D3). This is the owner's
  explicit ask and the answer is no, with the number.
* **An overlay on `navigate`.** A navigation destroys the document, so it would
  be created and immediately discarded; the next action re-creates it, so the
  gap is one step. Drawing it would cost a `runInTab` per navigation for a frame
  nobody sees.
* **A mutation-ring exclusion for the overlay.** It would remove the handful of
  creation records, and it needs either an edit to the pre-grant content script
  or a page-reachable `ignore()` API — and the file's own comment records
  exactly why a page-reachable switch is unacceptable ("one call to `pause()`
  would have blinded this signal for the life of the document"). Not worth it
  for a one-off cost.
* **A panel restyle.** It is already good; churning it would risk the
  `panel.js` contract for no gain.
* **A "Stop" control in the page overlay.** agentchrome has one. Pause already
  exists in the panel and is the consent model's own switch; a second one on the
  page would be a second path to a safety-critical action.

---

## 8. Reproducing

`audit_highlight_cost.py` measures **whichever on-page feedback the tree
carries** and names it, so it keeps working on both sides of this change. It did
not start that way: it extracted `_highlightPage` and broke the moment that
function was deleted — MEASUREMENT.md's probe-lifetime rule, hit within the hour
by someone who had just read it. Its *selftest* then broke the same way one
level down, because the proof that the ring arm worked was "the highlight moves
the ring", which **was the defect**. It proves the ring with a real page
mutation now. Run on both trees:

| | pre-change | post-change |
|---|---|---|
| `measuring:` | `_highlightPage()` | `_agentOverlayPage()` |
| biggest fold group, before → after | **12 → 11 (SHATTERED)** | **12 → 12** |
| ring attributes after one action | `{style: 1, class: 3}` | `{}` |
| ring attributes after the 1s removal | `{style: 1, class: 4}` | `{}` |

```
python tools/audit_highlight_cost.py --selftest   # the three defects, either tree
python tools/test_overlay.py                      # 9 checks, 3 of them controls
python tools/test_panel.py                        # 22 checks
python tools/audit_overlay_live.py --selftest     # 5 live, through the real extension
```

Ablation (the only thing that makes the suite evidence):

```
git archive HEAD | tar -x -C /tmp/abl && cp tools/test_overlay.py /tmp/abl/tools/
cd /tmp/abl && python tools/test_overlay.py
```

Measured 2026-12-25 against the pre-change tree: **OV2 FAIL `before=12 after=11`**,
**OV3 FAIL `delta=2 attrs={class:2, style:1}`**, OV4/OV8/OV9 FAIL (no overlay
exists there), and **OV1/OV5/OV7 PASS in both arms**, which is what makes them
controls. OV6 is not a control — its pre-change arm is vacuous because there is
no CSSOM rule to escape into.
