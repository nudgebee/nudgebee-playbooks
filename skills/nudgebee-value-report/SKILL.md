---
name: nudgebee-value-report
description: Build an executive impact report that shows what Nudgebee did for an organisation over a period, read directly from the Nudgebee database — alerts handled, noise removed, time to root cause, SOPs found and followed, fixes proposed, engineer hours and money saved, and the further savings available. Use when someone needs numbers for management, a QBR, a renewal, or to show a team what Nudgebee is worth; when asked "how is Nudgebee doing", "how much time did it save us", "average time to find the SOP / analyse / propose a fix", or for a value, ROI or impact report — especially on an on-prem / self-hosted install where the database is reachable.
---

# Nudgebee impact report

You produce a report a manager can put in front of their leadership: what Nudgebee did
for their team in a period, in hours and money, with every number traceable to their own
data. The goal is to show the value clearly and persuasively — and the way to persuade
engineering leaders is numbers that survive scrutiny. One number that turns out to be
inflated costs more credibility than ten honest ones earn, so the rules in section 4 are
not optional.

## 0. Setup — a read-only database connection

`scripts/nbdb` and `scripts/report.py` are in this skill's folder; use their absolute
paths. They need `psql` and `python3` (standard library only).

1. Get a connection to the Nudgebee Postgres database. On an on-prem install it usually
   runs in the cluster; the user can port-forward it themselves, for example
   `kubectl -n <nudgebee namespace> port-forward svc/<postgres service> 5432:5432`.
   A read-only database user is best; ask the user to create one if they can.
2. Ask the user to run this **themselves in a terminal** (it asks for the URL without
   showing it and saves it to `~/.config/nudgebee/db`, readable only by them):
   ```bash
   <skill folder>/scripts/nbdb login
   ```
   `NB_DB_URL` in the environment also works and takes precedence. Never ask for the
   password in chat, never print, log or commit the URL.
3. Check: `<skill folder>/scripts/nbdb check` — prints the Postgres version, `read_only=on`
   and recent alert volume.

Every session `nbdb` opens is read-only (`default_transaction_read_only=on`), in UTC, with
a 120 s statement timeout. Do not write SQL that changes anything, and do not work around
the read-only session.

## 1. Agree the scope

Ask only what you cannot look up:

- **Organisation (tenant).** `report.py tenants` lists tenants with accounts and 30-day
  volume. On an on-prem install there is usually one; use it.
- **Accounts.** Default: all of the tenant's accounts. Narrow with `--accounts` only if the
  audience owns a subset.
- **Period.** Default: the last full 4 weeks. 2–4 weeks reads best; under 7 days the
  numbers are thin. `--to` is exclusive.
- **Time zone** of the team (office hours and daily buckets), e.g. `Asia/Kolkata`.
- **Engineer cost per hour.** Ask for their loaded cost. If they don't give one, use the
  product default ($30/h) and say so in the report — it understates the value.
- **Audience** (CTO, VP Eng, SRE lead) — it changes the narrative, not the numbers.

## 2. Collect, price, render

```bash
S=<a working folder>
<skill>/scripts/report.py collect --tenant <id> --from 2026-11-01 --to 2026-12-01 --tz <zone> --out $S/metrics.json
<skill>/scripts/report.py value $S/metrics.json --assumptions $S/assumptions.json --out $S/value.json
# write $S/narrative.json (section 3), then:
<skill>/scripts/report.py render $S/metrics.json $S/value.json --narrative $S/narrative.json --out $S/report.html
```

- `collect` runs every query in `sql/` and writes one JSON. A section that fails because
  this install's version lacks a table or column is recorded in `_errors` and the rest
  still run; the report says which sections are missing. Takes 1–3 minutes.
- `assumptions.json` holds only what the user gave you, e.g.
  `{"engineer_hourly_rate_usd": 65, "manual_rca_minutes": 30}`. Keys and defaults are in
  `references/value-model.md`.
- After `collect`, **read `metrics.json` and sanity-check it** before writing anything
  (see `references/metrics.md` → "Sanity checks"). Re-run with a different window rather
  than explain away a broken number.

## 3. Write the narrative

`narrative.json` is the only part you write; everything else is computed. Shape:

```json
{
  "headline": "One sentence: the biggest true outcome, with its number.",
  "summary": ["3–5 bullets, each one number + what it means for the team"],
  "highlights": [{"title": "...", "meta": "alert class · priority · time to root cause", "body": "2–3 sentences"}],
  "recommendations": [{"title": "...", "body": "...", "value": "what it is worth, from value.json"}],
  "caveats": ["anything the reader must know to read a number correctly"]
}
```

How to write it — `references/narrative.md` has the full guide and examples:

- **Lead with outcomes in the reader's terms**: hours given back, problems explained before
  anyone looked, nights and weekends covered, alerts nobody had to open. Not features.
- **The report tells the story of an alert**: alert arrives → investigation starts → SOP
  found → root cause ready → fix plan → alert cleared, then how good the answers are,
  week by week, value, noise, coverage around the clock, where it works best, where the
  alerts come from, and how the team uses Nudgebee. If the audience asked specific
  questions, check each is answered by one of those sections and say where in the summary
  — don't add a Q&A table.
- **Highlights**: pick 2–3 from `metrics.examples` — urgent alerts with a clear root cause
  and a concrete fix, found in minutes. Paraphrase the root cause in plain language; keep
  resource names, they make it real. Skip any whose RCA is vague.
- **Recommendations sell the next step with their own numbers**: act on the proposed
  fixes behind approval (the "act gap"), apply the alert-tuning suggestions, add SOPs for
  the top unexplained alert classes, ask engineers to rate investigations. Each one says
  what it is worth, taken from `value.json` "available" lines or `metrics`.
- This customer may use Nudgebee for investigation only, taking no actions through it. Then
  the "available" value is the upsell: show what is already found and waiting, never imply
  it was collected.

## 4. Rules — always

- **Every number comes from `metrics.json` or `value.json`.** Never type a figure you did
  not read there. Round for readability, never upward past the next significant figure.
- **Measured vs modelled is always visible.** Counts and durations are measured. Hours and
  money are modelled from stated per-task minutes; the report prints the basis of each
  line. "Available" value is never added into the "delivered" total.
- **Use the median as "typical"**, and give the average alongside when they asked for an
  average. Name the sample size for any rate; below 20 ratings, quote counts, not a %.
- **Don't hide bad numbers — frame them.** A low helpful-rating, failed investigations or
  unexplained issues go in as context with the fix ("6 ratings so far — ask on-call to
  rate each RCA so accuracy can be quoted next quarter"). Leaving them out is what makes
  the rest of the report unbelievable.
- **No comparisons you cannot back.** Don't claim "X% faster than before Nudgebee" unless
  the data has a before period. The manual baselines are assumptions — say so.
- **Their data stays theirs.** The report contains alert titles and RCA text from their
  systems; it is for them. Don't publish it anywhere they did not ask for, don't paste
  it into other tools, and don't include another customer's data or names.

## 5. Deliver

- Open the HTML and look at it before handing it over (empty sections, overflowing
  labels, a "—" where a number should be). It prints cleanly to PDF from a browser
  (File → Print → Save as PDF) for slides or email.
- Give the user: the file path, the 3–4 headline numbers, the assumptions used, and any
  section that could not be computed on their version.
- If they want slides, a one-page summary or a different period, re-run `value`/`render`
  from the same `metrics.json` — no need to query again.
