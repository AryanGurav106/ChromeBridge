# Post 020 — Twelve of twelve, and the three things it found on the way

Status: DRAFT, not posted. Every figure is from CLAUDE.md #120 and
`docs/research/COMPONENTBENCH-ARM-2026-11.md`, or from the commits those cite.

Register: plain. No em-dashes, no bold headers in the body, contractions, short
sentences mixed with long.

**Claims this post is NOT allowed to make.**

- It must not present 12/12 as a benchmark result or compare it to
  ComponentBench's published 83.1%/48.9%. It is a pilot at n=12 and the paper
  gives four separate reasons the comparison is unavailable, one of which is a
  question nobody has asked the benchmark's authors.
- It must not say the call count is a turn count. The shim runs one tool call
  per process, so it counts round trips the agent could not batch. An agent said
  so unprompted. Upper bound, and say so.
- It must not imply the four presence numbers are weak. They are the strongest
  thing this project has. The point is narrower: they answer a different
  question, and they were all green through every defect below.
- It must not say the representation is now correct or finished. Four measured
  declarations are still unshipped and two of them are the strongest findings
  of the run.
- It must not claim the fixes are verified in a real user's browser. They are
  verified in a throwaway profile and in fixtures.
- It must not quote the aria-sort prevalence as 39 of 106. That was my own grep
  counting JavaScript bundles. The rendered count is zero.

**Ordering note.** This is a capability post with three admissions inside it.
It can sit next to 019 only if 019 goes second.

---

## A. The short one

For about a year I have been measuring whether our page representation keeps
things. Does a control that renders end up with a row. Can you find it again by
the name we printed. Is that name the one Chrome computes. Does the element a
human clicked appear in our listing.

Four numbers, all good, all answering the same question: did it survive.

None of them asks whether a model then gets the job done.

So I pointed it at ComponentBench, which has 2,910 generated React apps and a
real programmatic oracle rather than a model judging a screenshot, and ran a
pre-registered slice of twelve. Twelve of twelve, median four tool calls,
nothing hit the twenty-call budget.

That is a pilot, not a score. What it was actually worth is that every single
defect it found was invisible to all four of those numbers.

## B. The long one

### The instrument

ComponentBench ships its tasks as Next.js apps and strips the test attributes in
a production build, under a comment in its own config calling their presence
"DOM-based agent cheating". That matters to us specifically, because our listing
presents a data-testid as an accessible name when nothing else is declared. On a
dev build we would read `antd-btn-generate-report` on a button whose goal is
"generate report", and the number would flatter us for a reason that has nothing
to do with the representation.

So: production build, and I checked the strip rather than trusting it. Sixty
pages, zero leaks.

Then the interesting part. Our own readiness banner contradicted that sweep. It
reported twelve `data-testid` attribute mutations on a page whose live DOM has
zero of them. Reading the source rather than explaining it away: there are two
anti-cheats, not one. A compile-time transform over the app's own JSX, which
cannot see an attribute a published package sets at runtime, and a
MutationObserver that strips them off anything inserted. MUI's icon components
set their own testid from inside the library, so they arrive carrying it and the
observer takes it off again. Twelve inserted, zero ending up set, zero in steady
state.

That second one is gated on a query parameter. Anything that replaces this
harness has to pass it, or the icon testids persist and the page renders the
task's own goal text. Worth knowing before someone reuses this.

### Two defects in my own harness, both inflating my own numbers

The run had stopped at two of twelve weeks earlier, on a rate limit. Restarting
it found things.

The goals were being truncated. An agent was told to edit a cell "to “M." The
instruction stopped mid-string. It refused to guess a surname, on the grounds
that a lucky hit would have written a false success into the benchmark row. That
was the right call and the cause was mine: I had a hand-rolled YAML reader,
justified in its own docstring as safe because the files are machine generated.
True while it only counted fields. False the moment it started handing an agent
its instruction.

Checked against a real YAML parser over the whole checkout, three things broke
it. Folded scalars lost their tail, which is 81 of the 278-task subset, 29
percent. Quoted scalars kept a trailing quote, 438 of 3,822. And block scalars
were flattened to one line, those being the tasks that say "enter this Python
exactly, including indentation", where the whitespace is the answer. The test I
wrote for it plants all three; the block case arrives as the literal string
`|-`, the YAML indicator itself, which would have been the agent's entire
instruction.

The second one: my success oracle was asked once, right after an action. A React
re-render that had not painted yet read as not-done, and nothing ever said
otherwise, because an observation did not consult the oracle at all. So an agent
cleared a search box on call two, the page rendered its completion banner, and
calls three, four and five carried that banner's text back to it while the
status still said false. Three of five calls spent proving what call two had
done. On my own headline metric.

Both fixed, both verified on the exact episodes that exhibited them. That task
went five calls to two.

And the harness lost the call that decided an episode. Counter incremented
before the tool ran, log entry written after the oracle, so anything raising in
between kept the count and dropped the entry. A benchmark harness whose log is a
sample of its own counter.

### Three silent wrong answers in the product

These are the ones I care about, because the suite was green through all of
them and so were the four presence numbers.

An agent clicked a sortable column header. The table sorted. The benchmark's own
oracle fired. And our guard said, in the same output, that the click was
delivered and the page did not react.

The guard reads six ARIA attributes and aria-sort is not one of them. The other
signals it has are blind here by construction: the URL does not move, sorting
reorders rows so the element count is unchanged, and the text signal is a
length, which a permutation leaves identical. On a fixture, before and after
come back byte-identical while aria-sort goes from none to ascending.

The cost runs the wrong way, which is why it matters. A false negative invites a
retry, and a second click on a sort toggle cycles ascending to descending and
undoes a correct answer.

Second. A row read `near="Format: TEAM-###"` beside `help="Format: TEAM-####"`.
Two fields on one row, same text on screen, one character apart, and the wrong
one carries no marker. An agent reading the format rule off the first types a
three-digit code against a four-digit pattern.

The cause was a regex stripping a trailing hash, for the permalink anchor that
documentation generators append to headings. The thing is, we had already solved
that. The heading path deleted exactly that rule years ago and wrote down why:
a trailing hash is not an unambiguous glyph, it is part of the name in C#, F#,
Issue #. There is a test pinning it. This copy kept the old spelling, three and
a half thousand lines below the correct one. The ablation reproduces both
halves, and the second one is "Working with C" losing its own hash in the path
the heading rule was written about.

Third. The hit-test echo tells you what the renderer found under a coordinate,
and then told you to act on that ref instead. On a slider it named the gradient
overlay. That element carries no slider semantics at all, and acting on it by
ref targets its centre, which is 0.5 where the task needed 0.4. The element that
owns the handler is its parent. So the advice was not merely unhelpful, it
produced a wrong action, and it was wrong for the main reason coordinates exist.

### Two things that went the other way

A test refused one of my fixes and was right.

An agent met one of our notes at eleven lines above a dialog subtree of three
rows, and asked for it to collapse once the modal banner has already named the
open surface. Reasonable. I did it, and two checks failed. They were right:
two of the three causes that note lists need nothing at all from the reader, so
pointing someone at "dismiss the dialog" because one happens to be open is the
exact defect that note exists to prevent, with a softer verb. The honesty is the
list. What was long was the prose. I compressed the prose and kept the list.

And an agent told me that a table row losing its label is unresolvable at twenty
rows. I re-ran it with five rows where every row is editable, and every row is
distinguishable, because a rule we already have drops a hint that distinguishes
nothing and keeps one that does. So I corrected the severity down. What survives
is smaller and real, and a third sighting later made the proper case for it.

### What is still open

Four declarations the page makes and we do not print. The direction a column is
sorted in. Which radio group a radio belongs to, which on two fieldsets with the
same option labels produces two byte-identical rows. The resize and grab cursor
family, which means a page whose entire purpose is a drag handle returns no rows
at all. And a slider value printed with no bounds.

The cost of each is measured. Two of those measurements picked between routes
rather than just pricing one, and that is the part I would keep. For radio
groups, 46 of 48 fieldsets on our corpus turned out to be MUI's border notch,
with legend text, zero controls inside, and aria-hidden set. A rendering trick,
not a group. So the obvious fix reads a rendering trick as a group on two sites
in forty-four, while HTML's own grouping attribute has no decorative use at all.

None of them is shipped yet, because the rule here is that a change needs both
halves measured and I only have one.

---

If there is a thing to take from this, it is not the twelve. It is that four
good numbers measuring survival were all green while a tool was telling an agent
a click had done nothing, after it had sorted the table.
