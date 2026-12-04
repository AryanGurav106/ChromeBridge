# A ChromeBridge arm on ComponentBench: 12 of 12, and two harness defects that inflated our own numbers before they were found


> **RESULT: 12 of 12 pre-registered episodes completed under the benchmark's
> own DOM oracle, median 4 tool calls, 0 budget exhaustions.** It is a PILOT at
> n=12 and §7 lists four reasons it is not comparable with the published
> 83.1% / 48.9%. The run that stopped at 2 of 12 (a weekly rate limit) was
> re-run in full after two harness defects were found and fixed; its artefacts
> are kept as `runs/eval15.pre-*.jsonl`.

**Harness:** `tools/bench_componentbench/` (daemon, CLI, slice, analyse)
**Pre-registration:** `tools/bench_turns/eval15/PREREG.md`, written before any
slice task ran
**Under test:** ComponentBench @ `temp/componentbench/gh`, production build,
served on `localhost:3002`
**Date:** 2026-11-19 (setup), 2026-12-04 (the 12-episode run)
**Predecessor:** `COMPONENTBENCH-VERIFICATION-2026-11.md` (the artefact read,
nothing run) and `docs/OPEN.md` item 11

---

## 1. What was stood up, measured rather than estimated

Item 11 carried estimates. All of them were wrong in the cheap direction.

| | item 11 said | measured |
|---|---|---|
| `node_modules` | 1.5–2.5 GB (estimate) | **759 MB** |
| `npm ci` | — | **3m 45s**, 508 packages, exit 0 |
| `BENCHMARK_BUILD=1 npm run build` | "duration unmeasured" | **68 s** |
| `.next` | — | 1.8 GB |
| `PORT=3002 npm run start` → first 200 | — | **1 s** |
| network at runtime | none | confirmed none |

Node 24.21, npm 11.19, macOS. One deprecation warning (`next@14.2.29` has a
published security advisory) — recorded because it is a real property of the
artefact, and it is why this is served on loopback only.

## 2. The anti-cheat is real, and the one residue is transient and generic

This is the fact the whole arm rests on. `next.config.js` strips `data-testid`
and seven siblings when `NODE_ENV=production`, under a comment calling their
presence *"DOM-based agent cheating"*. CLAUDE.md #23 has our listing presenting
a `data-testid` as an attributed accessible name when nothing else is declared,
so a dev build would hand us `antd-btn-generate-report` on a task called
"generate report" while an AX-tree arm reads nothing of the kind.

**Swept 60 of the 278 subset tasks, seeded:**

| | |
|---|---|
| pages leaking any of the eight stripped attributes | **0** |
| pages that failed to render | **0** |
| pages with a near-empty DOM (which would make their own zero vacuous) | **0** |
| `/api/tasks/<type>` answer-key fields present | **0** (live) |

**And then our own readiness banner contradicted that, which is how the
interesting part was found.** On MUI pages it reported `12 @data-testid`
attribute mutations on a page whose live DOM has zero `[data-testid]`. Observed
directly rather than explained away:

```
accordion-mui-T08   attribute mutations named data-testid : 12
                    ...of which ENDED UP SET              : 0
                    elements INSERTED already carrying one: 12
                    [data-testid] present in steady state : 0
     svg  old='ExpandMoreIcon' -> now=None     (x12)
rating-mui-T08      22 / 0 / 22 / 0            old='StarIcon' -> now=None
accordion-antd-T09   0 /  0 /  0 / 0
```

So MUI's icon components ship their own `data-testid` baked into the published
package (`ExpandMoreIcon`, `StarIcon`); those nodes are inserted carrying it and
the attribute is then removed, leaving a clean steady state. **Two things
follow, and both matter:**

* the strip holds for everything the agent actually reads — reads happen after
  quiescence (§4), and the steady state is 0 on every page checked;
* the residue, if a read ever landed inside the insert window, is MUI's generic
  icon name, not the benchmark's semantic testid. `StarIcon` is not the goal
  text. It is a weak signal, not the cheat the authors were guarding against.

**THE MECHANISM, read out of the source rather than inferred from the counts —
there are TWO anti-cheats, not one, and the second is the one that matters to a
future arm.**

* **Compile time.** `next.config.js` sets `reactRemoveProperties` over eight
  `^data-…$` patterns when `NODE_ENV === 'production'`. It is an SWC transform
  over the app's own JSX, so it reaches only attributes written in this
  repository's source.
* **Runtime.** `app/task/[taskId]/page.tsx:271` installs a `MutationObserver`
  that strips `data-testid`, `data-test-id`, `data-cy`, `data-qa` and any
  `data-test*` from every element already present and from every element
  inserted afterwards.

That second one is why the MUI residue looks the way it does.
`@mui/material/utils/createSvgIcon.js:13` sets ``"data-testid": `${displayName}Icon` ``
from inside the published package at RUNTIME, so the compile-time transform
cannot see it — the attribute arrives on the node, and the observer takes it off
again. 12 inserted carrying it, 0 ending up set, 0 in steady state is exactly
the signature of an observer racing an insertion, which is also why reading
after quiescence (§4) is the right mitigation rather than a convenience.

**And it carries a condition.** The runtime stripper is gated on
`isBenchmarkMode`, which is `?mode=benchmark` in the URL and defaults to
`presentation`. A future arm that navigates without that query parameter loses
the runtime half entirely — MUI's icon testids would then persist in steady
state, and the page would additionally render the task's own goal text. This
harness does pass it (`daemon.py:202`), and anything replacing the harness
must.

**MY FIRST PROBE FOR THIS REPORTED `0 mutations` AND COULD NOT HAVE REPORTED
ANYTHING ELSE.** It observed `document.documentElement`, which can be null at
document_start, so `observe()` threw, and the readback defaulted to `[]` —
"0 mutations" and "the observer never installed" rendered identically. That is
PRINCIPLES 15 inside the probe written to check PRINCIPLES 15's subject. The
corrected probe reports `installed: True` explicitly and counts elements
INSERTED carrying the attribute, which is the case that produces no attribute
record at all.

## 3. The architecture, and the consent decision that chose it

The natural shape is `tools/bench_turns/`: spawn a subagent, let it drive the
chromebridge MCP toolset. **Measured, before building anything else:**

```
navigate ERROR: Permission required: ChromeBridge is not allowed to act on
http://localhost:3002. Ask the user to open the ChromeBridge side panel and
click "Allow" for this site, then retry.  [op=navigate sw=u38cb0+17775s]
```

A subagent inherits this session's MCP server, which is bound to the user's real
Chrome, and that profile has not granted the origin. This is PRINCIPLES 20
working exactly as specified, and the grant is a decision only the user can make
in the side panel — `background.js` never writes `bridge_permissions` and
neither does this harness. `ALLOW_ALL_ORIGINS` was not touched and remains
`false`.

So the arm runs where `run_flows.py` and `audit_frames_live.py` already run: a
throwaway Chrome with the real unpacked extension, a bridge on **8917** (outside
the default 8765–8774 sweep, outside run_flows' 8901 and the frames probe's
8913), and a profile created and destroyed by the run. The agent reaches it
through `cb.py`, a CLI whose verbs are the real tool names with the real
argument names; `tabId` is supplied by the daemon.

**What is preserved:** the observation space and the action space are the real
ones — the same `mcp_server` tool functions, the same extension, the same
listing bytes, the same ops, the same readiness banners.
**What is not:** tool-call ergonomics. JSON schemas, tool descriptions and the
`instructions=` channel (#45) are absent, so an agent that would have been
steered by a docstring is not steered here.

ComponentBench measures the observation space. That is the half this preserves,
and the gap is stated rather than minimised.

## 4. Three harness facts that any future arm will meet

- **The runners are client-rendered** (`next/dynamic`, `ssr:false`), so
  `navigate` returns at DOMContentLoaded and the first read is of an empty
  document. Our readiness banner said so correctly — *"THE DOM CHANGED 0ms AGO
  … 10 network request(s) in flight"* over *"[PAGE APPEARS BLANK]"* — which is
  #15/#70 working. The daemon absorbs a bounded quiescence wait and does not
  charge the agent for it; charging would inflate our call count against
  published arms whose runners wait for the page themselves.
- **My first version of that wait was wrong and the smoke test caught it.** It
  waited for 15 DOM nodes, reported *"rendered after 260ms"*, and `read_page`
  still returned `[PAGE APPEARS BLANK]` while `query_elements` seconds later
  found 132 elements and 27 roles. 15 nodes is the Mantine style shell, not the
  component — a count standing in for an inventory (PRINCIPLES 16), in a harness
  written by someone who had just read that principle. The test is quiescence
  now: two consecutive equal node counts above a floor, which carries no opinion
  about what a control is.
- **`computer` returns a LIST of MCP content objects, not a string.** A bare
  `json.dumps` raised `TypeError: Object of type TextContent is not JSON
  serializable`, turning a click that HAD landed into an error string — the same
  shape #90 found in `Recorder.after`, which discarded the result of every
  `computer` call for the feature's whole life. Handled once in `_as_text`.

## 5. Pages that render NO HTML control are normal here, and that is a result

Two of the first five pages reported zero controls to a tag-based selector.
They were not broken and not slow:

```
accordion-antd-T01   51 nodes  roles: tablist, tab, img   "FAQ Shipping & Returns ..."
slider_single-antd-T01  60 nodes  roles: slider           "Audio Volume 0 10 ... Current: 20"
```

antd renders its Collapse as `role=tablist`/`role=tab` on `<div>`s and its
Slider as `role=slider`. Those are declared ARIA roles, which is exactly what
PRINCIPLES 1 admits — so the collector lists them, and a selector keyed on HTML
tags does not. Worth recording because it is the shape that would make a
tag-based arm silently under-read this benchmark.

## 6. The result: 12 of 12, median 4 calls

`analyse.py` scores from the DAEMON's record, never from an agent's self-report
(#47 found two scorer defects exactly that way), and takes the frozen slice as
the denominator so exploration cannot be counted as results.

```
EPISODES 12 of 12 in the slice

task                               lib      ok  calls denied  wall_s
data_table_sortable-antd-T01       antd     Y       2      0    11.4
search_input-antd-T03              antd     Y       2      0    13.2
radio_group-antd-T05               antd     Y       2      0    20.2
inline_editable_text-antd-T10      antd     Y       4      0    28.3
icon_button-mantine-T10            mantine  Y       4      0    19.7
alpha_slider-mantine-T05           mantine  Y       4      0    74.5
resizable_columns-mantine-T01      mantine  Y       5      1   126.2
inline_editable_text-mantine-T04   mantine  Y       5      0    40.2
alert_dialog_confirm-mui-T04       mui      Y       4      0    18.9
calendar_embedded-mui-T02          mui      Y       4      0    20.7
breadcrumb-mui-T06                 mui      Y       4      0    76.3
rating-mui-T08                     mui      Y       7      0   238.1

M1 success 12/12   (antd 4/4, mantine 4/4, mui 4/4)
M2 calls   median 4.0, range 2-7, total 47
M3 fallback 1 refusal over 12 (a denied screenshot)
M4 falsifier: success is the DOM banner only; 0 episodes exhausted the 20-call cap
tool mix: computer 20, read_page 17, query_elements 5, find 2, fill_form 1,
          form_input 1, search_page 1
```

**WHAT THIS DOES NOT SAY.** 12 episodes is a pilot; the slice was drawn by a
fixed seed to span three libraries and four difficulty levels, and it does that,
but it is not a rate anyone should quote. The oracle is the benchmark's own
success banner, which is cheap for us and is NOT what a published arm pays
(§7.4). And the 20-call cap was never approached, so the budget did not
discriminate.

**THE CALL COUNT COUNTS ROUND TRIPS THE AGENT COULD NOT COLLAPSE, and that is a
harness property rather than a representation one.** `cb.py` is one tool call
per process invocation, so a three-click sequence cannot be batched; an agent
reported that `browser_batch` would have made the calendar task 2 calls instead
of 4. By #38's own argument — that the lever is turns, not tokens — a call count
taken without batching measures something other than what a real session costs.
Every number above should be read as an upper bound on turns.

**TWO HARNESS DEFECTS WERE FOUND BY RUNNING IT AND BOTH INFLATED OUR OWN
NUMBERS**, which is why the earlier partial run is quarantined rather than
merged:

- **The goals were truncated.** `parse_tasks` was a line reader and YAML folds a
  long scalar across lines, so 81 of the 278-task subset (29.1%) lost their tail
  — one episode was handed `... to "M.` and stopped rather than guess a surname,
  which was the right call. It is a real YAML parse now, verified against PyYAML
  at 0 mismatches over 3,822 tasks, and that episode passes in 4 calls.
- **The oracle was asked once, synchronously, and only after an ACT.** A React
  re-render that had not painted read as not-done, so an agent cleared a search
  box on call 2 and spent calls 3, 4 and 5 proving it while the completion
  banner sat in its own output. It is consulted after every call now, with a
  bounded window after an action (#55's shape). That task went 5 calls → 2.

**And the arm's own accounting lost the call that decided an episode.** The
smoke run reported `calls: 4` with three logged and a `success` attributable to
none of them: the counter was incremented before the tool ran and the log entry
written after the oracle, so anything raising in between kept the count and lost
the entry. Reproduced in isolation, then fixed by appending as soon as the tool
returns. A benchmark harness whose log is a sample of its own counter is
PRINCIPLES 16 in the place it costs most.

**The daemon is serial by construction**, not by discipline: it owns one tab, so
a second `start` while an episode is open refuses and names what is open. The
refusal was verified firing on a SLICE task, which is exactly the contamination
it prevents, with `end`-then-`start` as the control.

## 7. Why there is no comparison with the published 83.1% / 48.9%

Four reasons, any one of which is sufficient, listed so nobody assembles the
comparison out of this file later:

1. **n=12, a pilot.** Twelve episodes on a seeded slice is enough to show the
   loop runs across three libraries; it is not a rate, and the 20-call cap was
   never approached, so the budget did not discriminate either. The call column
   also counts round trips the agent could not batch (§6).
2. **Different model, different scaffold.** The published arms are not this
   agent, and §3's CLI shim removes the tool-call ergonomics — JSON schemas,
   tool descriptions, the `instructions=` channel (#45) — that a real session
   has. The observation and action spaces are preserved; the surface the agent
   is steered through is not.
3. **The published numbers' build is unestablished.** The verification paper
   records that no run manifest in the released results carries `NODE_ENV`, and
   the authors strip `data-testid` only in production. If any published arm ran
   against a dev server, its serialized-DOM arm saw the testids ours is
   deliberately denied. **This should be asked of the authors before any
   comparison**, not inferred from the documented evaluation path.
4. **The oracle is cheaper for us than for them.** The verification paper
   measured this: success here is one `query_elements("#cb-success-banner")`,
   while a published arm spends its own calls deciding whether it is done. A
   call-count comparison across that gap is measuring the harness.

What a comparable number would need is in `docs/OPEN.md` item 11 and is
unchanged by this run: the remaining ten slice episodes, and an answer from the
authors on (3).

