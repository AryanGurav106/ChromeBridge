# Post 024 — A documentation sidebar printed 23 links as the same destination

Status: DRAFT, not posted. Figures from CLAUDE.md #125,
`tools/audit_brief_href_collisions.py`, and the live verification in that entry.

Register: plain. No em-dashes, no bold headers in the body, contractions.

**Claims this post is NOT allowed to make.**

- It must not say we fixed link collisions. We fixed the fragment half. The
  query half is measured and deliberately left, and the post has to say so.
- It must not quote the seven worst sites as the cost. The corpus median is zero
  and I nearly made that mistake myself.
- It must not imply agents were blocked. The link text usually still tells them
  apart. What was lost is a second way to tell, and the recorder's use of it.
- It must not present +6.09% as typical. It is the worst case, on the page where
  the fix recovers 21 links.

---

Two agents told me, independently, on the same page: every sort header and every
pager link in a table printed the same destination.

The cause was easy to find. We shorten long URLs by keeping the first query
parameter and cutting the rest. So `?q=&sort=amount&dir=desc&page=1` prints as
`/invoices?q=&…`. It keeps the empty parameter and hides the three that say what
the link does.

Fine. Except when I measured it, the thing they'd reported turned out to be the
smaller half.

Across 40 sites, 194 links print a destination that some other link also prints
while the real targets differ. **119 of those, 61%, are nothing to do with query
strings.** They're dropped fragments.

We drop a `#hash` longer than 16 characters. On a documentation page that is the
entire identity of every link in the sidebar. flatpickr collapses 23 links into
one printed destination. Angular Material, 18. MUI and HeadlessUI, 14 each.

Sixteen is a number somebody chose. That's the actual bug.

The replacement isn't a bigger number. It's a question about the page's own
links: among the links that printed the same thing, does the dropped fragment
take more than one value? If it does, it's what tells them apart and it goes
back. If it doesn't, dropping it was right. No threshold, and it removes one.

Both halves, 39 sites, both versions measured on the same page load so drift
can't line up with the arm:

- distinct printed destinations: 3,619 to **3,721**
- listing cost: **median +0.000%**, mean +0.592%, worst +6.09%
- **25 of 39 sites pay nothing at all**

The worst case is flatpickr, and that's the page where it recovers 21 links. The
pattern we like: free where the page declares nothing, costs most exactly where
it's worth most.

There's a second thing it bought that I'd asserted before measuring. Our
record-and-replay feature stores a link's destination as a backup way to find it
again, but only when that destination is unique when recorded. A collapsed
sidebar gets none. Measured against the real code: three sidebar links record 0
of 3 backups before, 3 of 3 after, and two links that genuinely share a
destination still record 0.

I nearly reported the wrong cost. My first comparison ran the seven sites I'd
picked off the collision list, and read +1.66% to +6.09%. Those are the worst
cases by construction. The corpus median is zero. Picking the sites where your
fix fires and reporting that as the cost is a mistake I've caught other people
making and made anyway.

The query half I measured and left. There the thing that tells links apart is
often one 60-character parameter, so keeping it is a real trade rather than a
free fact. Written down with its number rather than guessed at.

One more, because it caught me twice in an hour. If you build a test page with
`set_content`, the document is on `about:blank`, and resolving a relative URL
against `about:blank` throws. Our shortener catches that and returns the string
unchanged. So the fixture tests a shortener that never ran. Both my probe's
self-test and my first fixture failed for exactly that, and both now serve the
page over http and say why in a comment.
