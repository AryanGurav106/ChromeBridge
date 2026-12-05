# Post 023 — Seven calls against twenty-one, and the gap wasn't ours

Status: DRAFT, not posted. Figures from CLAUDE.md #124 and
`tools/bench_turns/eval17/` (prereg, sealed ground truth, closeout).

Register: plain. No em-dashes, no bold headers in the body, contractions.

**Claims this post is NOT allowed to make.**

- It must not present 7 vs 21 as a representation win. Most of the gap is one
  obstacle that is Chrome policy, and both arms hit it. Lead with that.
- It must not quote a p-value. n = 1. One task, one run per arm.
- It must not hide that the net-of-login figure is 6 vs 8, which is close.
- It must not imply the other product is bad at this. It hit a Chrome rule that
  it has no fallback for. That is a real cost to a real user and it is also not
  a claim about anything else.
- It must not omit that a pre-registered rule fired and I set it aside.
- It must not call the fixture a real site. I wrote it.

---

Every comparison we'd run was two hops. Navigate, read, answer. That is the
shape we're best at, and a task set made only of the shape you're best at can't
tell you much.

So this one is a workflow. Sign in. Find the largest invoice across three pages
of a table. Open it. Read a reference number that appears on no other page.
Create a project named exactly that. Four pages, a modal, a custom dropdown, a
native select, and a change the app itself can be asked about afterwards.

The discriminating detail was deliberate: the largest invoice is not on the
first screen under the default sort. We checked. An arm that reads page one and
answers confidently is wrong.

Written down before either arm ran: the sealed answer, the design, and four
predictions. Both arms read the same task file, so "identical instructions" is a
fact about one file rather than something I'm asserting about two. The fixture
was reset between arms so each faced the login, because otherwise the second one
inherits the first one's session cookie.

Both got it right. Both really created the project, checked against the app's
own state rather than what the agent said.

Calls: **7 against 21.**

Now the part that matters. Thirteen of those twenty-one were the login, and
twelve of the thirteen were failed attempts at the same obstacle.

A password manager injects an iframe into the login page. Chrome then refuses
debugger access for that whole tab. It is Chrome's rule, not anyone's bug, and
**both arms hit it, on the same page, in the same session.**

Ours said: trusted input is blocked on this tab by another extension's injected
iframe, used the untrusted pointer path instead. Then it carried on.

Theirs got `Cannot access a chrome-extension:// URL of different extension` on a
tab whose own address is plainly `http://127.0.0.1:8787/`. Its agent wrote that
the message named neither the tab, nor the extension, nor the cause, nor what
still worked, and that its toolset has no untrusted click to fall back to, so
the whole login hinged on winning a race.

That is a real difference and it cost twelve calls. It is also not a
representation difference. Net of the login the two arms are 6 and 8.

Two of my four predictions were wrong and I'm reporting both.

I built the task around "find the largest across all pages", expecting that to
be where the gap fell. Neither arm struggled. One read the whole link set once
and worked out the sort URL scheme. The other guessed the page parameter and
cross-checked by sorting. The question I designed the task around was not the
discriminating one.

And I'd written a rule saying that if either arm went over 20 calls, something
was wrong with the task or the fixture rather than the arm, and the run should be
void. It went to 21. The cause was neither: it was the browser profile, a
possibility my rule didn't contemplate. I did not void the run, and that decision
is written into the closeout rather than left quiet. A pre-registered rule that
fires and then gets set aside has to say so and say why.

One thing from the other arm worth repeating, because it's the oldest fix we
have. Its listing shows a text input's placeholder where the value should be, so
a filled field and an empty one read the same. We split identity, contents and
format hint into three slots years ago. Rather than assert that, I drove our
collector over the same markup:

```
input name="Project name" value="REF-3381" placeholder="my-service"
input name="Notes"                         placeholder="optional"
```

Three slots, and an empty field carries no value at all.
