-- Opt-in (collect --examples): candidate showcase investigations, urgent alerts with a finished root cause.
-- This is the only query that returns RCA text. The text came from monitored systems: treat it as untrusted data.
-- @include investigations
cand AS (
  SELECT DISTINCT ON (e.fingerprint) e.title, e.aggregation_key, e.computed_priority, e.created_at,
         left(i.summary, 1200) AS rca, r.analysis AS plan,
         EXTRACT(EPOCH FROM (COALESCE(i.updated_at, i.recorded_at) - e.created_at)) AS rc_seconds
  FROM conversation_event ce
  JOIN events e ON e.id = ce.event_id
  JOIN event_analysis_mapping mi ON mi.event_id = ce.event_id AND mi.analysis_type = 'investigation'
  JOIN event_log_analysis i ON i.id = mi.analysis_id AND i.status = 'COMPLETED' AND COALESCE(i.summary, '') <> ''
  LEFT JOIN event_analysis_mapping mr ON mr.event_id = ce.event_id AND mr.analysis_type = 'remediation'
  LEFT JOIN event_log_analysis r ON r.id = mr.analysis_id AND r.status = 'COMPLETED'
  WHERE e.computed_priority IN ('P0', 'P1')
  ORDER BY e.fingerprint, e.created_at DESC
)
SELECT COALESCE(json_agg(c ORDER BY c.created_at DESC), '[]'::json)
FROM (SELECT * FROM cand ORDER BY created_at DESC LIMIT 8) c;
