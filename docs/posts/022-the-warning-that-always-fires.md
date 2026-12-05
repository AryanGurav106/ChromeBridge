# Post 022 — Eight people told us the same warning fires on everything. It does. It's correct.

Status: DRAFT, not posted. Figures from CLAUDE.md #124 and
`docs/research/READINESS-FIRING-RATE-2026-12.md`.

Register: plain. No em-dashes, no bold headers in the body, contractions.

**Claims this post is NOT allowed to make.**

- It must not present this as a fix. Nothing changed. The post is a measurement
  and a decision not to act.
- It must not imply the agents were wrong to complain. They were right about the
  firing rate and right to skim it. The measurement explains the cause.
- It must not offer "narrow the window" as an easy win. It is already measured
  at 50.7% false-quiet in a clamped tab, which is our normal condition.
- It must not claim the third option (read at quiescence) is better. Only its
  cost half is measured.
- It must not quote the 29-site corpus as the web. It is a frozen dev corpus.

---

When our agent reads a page, we tell it whether the page is still changing. The
idea is that an agent shouldn't conclude "that button isn't here" about a page
that is still being built.

Eight different agents, across three sessions and two evaluation rounds, have
told us the same thing in nearly the same words. The most recent one, in the
middle of a four-page task:

> Readiness banners fired on essentially every read, including ones where the
> page was plainly settled. None of them was wrong. But after five
> identical-looking banners I was skimming past them.

That last sentence is the whole problem. A warning you skim is worse than no
warning, because it hides the one that matters.

We'd reworded it once already. Nobody had measured how often it fires.

So: 29 sites, and the key move is that the lookback window is a parameter, so
you can ask the same question four ways at once.

| read at | 250ms window | 1000ms | 3000ms (what ships) |
|---|---|---|---|
| the moment a read happens | **100%** | 100% | **100%** |
| one second later | **7%** | 76% | **100%** |
| three seconds later | 0% | 0% | 10% |

Read the top row first. At the moment our agent actually reads a page, the
warning fires on every single site, and it fires at a 250 millisecond lookback
too. That's not the window being generous. Every page in the corpus genuinely is
changing a quarter second after the document loads.

So the warning is right. The agent is reading a page that really is still being
built. That is exactly when "don't conclude something is absent" is worth
saying.

Now read the second row. One second later, 93% of those pages have been quiet
for at least a quarter second. Median time since anything last moved: 916
milliseconds. The 3000ms window still reports all of them, because it still
contains the page's own initial render.

Put together: agents aren't seeing a broken signal. They're reading at the one
moment it always fires, and it's correct every time.

The discriminator is already there. The banner prints the age. "The DOM changed
916ms ago" and "the DOM changed 5ms ago" are different facts and we print the
number.

Two things we could do, both already priced, neither taken.

Narrow the window. Measured at 1000ms: 50.7% false quiet in a throttled tab. Our
agent's tab is backgrounded by design, Chrome throttles its timers, so that is
our normal case. A false quiet is the worst direction this signal can be wrong
in.

Read later. The real lever isn't the banner, it's when the batch reads. We
settle on DOMContentLoaded deliberately. Waiting for the page to actually go
quiet would cost roughly a second per navigation by this data. Against a model
turn of 3.6 seconds, that might well be worth it. Might. Only the cost half is
measured and we don't ship on half a measurement.

The probe's self-test doesn't just show it firing. It shows the window parameter
reaching the data: a page that paints and stops has to be caught by the narrow
window while painting and quiet to it afterwards, while the wide window still
reports it. Without that check all four columns could be identical and the whole
table would be an artefact.
