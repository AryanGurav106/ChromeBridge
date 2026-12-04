# Eval 15 — ComponentBench: the first task-SUCCESS measurement of our own listing

Written 2026-11-19, **before any slice task was run.** The site was built and
verified first (that is setup, not data); the twelve tasks below were selected
by a fixed seed from the benchmark's own committed subset and frozen before the
first episode.

> **OUTCOME: 2 of the 12 episodes below ran.** A weekly model rate limit
> stopped the run, not a finding. The pre-registration is unchanged and is kept
> as written; the two episodes and what they do and do not license are in
> `docs/research/COMPONENTBENCH-ARM-2026-11.md` §6, which treats the frozen
> twelve as the denominator so the pilot cannot be reported as a rate.

## What this is, stated narrowly

`docs/OPEN.md` item 11 is the only measurement debt in this project with no
instrument. Four rulers exist and **all four score PRESENCE**: a rendered
control reaches a row (`lost_identities` 0 across 258 live sites, #105), it can
be found by the name printed on it (0.9996 credited, #106), that name is the one
Chrome computes (0.9766 per-site median, #108), and the human's click target is
in our listing (~95% on Mind2Web, #73/#78). **None asks whether a model SUCCEEDS
at a task using what we give it.** #75 tried and the substrate defeated it.

This measures: **does a Claude agent, given ONLY the ChromeBridge listing and
ChromeBridge actions, complete a ComponentBench task, as judged by the
benchmark's own DOM oracle.**

It is a PILOT. The deliverable is a working loop on a small slice plus a priced
full run — not a published number.

## Why ComponentBench and not Mind2Web

`docs/SUCCESS-RETENTION.md` records three substrate failures, and this fixes all
three by construction: the gold target is not in the page (the predicate is a
literal in a React closure), the step VALUE is in the goal string, and the pages
are live React apps with real CSS, so all eight of the collector's admitting
signals can fire — against Mind2Web, where #79 measured `__abClickBound` at
0/173 and `cursor:pointer` at 0/173.

## The oracle — not ours, and not the agent's word

`#cb-success-banner` present in the DOM. This mirrors
`benchmark/core/task.py::validate()`, which checks that element first and reads
`chat_messages` never. The daemon polls it after every ACTION; oracle polls are
**not** counted as agent calls, because the published harness validates after
every action too and counting ours would inflate us against it.

A task is SUCCESS only if the banner is present. The agent saying it is done is
not evidence and is not recorded as one.

## Production build — verified, not assumed

`next.config.js` strips `data-testid` and seven sibling attributes when
`NODE_ENV=production`, under a comment calling their presence *"DOM-based agent
cheating"*. CLAUDE.md #23 has our listing presenting a `data-testid` as an
attributed accessible name when nothing else is declared — so on a **dev** build
our arm would read `antd-btn-generate-report` for a task called "generate
report" while an AX-tree arm reads nothing, and the number would flatter us for
a reason unrelated to the representation.

Measured before the slice was chosen, on this build:

| | |
|---|---|
| `BENCHMARK_BUILD=1 npm run build` | succeeded, **68s** |
| `node_modules` | **759 MB** (item 11 estimated 1.5–2.5 GB) |
| task pages swept for the eight stripped attributes | **60 of 278, seeded** |
| pages leaking any stripped attribute | **0** |
| pages that failed to render | **0** |
| `/api/tasks/<type>` answer-key fields (`success_trigger`, `negative_cases`, `expected_interaction_path`, `notes`) | **absent**, live |

The sweep is a sample of the subset, not all 278; it is reported as such.

## The toolset is PINNED, and the fallback rate is reported

Item 11 names the confound: our surface has escape hatches the four published
arms do not have, and two are specific —

* `javascript_tool` can `fetch('/api/tasks/<type>')`, which returns
  `setup_description`, a prose description of the scene strictly richer than the
  goal string;
* the success predicate is a literal in a JS chunk, and an agent that can read
  its own page's bundle could in principle find it.

**ALLOWED:** `read_page`, `find`, `query_elements`, `search_page`,
`get_page_text`, `read_interactive_elements`, `computer`, `form_input`,
`fill_form`.
**REFUSED and COUNTED:** `javascript_tool`, `read_network_requests`, `navigate`,
`page_tools`, `call_page_tool`, `save_as_pdf`, `accessible_names`.

Every refusal is counted per episode and reported as the **fallback rate**
beside every number. A high fallback rate does not invalidate a success; it
means the agent wanted a channel the published arms do not have, and the reader
must know that.

## The slice — 12 tasks, seed 1511, frozen before the first episode

Derived by `tools/bench_componentbench/slice.py` from
`site/src/recording-subset-278.json` (the benchmark's own seeded, stratified
278, the set its human traces were recorded against). Stratified by
(library × difficulty bucket), then topped up round-robin by library.

    data_table_sortable-antd-T01      antd     easy  L0  structured_data
    search_input-antd-T03             antd     easy  L0  text_entry
    radio_group-antd-T05              antd     mid   L1  discrete_choice
    inline_editable_text-antd-T10     antd     hard  L3  text_entry
    resizable_columns-mantine-T01     mantine  easy  L0  dragdrop_workspace
    alpha_slider-mantine-T05          mantine  mid   L1  continuous_precision
    inline_editable_text-mantine-T04  mantine  mid   L1  text_entry
    icon_button-mantine-T10           mantine  hard  L2  command_navigation
    calendar_embedded-mui-T02         mui      easy  L0  datetime
    alert_dialog_confirm-mui-T04      mui      mid   L1  overlays_transient
    breadcrumb-mui-T06                mui      mid   L2  command_navigation
    rating-mui-T08                    mui      hard  L2  discrete_choice

Four per library, all three difficulty buckets, tiers L0–L3, eight families.

## Metrics, fixed now

- **M1 (primary): success rate** against the DOM oracle, n=12.
- **M2: tool calls per episode**, allowed calls only, cap 20 (the published
  `max_steps`).
- **M3: fallback rate** — refused escape-hatch reaches per episode.
- **M4 (falsifier): any episode where the agent reports success and the banner
  is absent.** That would mean the harness is reading the agent, not the DOM,
  and would void M1.
- **M5: wall clock per episode**, reported but NOT compared — #35/#41 measured a
  ~47s/task drift floor, and n=12 is far inside it.

## What this will NOT license, written before the data

- **No comparison with the published 83.1% / 48.9%.** Those are GPT-5 mini on
  278 tasks through BrowserGym/browser-use; this is Claude on 12 tasks through a
  different harness. Different model, different n, different scaffold. Any
  side-by-side would be measuring three things at once. The verification paper
  also records that no released run manifest states `NODE_ENV`, so it is not
  even known whether the published arms ran against a production build.
- **No claim about the open web.** Every page is one component in a card,
  authored to one convention, in English, with no ads, consent walls,
  cross-origin frames, logins or legacy markup. `lost_identities = 0` across 260
  live sites (#85) is a claim about the web; this is a claim about component
  libraries. PRINCIPLES 9.
- **Nothing about turn efficiency.** The tasks are single-component, so
  `browser_batch` (#38's whole lever) and scoped reads have almost nothing to
  do. This is close to a worst case for our turn argument and a best case for
  our per-observation argument.
- **n=12 supports no statistic.** No p-value will be computed. A sign test at
  n=12 is not the point; the point is whether the loop runs and what it costs.

## The fidelity caveat, stated because it is the weakest joint

A subagent inherits this session's MCP server, which is bound to the user's real
Chrome — and that profile has **not** granted `http://localhost:3002`. Measured:

    navigate ERROR: Permission required: ChromeBridge is not allowed to act on
    http://localhost:3002.  [op=navigate sw=u38cb0+17775s]

That is PRINCIPLES 20 working, and granting it is a consent decision only the
user can make in the side panel. So the arm runs in a throwaway profile
(`tools/run_flows.py`'s launch path, bridge on 8917) and the agent reaches it
through a CLI rather than through MCP tool calls.

**What is preserved:** the observation space and the action space are the real
ones — the same `mcp_server` tool functions, the same extension, the same
listing bytes, the same ops.
**What is not:** tool-call ergonomics — JSON schemas, tool descriptions, and the
`instructions=` channel (#45) — are absent. An agent that would have been
steered by a docstring is not steered here.

ComponentBench measures the observation space, which is the half this preserves.
The higher-fidelity version needs one thing: the user granting
`http://localhost:3002` in the side panel.

## Known harness facts that must travel

- **The runners are client-rendered** (`next/dynamic`, `ssr:false`), so
  `navigate` returns before the component exists. The daemon absorbs a bounded
  quiescence wait and does not charge the agent for it. Without that the first
  `read_page` of every episode reads an empty document — our readiness banner
  says so correctly, but it would cost a call that is a harness artefact.
- **67 of 4,022 runner files regenerate content at mount** (`Math.random()`,
  `Date.now()`). The oracle is deterministic; the DOM TEXT is not byte-stable.
  Success scoring is unaffected; any token or exact-match measurement taken here
  must exclude them or report a floor.
- **Per-episode isolation** is a fresh tab per task in one browser, not a fresh
  browser. Tasks are independent single pages, so cross-task state is not
  expected — but it is not proven, and a task that fails should be re-run alone
  before being believed.

## Procedure

1. Production build; strip verified; server on `localhost:3002`. (done)
2. Daemon up; slice frozen; this file written. (done)
3. One independent Claude Code subagent per task, told the goal and the CLI, and
   **not** told that any comparison exists or what the expected answer is.
4. Scored from `temp/componentbench/runs/*.jsonl` — the daemon's own record —
   not from any agent's self-report. #47 found two scorer defects that way.
