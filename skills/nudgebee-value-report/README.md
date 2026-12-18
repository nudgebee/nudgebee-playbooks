# Nudgebee impact report

Builds a report of what Nudgebee did for your team over a period: alerts handled and noise
removed, time to root cause, SOPs found and followed, fixes proposed, and the engineer hours
and cost saved. It reads your own Nudgebee database through a user that can only read, and
writes a PDF and an HTML file on your machine. Nothing is sent to Nudgebee.

## You need

- `psql`, `python3` (3.9 or newer), and Chrome, Chromium, Edge or Brave for the PDF
- `kubectl` access to the Nudgebee namespace, with permission to read Secrets there
  (or a database user created by your DBA, see "Without Kubernetes access")

## 1. Connect (once)

Run this in your own terminal:

```bash
scripts/nbdb connect -n <nudgebee namespace> [--context <kube context>]
scripts/nbdb check        # shows user=nudgebee_report, read_only=on
```

`connect` reads the database admin URL from the install's Kubernetes Secret and, after you
confirm, creates a database user `nudgebee_report`. That user can only read the columns the
report needs: no credentials, chat history, prompts or tool outputs. It is read-only and
limited to 3 connections and 60 s per query. Only that user's login is saved, in
`~/.config/nudgebee/db` (readable only by you). The admin password is never saved. A
database inside the cluster is reached through a background port-forward.

**Without Kubernetes access**, or a database outside the cluster: `scripts/nbdb readonly-role`
prints the SQL for your DBA (replace the password first), then `scripts/nbdb login` saves
that user's connection.

## 2a. Make the report with Claude Code

Copy this folder to `~/.claude/skills/nudgebee-value-report/`, start Claude Code and ask, for example:

> Make a Nudgebee impact report for the last 4 weeks for our management review.
> Our engineers cost $70 an hour. Time zone Asia/Kolkata.

Claude collects the numbers, writes the summary and recommendations, and hands you the PDF
and HTML. By default it sees only numbers and short names (alert types, alert titles,
service names). It asks before including real RCA text as examples.

## 2b. Or make it without AI

```bash
cd scripts
./report.py tenants                                   # your tenant id
./report.py collect --tenant <id> --from 2026-11-17 --to 2026-12-15 --tz Asia/Kolkata --out metrics.json
echo '{"engineer_hourly_rate_usd": 70}' > assumptions.json
./report.py value metrics.json --assumptions assumptions.json --out value.json
./report.py render metrics.json value.json --out report.html
./report.py pdf report.html --out report.pdf
```

Same numbers, charts and value table; the written summary, highlights and recommendations
are left out. `--to` is exclusive, and a report covers at most 92 days. Assumptions you can
set are listed in `references/value-model.md`.

## 3. Clean up

```bash
scripts/nbdb logout       # stops the port-forward, deletes the saved login
```

To remove the database user as well, a DBA runs:
`DROP OWNED BY nudgebee_report; DROP ROLE nudgebee_report;`

## Good to know

- Money figures are estimates: measured counts × stated minutes per task × your engineer rate.
  Every assumption is printed in the report.
- On older Nudgebee versions a few sections are skipped or approximate; the report says which.
- "The port-forward has stopped" (after laptop sleep or a pod restart): run `nbdb connect` again.
