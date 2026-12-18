-- Day-by-day load and work, in the report's time zone.
WITH z AS (SELECT COALESCE((SELECT name FROM pg_timezone_names WHERE name = :'tz' LIMIT 1), 'UTC') AS name),
ev AS (
  SELECT ((e.created_at AT TIME ZONE 'UTC') AT TIME ZONE (SELECT name FROM z))::date AS d, e.nb_status
  FROM events e
  WHERE e.tenant = :'tenant'::uuid AND (e.cloud_account_id = ANY(:'accounts'::uuid[]) OR (:'include_unscoped'::boolean AND e.cloud_account_id IS NULL))
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.aggregation_key IS DISTINCT FROM 'ConfigurationChange/KubernetesResource/Change'
),
inv AS (
  SELECT ((c.created_at AT TIME ZONE 'UTC') AT TIME ZONE (SELECT name FROM z))::date AS d
  FROM llm_conversations c
  WHERE c.account_id = ANY(:'accounts'::uuid[]) AND c.source = 'Investigation' AND c.status = 'COMPLETED'
    AND c.created_at >= :'from'::timestamp AND c.created_at < :'to'::timestamp
),
days AS (
  SELECT generate_series(((:'from'::timestamp AT TIME ZONE 'UTC') AT TIME ZONE (SELECT name FROM z))::date,
                         ((:'to'::timestamp - interval '1 second') AT TIME ZONE 'UTC' AT TIME ZONE (SELECT name FROM z))::date,
                         interval '1 day')::date AS d
)
SELECT COALESCE(json_agg(json_build_object(
  'day', days.d::text,
  'alerts', (SELECT COUNT(*) FROM ev WHERE ev.d = days.d),
  'duplicates', (SELECT COUNT(*) FROM ev WHERE ev.d = days.d AND ev.nb_status = 'DUPLICATE'),
  'investigations', (SELECT COUNT(*) FROM inv WHERE inv.d = days.d)
) ORDER BY days.d), '[]'::json)
FROM days;
