# Post 021 — I went to fix a bug. It wasn't there. The fixture found a worse one.

Status: DRAFT, not posted. Every figure is from CLAUDE.md #123 and
`tools/audit_clipped_click.py`, or from the commit that cites them.

Register: plain. No em-dashes, no bold headers in the body, contractions, short
sentences mixed with long.

**Claims this post is NOT allowed to make.**

- It must not present the clipped-click defect as something we fixed. We
  measured it at zero on 39 real sites and chose not to build. Say that.
- It must not imply hover-only controls are now handled. They are correctly
  absent, because the page is not rendering them, and the recovery (hover then
  re-read) predates this work by months.
- It must not quote 8.31% as a defect rate. It is the firing rate of a detector
  we rejected, and almost all of it is harmless.
- It must not claim the fixture reproduces a real site's markup. GitHub is in
  the corpus and produced zero, so the idiom the fixture uses is not GitHub's.

---

Our open-issues file had a line in it for weeks. A control that only exists
while you hover it has a zero-width box, so acting on its ref can't reach it.

I sat down to fix that and the first thing I did was try to reproduce it.

There are four ways a page hides a hover rail. I drove all four through the real
collector and the real action path.

| how the page hides it | collected? | acting on the ref |
|---|---|---|
| `display:none` until hover | no | there is no ref |
| `visibility:hidden` until hover | no | there is no ref |
| zero-size on the control | no | there is no ref |
| `opacity:0` until hover | yes | works fine |

In no case does the thing the issue describes happen. Three of them produce no
row at all, which is correct. The page isn't rendering that control, nobody can
see it or click it, and it isn't a control right now. The fourth is listed and
clickable.

So the real hover problem isn't "I can't act on it". It's "I can't discover it".
And the recovery for that was measured a while ago: hover the row, read again.
On 38 of 115 live sites that reveals controls, 528 of them, with nothing lost.

That's the third time an item in that file turned out to be written from reading
the code rather than running it. I keep finding this. The only thing that works
is to reproduce it first, every time, even when the issue is one line and
obviously true.

Here's the part that made the afternoon worth it.

The fixture I built to reproduce the bug didn't reproduce it. I'd used
`width:0; height:0; overflow:hidden` on the wrapper, which is one of the ways a
row-hover rail gets built. The button inside keeps its own 72 by 21 box. So the
browser says it's visible, we list it, and our click pre-flight says nothing is
blocking it.

Then I asked what's actually painted at the coordinate we're about to click.

`[td, table, body, html]`. The button isn't there. It's clipped out. A trusted
click lands on the table cell, and the tool reports success.

That's our oldest and worst bug family: an action landing somewhere other than
the element while we say it worked. We've had three of those and they each took
days.

So I wrote the detector. The obvious one is "the target isn't in its own hit
stack at the point we're about to click". On 39 frozen sites that fires on
**8.31% of every control**, and 55.6% on one site. I looked at what it was
catching. Almost all of it is an `<svg>` inside its own `<button>` — the stack
returns the button, which is the normal case, and clicking it is exactly right.
Shipping that would have broken working clicks on one page in eight.

Narrowed to the thing the fixture actually does — an ancestor with
`overflow` set whose box doesn't intersect the target's — it reports 6.

I looked at those too. All six were one site, and the "clipper" was `<body>`.
The document scroller's box is the viewport, so everything below the fold
"doesn't intersect" it. That's being off-screen, which scrolling fixes.

Excluding the document scroller: **zero, on 39 sites.**

So: a real defect, reproducible in a fixture, absent from every real page we
have, and the only detector that catches it without that narrowing would refuse
one control in twelve.

We didn't build it. The probe is committed with its reproduction so nobody
re-derives it, and the issue now says what would reopen it: a live sighting, not
another detector.

Two of my own numbers were wrong on the way there, and both were caught the same
way. The probe prints examples beside every count. 8.31% looked like a finding
until you read the examples. So did the 6. A count with nothing to inspect isn't
a finding, it's a number.
