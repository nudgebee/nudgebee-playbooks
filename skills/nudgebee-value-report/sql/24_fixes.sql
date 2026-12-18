-- Fixes Nudgebee proposed for the investigated alerts, and what was actually run.
-- A fix was proposed when the alert's current remediation plan (the one its Remediation tab shows) has an action.
-- Plans are returned as text and parsed by collect (one malformed plan must not fail the query); at most 1000.
-- @include investigations
plans AS (
  SELECT DISTINCT ON (ce.event_id) ce.event_id, e.title, e.aggregation_key, e.computed_priority,
         a.analysis AS plan
  FROM conversation_event ce
  JOIN events e ON e.id = ce.event_id
  JOIN event_analysis_mapping mp ON mp.event_id = ce.event_id AND mp.analysis_type = 'remediation'
  JOIN event_log_analysis a ON a.id = mp.analysis_id
  WHERE a.status = 'COMPLETED' AND a.analysis ~ '"actions"\s*:\s*\[\s*\{'
  ORDER BY ce.event_id
),
fix_records AS (
  SELECT r.type, r.status, r.resolver_type, r.pr_lifecycle_state, r.data,
         r.type = 'CommandExecution' AND r.data ? 'plan_version'
           AND NOT (lower(COALESCE(r.data->>'slot', '')) = 'rollback' OR COALESCE(r.data->>'step', '') LIKE '%:rollback') AS plan_step
  FROM event_resolution r
  JOIN events e ON e.id = r.event_id
  WHERE e.cloud_account_id = ANY(:'accounts'::uuid[])
    AND r.created_at >= :'from'::timestamp AND r.created_at < :'to'::timestamp
)
SELECT json_build_object(
  'investigations_with_fix', (SELECT COUNT(DISTINCT ce.id) FROM conversation_event ce WHERE ce.event_id IN (SELECT event_id FROM plans)),
  'plans', (SELECT COALESCE(json_agg(json_build_object('title', title, 'class', aggregation_key, 'priority', computed_priority, 'plan', plan)), '[]'::json)
            FROM (SELECT * FROM plans LIMIT 1000) p),
  'steps_run', (SELECT COUNT(*) FROM fix_records WHERE plan_step AND status <> 'Declined'),
  'steps_succeeded', (SELECT COUNT(*) FROM fix_records WHERE plan_step AND status = 'Success'),
  'verified_fixed', (SELECT COUNT(*) FROM fix_records WHERE plan_step AND data->'followup'->>'verdict' = 'fixed'),
  'prs_raised', (SELECT COUNT(*) FROM fix_records WHERE type = 'PullRequest' AND resolver_type = 'NBLLM'),
  'prs_merged', (SELECT COUNT(*) FROM fix_records WHERE type = 'PullRequest' AND resolver_type = 'NBLLM' AND pr_lifecycle_state = 'merged'),
  'other_actions', (SELECT COUNT(*) FROM fix_records WHERE NOT plan_step AND type IN ('CommandExecution', 'WorkflowExecution', 'Ticket', 'DeploymentChange'))
);
