# A ChromeBridge arm on ComponentBench: the loop runs, and the measurement it makes is not the one anyone should quote yet


> **STATUS — INCOMPLETE. 2 of a pre-registered 12 episodes ran.** The run was
> cut off by a weekly model rate limit, not by a finding. Everything in §1–§5
> is measured and stands on its own: the site builds and serves, the production
> strip holds over 60 pages, and the harness facts in §4 are the ones any future
> arm will meet. **§6 is the whole of what was scored, and it is n=2.** Nothing
> here is a success rate. Read §7 before putting any number from this file beside
> a published one.

**Harness:** `tools/bench_componentbench/` (daemon, CLI, slice, analyse)
**Pre-registration:** `tools/bench_turns/eval15/PREREG.md`, written before any
slice task ran
**Under test:** ComponentBench @ `temp/componentbench/gh`, production build,
served on `localhost:3002`
**Date:** 2026-11-19
**Predecessor:** `COMPONENTBENCH-VERIFICATION-2026-11.md` (the artefact read,
nothing run) and `docs/OPEN.md` item 11

> **RESULT IN ONE LINE:** the site builds and serves, the production strip is
> real, and a Claude agent driving the ChromeBridge listing alone completes
> ComponentBench tasks under the benchmark's own DOM oracle — but the
> comparison everyone wants is not available, because the highest-fidelity arm
> needs a consent grant only the user can give, and the published numbers are a
> different model on a different scaffold.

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

## 6. What actually ran: 2 of 12, and the denominator is the pre-registered slice

`analyse.py` scores from the DAEMON's record, never from an agent's self-report
(#47 found two scorer defects exactly that way), and it takes the frozen slice
as the denominator so exploration cannot be counted as results:

```
EPISODES 2 of 12 in the slice
NOT RECORDED (10): alert_dialog_confirm-mui-T04, alpha_slider-mantine-T05,
  breadcrumb-mui-T06, calendar_embedded-mui-T02, icon_button-mantine-T10,
  inline_editable_text-antd-T10, inline_editable_text-mantine-T04,
  radio_group-antd-T05, rating-mui-T08, resizable_columns-mantine-T01

task                           lib    ok  calls  wall_s
data_table_sortable-antd-T01   antd   Y      2     13.2
search_input-antd-T03          antd   Y      2     10.2

M1 success 2/2   M2 calls median 2.0   M3 fallback 0   M4 0 budget exhaustions
tool mix: {'read_page': 2, 'computer': 2}
```

Both episodes are `read_page` then one `computer` click on a ref from that
listing, with the DOM success banner as the only arbiter. **That is the loop
working end to end, and it is not a measurement.** Two episodes, one library,
both `easy/L0`; the slice was drawn to span three libraries and four difficulty
levels precisely because two antd easies cannot stand for it.

Three episodes outside the slice exist in the artefacts and are **excluded
rather than silently dropped**: `accordion-antd-T09` (the smoke episode that
proved the oracle fires), and two attempts at `accordion-mui-T08`, both failed.
The second of those is worth reading — the agent's single call was
`query_elements("[data-testid]")`, i.e. it reached for the exact channel §2's
production strip removes, and got nothing. The anti-cheat was tested by an
agent trying it, not only by my sweep.

**A defect in this harness's own accounting, found in the artefacts and fixed.**
The smoke episode reports `calls: 4` with **three** entries in its log, and its
`success: true` is not attributable to any logged call. Cause, reproduced in
isolation rather than inferred: the counter was incremented before the tool ran
and the log entry written *after* `_as_text()` and the oracle, so anything
raising in between kept the count and lost the entry — and the call it lost was
the ACT that decided the episode. A benchmark harness whose log is a sample of
its own counter is PRINCIPLES 16 in the place it costs most. The entry is now
appended as soon as the tool returns and its `success_after` filled in
afterwards, so a raise cannot delete the record of what was tried.

Also quarantined: `runs/slice.stale-9.json`, a 9-task artefact from an earlier
draw that disagreed with the 12 in `slice.txt`/`slice_ids.txt`. Nothing reads
it (`analyse.py` parses the `.txt`), and it is renamed rather than deleted
because it is evidence of what was drawn when.

## 7. Why there is no comparison with the published 83.1% / 48.9%

Four reasons, any one of which is sufficient, listed so nobody assembles the
comparison out of this file later:

1. **n=2 of 12.** There is no rate here to compare with anything.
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

