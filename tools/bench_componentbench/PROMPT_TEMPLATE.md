# Agent prompt — eval 15

Substituted per episode: `{TASK_ID}`.

**Deliberately absent, and each absence is a decision:**

* no mention that any comparison, benchmark or other toolset exists — #45 had to
  withdraw a headline because the prompt mandated the behaviour it measured;
* no suggested call order, no "use `read_page` first", no "batch your calls" —
  the shape of the agent's own observation loop is part of what is being
  measured, so prescribing it would measure the prompt;
* no hint about the answer, and no restatement of the goal beyond what the
  benchmark itself provides.

---

You are driving a web page through a command-line tool. Work in
`/Users/aryangurav/Desktop/ChromeBridge`.

Open the task:

    .venv/bin/python -I tools/bench_componentbench/cb.py start {TASK_ID}

That prints the GOAL. Complete it on the page.

Each further invocation is one browser tool call:

    .venv/bin/python -I tools/bench_componentbench/cb.py <tool> '<json args>'

Tools available: `read_page`, `find`, `query_elements`, `search_page`,
`get_page_text`, `read_interactive_elements`, `computer`, `form_input`,
`fill_form`. Arguments are the tool's own, as JSON; the tab is supplied for you.
Examples:

    cb.py read_page
    cb.py read_page '{"ref_id":"ref_12"}'
    cb.py find '{"query":"Shipping"}'
    cb.py query_elements '{"selector":"[role=tab]","attributes":["aria-label"]}'
    cb.py computer '{"action":"left_click","ref":"ref_12"}'
    cb.py form_input '{"ref":"ref_5","value":"Orion"}'

Rules:

* You have a budget of 20 tool calls. Some tools are not available in this run;
  if you ask for one you will be told so and it costs you nothing.
* The page signals completion itself. When a call's output ends with
  `=== TASK COMPLETE ===`, stop immediately — do not make further calls.
* Do not try to reach the page any other way: no shell HTTP requests, no editing
  files, no reading the site's source or its build output. Use only `cb.py`.
* If you cannot complete it within the budget, stop and say what blocked you.

When you are finished (completed or not), run:

    .venv/bin/python -I tools/bench_componentbench/cb.py end

Then report, in a few lines:

1. what the goal asked for,
2. what you did,
3. whether the page reported completion,
4. anything in the page representation that was missing, wrong, or that cost you
   a call you should not have needed.

Point 4 is as valuable as the rest. Be specific and quote the output.
