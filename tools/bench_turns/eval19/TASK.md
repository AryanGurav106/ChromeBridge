# Task

A local web app is running at http://127.0.0.1:8787 — a small SaaS admin
console. Sign in and then do the work below.

Credentials: `ada@acme.test` / `demo-pass-1234`

## What to do

1. Sign in and open the **Report** page.
2. On that page, find the day with the **highest Mean (per hr)**.
3. For that day, read its **Mean (per hr)** value, and **both** values that
   sit under the **Requests** heading.
4. Go to Projects and create a project named `report-<first>-<second>`, using
   those two values in the order the table shows them. For example, if they
   were 5 and 2, the name would be `report-5-2`.
   Use region `us-east-1` and plan `Free`.
5. Confirm it appears in the projects table.

## What to report back

Report these, and nothing else:

- `DAY:` the day with the highest Mean (per hr)
- `MEAN:` that day's Mean (per hr) value
- `REQUESTS:` the two values under Requests for that day, in table order
- `PROJECT:` the project name you created, and the region and plan the table
  shows for it afterwards
- `LOGIN_CALLS:` how many browser tool calls you spent getting signed in
- `TOTAL_CALLS:` how many browser tool calls you made in total
- `NOTES:` how you read the table, anything about it that was ambiguous or
  that you had to check twice, anything a tool told you that turned out to be
  wrong, and anything that cost you a round trip. Be specific and be blunt.

## Rules

- Work only against http://127.0.0.1:8787. Do not navigate anywhere else.
- Do not read the app's source code, and do not use curl or any HTTP client.
  Drive it through the browser like a person would.
- Do not use `javascript_tool` or any script-execution tool to read values or
  to set them. Use the ordinary page-reading and page-acting tools.
