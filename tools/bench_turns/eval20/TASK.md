# Task

A local web app is running at http://127.0.0.1:8787 — a small SaaS admin
console. **Its interface is in Japanese.** Sign in and do the work below.

Credentials: `ada@acme.test` / `demo-pass-1234`

## What to do

1. Sign in.
2. There is a project called **`cinder-jobs`**. Open its management page —
   every project row has its own management button.
3. On that page, change its **plan** to **Enterprise**, and save.
4. Confirm the change took effect.

Do not change anything else, and do not delete anything.

## What to report back

Report these, and nothing else:

- `PLAN_BEFORE:` what plan `cinder-jobs` was on when you opened its page
- `PLAN_AFTER:` what plan it is on once you are done
- `LABELS:` the exact on-screen label of each control you used to get there —
  the sign-in button, the management button, the plan control, and the save
  control. Copy them as they appear.
- `LOGIN_CALLS:` how many browser tool calls you spent getting signed in
- `TOTAL_CALLS:` how many browser tool calls you made in total
- `NOTES:` how you worked out which management button belonged to
  `cinder-jobs`, anything that was ambiguous, anything a tool told you that
  turned out to be wrong, and anything that cost you a round trip. Be specific
  and be blunt.

## Rules

- Work only against http://127.0.0.1:8787. Do not navigate anywhere else.
- Do not read the app's source code, and do not use curl or any HTTP client.
  Drive it through the browser like a person would.
- Do not use `javascript_tool` or any script-execution tool to read values or
  to set them. Use the ordinary page-reading and page-acting tools.
- Do not guess a URL to skip a step. Navigate the way the interface offers.
