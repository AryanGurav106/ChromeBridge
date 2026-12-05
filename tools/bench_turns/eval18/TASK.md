# Task

A local web app is running at http://127.0.0.1:8787 — a small SaaS admin
console. Sign in and then do the work below.

Credentials: `ada@acme.test` / `demo-pass-1234`

## What to do

Create these three projects, exactly as specified:

| name | region | plan |
|---|---|---|
| `atlas-ingest` | `eu-west-1` | Team |
| `beacon-relay` | `ap-south-1` | Enterprise |
| `cinder-queue` | `sa-east-1` | Free |

Then confirm all three appear in the projects table with the right region and
plan.

## What to report back

Report these, and nothing else:

- `CREATED:` the three project names, each with the region and plan the table
  shows for it after you are done
- `LOGIN_CALLS:` how many browser tool calls you spent getting signed in
  (counting everything up to and including the successful submit)
- `TOTAL_CALLS:` how many browser tool calls you made in total
- `NOTES:` anything that cost you a round trip, anything a tool told you that
  turned out to be wrong, and anything about the form that was ambiguous or
  that you had to discover by trial. Be specific and be blunt. If nothing did,
  say so.

## Rules

- Work only against http://127.0.0.1:8787. Do not navigate anywhere else.
- Do not read the app's source code, and do not use curl or any HTTP client.
  Drive it through the browser like a person would.
- Do not use `javascript_tool` or any script-execution tool to read values or
  to set them. Use the ordinary page-reading and page-acting tools.
- If a tool refuses an action, read what it says and act on it; do not retry
  the same call in a loop.
