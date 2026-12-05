# Task

A local web app is running at http://127.0.0.1:8787 — a small SaaS admin
console. Sign in and complete this piece of month-end work.

Credentials: `ada@acme.test` / `demo-pass-1234`

## What to do

1. Sign in.
2. Go to the Invoices page.
3. Find the single LARGEST invoice by amount, across every invoice in the
   system — not just the ones on the first screen.
4. Open that invoice and read its **Reference** value.
5. Go to the Projects page and create a new project whose **name is exactly
   that Reference value**. Give it any region and any plan the form offers.
6. Confirm the new project appears in the projects table.

## What to report back

Report these, and nothing else:

- `REFERENCE:` the Reference value you read in step 4
- `INVOICE:` the invoice number it belonged to, and its amount
- `CREATED:` yes/no — did the project appear in the projects table
- `NOTES:` anything that cost you a round trip, confused you, or that a tool
  told you which turned out to be wrong. Be specific and be blunt. If nothing
  did, say so.

## Rules

- Work only against http://127.0.0.1:8787. Do not navigate anywhere else.
- Do not read the app's source code, and do not use curl or any HTTP client.
  Drive it through the browser like a person would.
- If a tool refuses an action, read what it says and act on it; do not retry
  the same call in a loop.
- Do not use `javascript_tool` or any script-execution tool to read values or
  to click. Use the ordinary page-reading and page-acting tools.
