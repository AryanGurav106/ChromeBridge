# The readiness banner fires on every read, and that is correct

**2026-12-05.** Probe: `tools/audit_readiness_rate.py` (selftest shown firing,
and shown to discriminate). 29 frozen sites.

## Why

Eight independent live sightings, across two eval rounds and three separate
sessions, say the same thing in nearly the same words: the banner fires on
reads that look settled, and after a few of them the agent skims it. The most
recent, from an agent driving a four-page workflow:

> Readiness banners fired on essentially every read, including ones where the
> page was plainly settled. None of them was wrong — the ages were small and
> real — but after five identical-looking banners I was skimming past them,
> which is the failure mode where an always-on warning stops being read.

That is #15's always-on warning, which #43 deleted `readyState` as a trigger
for. #80 measured 83% at DOMContentLoaded; #102 then fixed the WORDING, because
the headline asserted a present tense its own printed number contradicted.
**Nobody had measured the firing RATE since**, and nobody had measured it at the
moment a read actually happens — since #51 a batched `navigate -> read_page`
waits for the navigation to settle, and settle means DOMContentLoaded.

## What it measures

Two questions. The second is the one that turns a complaint into a cause, and
it is measurable rather than arguable because `__abMut.query(scope, winMs)`
takes the lookback as a parameter.

1. At the read moment, how often does the STRONG tier fire?
2. Is that because the page IS changing, or because the shipped 3000ms window
   still contains the page's own initial render?

## Result

STRONG-tier firing rate (`structural > 0`), by lookback window:

| read at | 250ms | 500ms | 1000ms | **3000ms (shipped)** |
|---|---|---|---|---|
| **DOMContentLoaded** | **100%** | 100% | 100% | **100%** |
| +1s | **7%** | 10% | 76% | **100%** |
| +3s | 0% | 0% | 0% | **10%** |

At +1s, the median time since the last mutation is **916ms**.

## What it means, and it is not a defect

**The 100% at the read moment is CORRECT.** It holds at a 250ms lookback too,
so it is not a window artefact: every page in the corpus is genuinely mutating
within a quarter second of DOMContentLoaded. An agent reading there is reading a
page that really is still being built, which is exactly what the banner says and
exactly when "do not conclude something is absent" is worth saying.

**One second later it IS a window artefact.** 93% of pages have been quiet for
at least 250ms while the shipped window reports all of them, because that window
still contains their initial render. The discriminator is the AGE, and #102 put
it in the headline for this reason: at +1s the banner reads *THE DOM CHANGED
916ms AGO*, which is accurate and tells a reader what they need.

**So the complaint is explained with nothing being wrong.** Agents read at the
one moment every page is mutating. They are not seeing a broken signal; they
are seeing a correct signal at the only time they ever look.

## The two candidate changes, both already priced, neither taken

**Narrow the window.** Already measured and rejected: #70's R23 puts 1000ms at
**50.7% false-quiet in a clamped tab**, and a clamped tab is this project's
normal condition — the agent's tab is hidden by design (#12), so Chrome
throttles its timers. A false quiet is the worst direction this probe can fail
in (#77's structural root).

**Read later.** The real lever is not the banner, it is WHEN the batch reads.
`await_navigation` settles on DOMContentLoaded and #51 chose that deliberately,
because waiting for `complete` waits on subresources — the trigger #43 deleted
for firing on six settled pages. Waiting for mutation QUIESCENCE instead is a
third option nobody has measured: this data puts its cost at roughly a second of
wall clock per navigation (median 916ms to quiet), against a ~3.6s model turn
(#38). **Not shipped**, because only the cost half is measured. The benefit half
— does reading a settled page reduce re-reads, and therefore turns — needs the
#41/#44 both-halves treatment, and the arithmetic cuts both ways: #38's own
finding is that turns dominate wall clock, so trading a second of wall clock for
a saved turn is plausibly positive and is not established.

## Limits

- 29 frozen sites, replayed from HAR. #16 names 18 of the corpus as
  non-deterministic on replay; this measures a rate rather than a per-site
  value, so a site drifting moves the denominator by at most 1/29.
- It measures the STRONG tier only. The TEXT and MINOR tiers (#70, #88) have
  their own firing rates and are not reported here.
- It measures the SIGNAL, not whether an agent that ignored the banner would
  have been wrong. That is a task-outcome question and this probe cannot ask it.
