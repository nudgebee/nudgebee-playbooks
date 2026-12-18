-- Automatic alert investigations (RCA). Same population as the product's Analytics tab:
-- llm_conversations with source 'Investigation', titled with the alert's id, windowed on created_at
-- (never updated_at: cleanup jobs re-stamp it). Durations are capped at 1 h each, as the product does.
-- @include investigations
agent_time AS (
  SELECT COALESCE(SUM(LEAST(EXTRACT(EPOCH FROM (a.updated_at - a.created_at)), 3600)), 0) AS seconds
  FROM llm_conversation_agent a
  WHERE a.conversation_id IN (SELECT id FROM completed)
    AND a.updated_at IS NOT NULL AND a.created_at IS NOT NULL
    AND (a.parent_agent_id IS NULL OR a.parent_agent_id = '00000000-0000-0000-0000-000000000000')
),
first_message AS (
  SELECT DISTINCT ON (m.conversation_id) m.conversation_id, m.id, m.created_at, m.status,
         m.metadata->>'investigation_run_id' AS run_id
  FROM llm_conversation_messages m
  WHERE m.conversation_id IN (SELECT id FROM completed) AND m.message_type = 'generation' AND m.role = 'human'
  ORDER BY m.conversation_id, m.created_at, m.id
),
first_run AS (
  -- Time to investigate: the first run's question to its last stage answer.
  SELECT f.conversation_id, GREATEST(EXTRACT(EPOCH FROM (MAX(m.responded_at) - f.created_at)), 0) AS seconds
  FROM first_message f
  JOIN llm_conversation_messages m
    ON m.conversation_id = f.conversation_id AND m.message_type = 'generation' AND m.role = 'human'
   AND (m.id = f.id OR (f.run_id IS NOT NULL AND m.metadata->>'investigation_run_id' = f.run_id))
  WHERE f.status = 'COMPLETED'
  GROUP BY f.conversation_id, f.created_at
  HAVING bool_and(m.responded_at IS NOT NULL)
),
local_time AS (
  SELECT (created_at AT TIME ZONE 'UTC') AT TIME ZONE
         COALESCE((SELECT name FROM pg_timezone_names WHERE name = :'tz' LIMIT 1), 'UTC') AS t
  FROM completed
),
failure_reasons AS (
  SELECT reason, COUNT(*) AS count FROM (
    SELECT left(split_part(COALESCE(l.response, ''), E'\n', 1), 160) AS reason
    FROM filtered f
    JOIN LATERAL (SELECT m.response FROM llm_conversation_messages m
                  WHERE m.conversation_id = f.id AND m.role = 'human' AND m.message_type = 'generation'
                  ORDER BY m.created_at DESC LIMIT 1) l ON true
    WHERE f.status = 'FAILED') r
  WHERE reason <> '' GROUP BY reason ORDER BY count DESC, reason LIMIT 3
)
SELECT json_build_object(
  'started', (SELECT COUNT(*) FROM filtered),
  'completed', (SELECT COUNT(*) FROM completed),
  'failed', (SELECT COUNT(*) FROM filtered WHERE status = 'FAILED'),
  'interrupted', (SELECT COUNT(*) FROM filtered WHERE status = 'KILLED'),
  'lapsed', (SELECT COUNT(*) FROM filtered WHERE status = 'TERMINATED'),
  'agent_seconds', (SELECT seconds FROM agent_time),
  'investigate_measured', (SELECT COUNT(*) FROM first_run),
  'investigate_median_s', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) FROM first_run),
  'investigate_mean_s', (SELECT avg(LEAST(seconds, 3600)) FROM first_run),
  'investigate_p90_s', (SELECT percentile_cont(0.9) WITHIN GROUP (ORDER BY seconds) FROM first_run),
  'off_hours', (SELECT COUNT(*) FILTER (WHERE EXTRACT(ISODOW FROM t) IN (6, 7) OR EXTRACT(HOUR FROM t) < 9 OR EXTRACT(HOUR FROM t) >= 18) FROM local_time),
  'failure_reasons', (SELECT COALESCE(json_agg(failure_reasons), '[]'::json) FROM failure_reasons)
);
