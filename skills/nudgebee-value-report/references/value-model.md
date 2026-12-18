# Value model

Hours and money are **modelled**: a measured count × the engineer minutes that task takes
by hand. The per-task minutes are assumptions — replace them with the customer's own
whenever they can give them; the report prints every basis.

| Key (`assumptions.json`) | Default | Why this default |
|---|---|---|
| `engineer_hourly_rate_usd` | 30 | The product's own default. Most teams' loaded cost is higher — ask. |
| `manual_rca_minutes` | 25 | The product's own default for one engineer investigating one alert. Industry surveys usually put it higher. |
| `triage_minutes_per_alert` | 5 | Open an alert, recognise it as noise, close it. |
| `duplicate_minutes` | 1 | Glance at a repeat notification of an issue already known. Kept low on purpose: many alert tools already group repeats. |
| `fix_research_minutes` | 15 | Work out and check the fix commands once the cause is known. |
| `annualize` | true | Show a yearly figure at the period's pace (labelled as such). |

## Delivered (already happened)

- **Investigations** = completed × `manual_rca_minutes` − agent run time. The same formula
  as the Analytics tab's "Engineer time saved", so the two agree.
- **Triage avoided** = duplicates × `duplicate_minutes` + suppressed × `triage_minutes_per_alert`.
- **Fix research** = investigations that came with a fix plan × `fix_research_minutes`.

## Available (found, needs a decision)

- **Alert tuning** = firings the suggested thresholds would have avoided × triage minutes. Repeats,
  suppressed alerts and rules whose suggestion was already applied are left out.
- **Self-clearing alerts** = alerts that cleared within 5 min with nobody acting × triage
  minutes — candidates for auto-close / suppression rules. Repeats, suppressed alerts,
  investigated alerts and alerts from a tunable rule are excluded, so no alert is counted twice.
- **Act gap** (shown as time, not money): root cause ready → alert cleared at the source.
  Part of it is alerts that clear on their own, so never claim acting would remove all of
  it, and don't put a dollar figure on it unless the customer gives a cost of downtime per hour.

## ROI

`roi_multiple` = value of investigations + fix research ÷ the AI cost of those investigations.
Triage value is left out because the AI cost of background triage is not in the denominator.

## A section that failed

If a section a value line needs is in `_errors`, that line is shown as not available and the
total leaves it out, with a warning under the headline. Never fill it in by hand.

## What is not counted (say so if asked)

On-call sleep and context-switch cost, downtime cost, faster onboarding, knowledge
captured in SOPs. They are real but not measurable from this data; mention them as
qualitative upside, never as numbers.
