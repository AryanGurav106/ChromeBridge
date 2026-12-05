# Post 025 — We have 67 measurement probes. Our own docs pointed at five.

Status: DRAFT, not posted. Figures from CLAUDE.md #126, `tools/PROBES.md`,
`tools/gen_probe_index.py`, and check C49.

Register: plain. No em-dashes, no bold headers in the body, contractions.

**Claims this post is NOT allowed to make.**

- It must not say the 43 probes without a self-test are wrong. They are
  undemonstrated, which is a different and smaller claim.
- It must not present the index as a quality improvement to the probes. Nothing
  about any probe changed.
- It must not imply this was anyone's oversight in particular. The index grew
  one probe at a time, which is how every index gets this way.

---

This project measures a lot. Over time that turned into 67 separate measurement
scripts: rulers we compare everything against, benchmarks, and one-question
audits.

Our documentation router pointed at five of them.

That sounds like untidiness. It isn't. The cost is specific, and we've already
paid it once. When somebody is told to measure something, the first thing they
do is look for the probe that already exists. If they can't find it, the cheap
outcome is a duplicate. The expensive one is a duplicate that disagrees.

That happened. A feature shipped on a coverage figure of 43.9%, computed by a
probe using one definition of a record. The code shipped with a different
definition. Measured properly later: 13.1%. Two numbers, one of which described
nothing that ran.

We already had the right pattern for this twice over. Our test suites have a
check that fails when a suite on disk has no row in the docs. Our research
papers have one that fails when a paper isn't routed. Both work by reading the
filesystem instead of a list somebody maintains.

So the index is generated. Each line is the probe's own first docstring line, so
a probe and its index entry can't say different things. And a check regenerates
it in memory and fails when the file on disk differs, naming the first differing
line and both sides. A hand-written index of 67 rows would be stale within a
day. This file has watched its own test counts drift four separate times.

The column that turned out to matter isn't the description.

**24 of 67 probes have a self-test.**

Our own first rule of measurement is that a zero from a detector nobody has seen
fire asserts nothing. If a probe reports "no defects found" and has never been
shown capable of reporting anything else, that result is worth very little. We
enforce that on new probes. We'd never counted the old ones.

So: roughly two thirds of this project's measurement surface produces numbers
that have never been demonstrated capable of coming out differently.

That is not a claim those numbers are wrong. Several of them are our headline
figures and they reproduce. It is a statement about what has been demonstrated
and what hasn't, and it's now one column in one file instead of something you'd
find by opening 67 scripts.

The check was shown firing on a single flipped cell. There's a control alongside
it, because an empty index of an empty directory would otherwise satisfy
"matches the generator" perfectly.

And the block I wrote broke a different check 1,200 lines away on its first run,
by reusing a local variable name that a later check still needed. It failed with
`module '_genprobe' has no attribute '_store_image'`, which names neither the
check nor the collision. The suite caught it immediately. That is the second
time today a thing I added was caught by a check somebody wrote for an unrelated
reason, which is roughly the argument for having them.
