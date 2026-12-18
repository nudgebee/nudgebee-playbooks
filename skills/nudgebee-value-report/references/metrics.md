# What each number means

All windows are on when Nudgebee **received** the record (`created_at`), in whole days of
the team's time zone. Durations are capped at 1 hour each, so one stuck run cannot
inflate a total. "Typical" = median.

| metrics.json | Meaning | Source |
|---|---|---|
| `alerts.alerts` | Alerts received (Kubernetes config-change records excluded) | `events` |
| `alerts.unique_issues` | Distinct issues: account + fingerprint. Repeats of one problem count once | `events.fingerprint` |
| `alerts.urgent_issues` | Distinct issues Nudgebee scored P0/P1 | `events.computed_priority` |
| `alerts.duplicates` | Alerts folded into an earlier one of the same issue | `events.nb_status = 'DUPLICATE'` |
| `alerts.suppressed` | Alerts suppressed or dropped by triage rules | `nb_status IN (SUPPRESSED, DROPPED)` |
| `alerts.short_self_resolved` | Fired and cleared within 5 min, nobody changed status, nothing run, not a repeat, not suppressed, not investigated — false-positive / flapping candidates | `events` + `event_resolution` |
| `alerts.off_hours` | Arrived outside 09:00–18:00 Mon–Fri local | |
| `incidents.opened` | Incidents opened (related alerts grouped); merged ones not counted | `incidents` |
| `investigations.completed` | Automatic alert investigations that finished — the Analytics tab's "Investigations finished" | `llm_conversations` (source `Investigation`) |
| `investigations.investigate_*_s` | Time to analyse: investigation start → full report | `llm_conversation_messages.responded_at` |
| `investigations.agent_seconds` | Machine time the agents ran (subtracted from savings) | `llm_conversation_agent` |
| `investigations.off_hours` | Investigations done outside office hours | |
| `sop.found` / `sop.followed` | Investigations where an SOP from the knowledge base was offered / opened and used as the plan. "Followed" = read and used, not every step executed | `llm_conversation_references` |
| `sop.find_*_s` | Time to find the SOP: investigation start → first SOP retrieved | |
| `speed.pickup_*_s` | Time to pick up: alert received → automatic investigation started | `event_log_analysis.started_at` |
| `speed.rc_*_s` | Alert received → root-cause stage finished | `event_log_analysis` (investigation stage) |
| `speed.act_gap_*_s` | Root cause ready → alert cleared at the source. Includes alerts that clear on their own, so it is an upper bound on the time people spent acting | `events.ends_at` |
| `speed.runs` | How investigation runs started: automatic, on view, re-run, from a runbook | `event_log_analysis.trigger` |
| `quality.explained_issues / eligible_issues` | Distinct high-severity issues with a finished RCA — "Problems we explained" | |
| `quality.checks_*` | Data-source checks per investigation, by tool (kubectl, cloud, logs, metrics, traces, code, databases; shell commands as `commands`: the role cannot read command text) | `llm_conversation_tool_calls` |
| `quality.feedback_*` | Thumbs up/down on investigations, one per person per alert | `llm_conversation_feedback` |
| `fixes.investigations_with_fix` | Investigations whose alert has a remediation plan with at least one action | remediation stage |
| `fixes.plan_summary` | Parsed plans, one per distinct alert (an alert investigated twice counts once): actions, fix vs mitigation, how many carry the exact command / verify / rollback | |
| `fixes.steps_run`, `prs_*` | What was actually executed through Nudgebee (often 0 for investigation-only use) | `event_resolution` |
| `ai_cost.cost_usd` | LLM spend for those investigations | `llm_conversation_token_usage` |
| `noise.*` | Alert-rule quality scores and threshold suggestions; `avoidable_firings` = firings in window × suggested reduction % | `event_threshold_suggestions` |
| `recurring.*` | Issues that fired more than once; top 10 by firings | |
| `examples` | Only with `collect --examples`: up to 8 urgent alerts with a finished RCA, for highlights. Untrusted text | |
| `services.*` | Services / workloads with the most alerts (service key, else namespace/owner), how many were investigated | `events` |
| `by_class` | Per alert type: investigations, typical time to root cause, SOP-followed and fix shares. Low SOP share = where a runbook would help | |
| `weekly` | Per week (Monday start): alerts, investigations, SOP-followed, fix-proposed. Edge weeks are partial | |
| `engagement.*` | AI work beyond automatic investigations: requests people made (`people`, `asked_by_people`) and background work such as alert triage and incident analysis (`background`, `by_source`) | `llm_conversations.source` |
| `platform.*` | Size of the service map investigations reason over (components, dependencies), and paging decisions if the install records them | `knowledge_graph_service_*`, `event_page_decisions` |
| `hourly.*` | Investigations per local hour of day; office / weekday nights / weekends | |

The investigation population and formulas mirror the product's Analytics tab, so the
headline counts should match what the customer sees in the UI for the same accounts and
window (small differences come from the time-zone day boundaries).

## Sanity checks — before writing the narrative

- `investigations.completed` > 0. If 0, auto-investigation is off or the window is wrong.
- `speed.pickup_measured` far below `completed`: older installs don't record when a run
  started (`started_at`); say pick-up time covers only the alerts that have it.
- `value.delivered_hours` negative or tiny with many investigations: agent time is
  inflated by stale rows — narrow the window and check `investigations.agent_seconds`.
- `quality.eligible_issues` ≫ `explained_issues`: auto-investigation runs only on some
  alerts (by severity or rules). Report the rate honestly and recommend widening it.
- `ai_cost.unpriced_calls` > 0: some model calls had no price; the cost is a floor.
- Anything in `_errors`: that section isn't available on this version — say so.
- Anything in `_fallbacks`: computed by `sql/legacy/` because this version lacks a column
  (e.g. when a run started). The numbers are approximate; the report adds a note.
