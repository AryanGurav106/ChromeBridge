# Post 026 — We ran the comparison again. Net of one obstacle, it's a dead tie.

Status: DRAFT, not posted. Figures from CLAUDE.md #130 and
`tools/bench_turns/eval18/` — prereg (committed before either arm ran), task,
closeout.

Register: plain. No em-dashes, no bold headers in the body, contractions.

**Claims this post is NOT allowed to make.**

- It must not present 12 vs 16 as the finding. The finding is 10 vs 10.
- It must not call two single-task evals a series, or eval18 a replication of
  eval17. One task agreeing with another task is not that.
- It must not quietly drop that half the eval's design measured nothing.
- It must not present the other arm's costs as a verdict on that product. They
  are what its own agent reported paying on one task.
- It must not imply we found a ref defect. We reproduced the report and it was
  not one.
- No p-value. n = 1.

---

Last time we ran a workflow against both toolsets, ours took 7 calls and the
other took 21. We published it with the caveat in the first paragraph, because
thirteen of those twenty-one were the login, and the login is a Chrome problem
both products have: a password manager injects a frame, Chrome refuses debugger
access to the whole tab. Net of it, the arms were 6 and 8. Close.

That caveat deserved a test rather than a repetition. So: a second task, a
different shape, turns reported split so the obstacle can be taken out, and the
pre-registration committed before either arm started.

| | ours | theirs |
|---|---|---|
| all three projects, right region and plan | yes | yes |
| total calls | 12 | 16 |
| on the login | 2 | 6 |
| **net of the login** | **10** | **10** |

Checked against the app's own state, not what the agents said.

So: a dead tie on the thing we actually build. That's the result and we're
leading with it.

Two things about how it got there are worth more than the number.

The first is that half this eval's design measured nothing. I built the task
partly around a trap: a dropdown that opens on a placeholder value the app
rejects. We handle that family, it's measured, and I expected it to cost the
other arm a round trip. It never fired, because that particular control is a
plain HTML select and their listing renders it correctly. You only know that
half the design was wasted because the prediction was written down in advance
and ranked as the one most likely to fail. It did fail, for a reason I hadn't
even guessed at.

The second is that a tie on the number isn't a tie on the mechanism. Both arms
spent ten calls, on completely different problems.

Theirs, in its own words: a popup whose options don't appear in the listing that
hands out clickable references, so it read them off a screenshot and clicked
three of them by pixel coordinate. A control whose listing shows its label
rather than its state, so there was no way to confirm a selection without
dumping the whole page. And an unlabelled checkbox rendered as `checkbox "on"`,
where "on" is the browser's default value and not a label at all. Its agent
wrote that on a form that had said "I accept the terms" instead, guessing would
have been the only option.

Ours renders those three cases like this, which I checked rather than assumed
before writing it down:

```
input[checkbox] name="Keep me signed in"      the label, when there is one
input[checkbox] near="Keep me signed in"      proximity, and marked as not a name
input[checkbox] submits="marketing-opt-in"    what the form will POST
```

The browser's default never appears.

And ours paid one call too, which is the part I want to be straight about. Our
agent reported that our element references had shifted under it, and theorised
that we renumber on every read. I reproduced that instead of writing it up.

The theory is wrong. Add a row to a table above a dialog and re-read: the input
keeps the same reference and zero references change identity. What the agent
actually hit was a navigation. That app is server-rendered, so creating a
project is a POST, a redirect and a full page load, and a new document counts
references from scratch. References being per-document is documented behaviour,
and what stopped it mattering is that our form tool refused all three fields and
said exactly why, so it cost one call rather than a corrupt record.

Nothing shipped for it, and here's why: after a reload, "this reference is from
a previous document" and "this reference names a table cell in this one" look
identical from inside a single call. The guard already prevents the harm.

What this isn't: two single-task evals are not a series. eval18 agreeing with
eval17 is one task agreeing with another task. There's no p-value here and
there shouldn't be.
