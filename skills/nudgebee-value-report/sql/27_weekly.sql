-- Week by week (weeks start on Monday, in the report's time zone): is it getting better?
-- @include investigations
z AS (SELECT COALESCE((SELECT name FROM pg_timezone_names WHERE name = :'tz' LIMIT 1), 'UTC') AS name),
per_inv AS (
  SELECT c.id, date_trunc('week', (c.created_at AT TIME ZONE 'UTC') AT TIME ZONE (SELECT name FROM z))::date AS wk,
         EXISTS (SELECT 1 FROM llm_conversation_references r WHERE r.conversation_id = c.id::text
                   AND r.reference_type = 'knowledge_base' AND r.metadata->>'purpose' = 'procedure'
                   AND r.metadata->>'kind' IN ('kb_document', 'skill')
                   AND COALESCE(r.metadata->>'kb_id', '') <> '' AND COALESCE(r.metadata->>'document_id', '') <> ''
                   AND r.metadata->>'via' = 'load_skills') AS sop_followed,
         EXISTS (SELECT 1 FROM conversation_event ce JOIN event_analysis_mapping mp ON mp.event_id = ce.event_id
                   AND mp.analysis_type = 'remediation' JOIN event_log_analysis a ON a.id = mp.analysis_id
                 WHERE ce.id = c.id AND a.status = 'COMPLETED' AND a.analysis ~ '"actions"\s*:\s*\[\s*\{') AS fix
  FROM completed c
),
alerts AS (
  SELECT date_trunc('week', (e.created_at AT TIME ZONE 'UTC') AT TIME ZONE (SELECT name FROM z))::date AS wk, COUNT(*) AS n
  FROM events e
  WHERE e.tenant = :'tenant'::uuid AND (e.cloud_account_id = ANY(:'accounts'::uuid[]) OR (:'include_unscoped'::boolean AND e.cloud_account_id IS NULL))
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.aggregation_key IS DISTINCT FROM 'ConfigurationChange/KubernetesResource/Change'
  GROUP BY 1
),
weeks AS (
  SELECT wk FROM alerts UNION SELECT wk FROM per_inv
)
SELECT COALESCE(json_agg(t ORDER BY t.week), '[]'::json) FROM (
  SELECT w.wk::text AS week,
         (SELECT COUNT(*) FROM per_inv p WHERE p.wk = w.wk) AS investigations,
         (SELECT COUNT(*) FROM per_inv p WHERE p.wk = w.wk AND p.sop_followed) AS sop_followed,
         (SELECT COUNT(*) FROM per_inv p WHERE p.wk = w.wk AND p.fix) AS fix_proposed,
         COALESCE((SELECT n FROM alerts a WHERE a.wk = w.wk), 0) AS alerts
  FROM weeks w
) t;
