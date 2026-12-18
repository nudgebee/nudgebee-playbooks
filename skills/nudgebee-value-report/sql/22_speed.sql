-- Speed, from the moment Nudgebee received the alert (events.created_at):
--   pickup      -> its automatic investigation started
--   root cause  -> the root-cause stage of that investigation finished
--   resolved    -> the source cleared the alert (ends_at); the gap after root cause is the time people took to act.
-- A run that predates the alert was reused from an earlier firing of the same issue and is left out (negative).
-- @include investigations
auto_runs AS (
  SELECT ce.event_id, e.created_at AS arrived, e.ends_at,
         MIN(a.started_at) AS started,
         MIN(CASE WHEN i.status = 'COMPLETED' THEN COALESCE(i.updated_at, i.recorded_at) END) AS rc_ready
  FROM conversation_event ce
  JOIN events e ON e.id = ce.event_id
  JOIN event_analysis_mapping mp ON mp.event_id = ce.event_id AND mp.analysis_type = 'log_analysis'
  JOIN event_log_analysis a ON a.id = mp.analysis_id AND a.trigger = 'automatic' AND a.started_at IS NOT NULL
  LEFT JOIN event_analysis_mapping mi ON mi.event_id = ce.event_id AND mi.analysis_type = 'investigation'
  LEFT JOIN event_log_analysis i ON i.id = mi.analysis_id
  GROUP BY ce.event_id, e.created_at, e.ends_at
),
pickup AS (SELECT EXTRACT(EPOCH FROM (started - arrived)) AS s FROM auto_runs WHERE started >= arrived),
rc AS (SELECT EXTRACT(EPOCH FROM (rc_ready - arrived)) AS s FROM auto_runs WHERE rc_ready >= arrived),
act_gap AS (
  SELECT EXTRACT(EPOCH FROM (ends_at - rc_ready)) AS s
  FROM auto_runs WHERE rc_ready >= arrived AND ends_at > rc_ready
),
runs AS (
  SELECT
    COUNT(*) FILTER (WHERE a.trigger = 'automatic') AS automatic,
    COUNT(*) FILTER (WHERE a.trigger = 'on_view') AS on_view,
    COUNT(*) FILTER (WHERE a.trigger = 'rerun') AS rerun,
    COUNT(*) FILTER (WHERE a.trigger = 'runbook') AS runbook,
    COUNT(*) FILTER (WHERE a.trigger = 'notification') AS notification
  FROM event_log_analysis a
  WHERE a.cloud_account_id = ANY(:'accounts'::uuid[])
    AND a.analysis_type = 'log_analysis' AND a.trigger IS NOT NULL
    AND a.started_at >= :'from'::timestamp AND a.started_at < :'to'::timestamp
)
SELECT json_build_object(
  'pickup_measured', (SELECT COUNT(*) FROM pickup),
  'pickup_median_s', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY s) FROM pickup),
  'pickup_mean_s', (SELECT avg(LEAST(s, 3600)) FROM pickup),
  'pickup_p90_s', (SELECT percentile_cont(0.9) WITHIN GROUP (ORDER BY s) FROM pickup),
  'rc_measured', (SELECT COUNT(*) FROM rc),
  'rc_median_s', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY s) FROM rc),
  'rc_mean_s', (SELECT avg(LEAST(s, 3600)) FROM rc),
  'rc_p90_s', (SELECT percentile_cont(0.9) WITHIN GROUP (ORDER BY s) FROM rc),
  'act_gap_measured', (SELECT COUNT(*) FROM act_gap),
  'act_gap_median_s', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY s) FROM act_gap),
  'act_gap_p90_s', (SELECT percentile_cont(0.9) WITHIN GROUP (ORDER BY s) FROM act_gap),
  'runs', (SELECT row_to_json(runs) FROM runs)
);
