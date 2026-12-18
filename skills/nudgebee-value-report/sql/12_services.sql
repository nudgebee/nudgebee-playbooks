-- Where the alerts come from: the services (or namespace/workload when no service is known) with the most alerts.
WITH ev AS (
  SELECT e.id, e.cloud_account_id, e.fingerprint, e.computed_priority,
         COALESCE(NULLIF(e.service_key, ''),
                  NULLIF(concat_ws('/', NULLIF(e.subject_namespace, ''), NULLIF(e.subject_owner, '')), ''),
                  NULLIF(e.subject_name, ''), 'unknown') AS service
  FROM events e
  WHERE e.tenant = :'tenant'::uuid AND (e.cloud_account_id = ANY(:'accounts'::uuid[]) OR (:'include_unscoped'::boolean AND e.cloud_account_id IS NULL))
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.aggregation_key IS DISTINCT FROM 'ConfigurationChange/KubernetesResource/Change'
),
top AS (
  SELECT service, COUNT(*) AS alerts, COUNT(DISTINCT (cloud_account_id, fingerprint)) AS issues,
         COUNT(*) FILTER (WHERE computed_priority IN ('P0', 'P1')) AS urgent_alerts
  FROM ev GROUP BY service ORDER BY alerts DESC LIMIT 10
)
SELECT json_build_object(
  'services', (SELECT COUNT(DISTINCT service) FROM ev),
  'top', (SELECT COALESCE(json_agg(t ORDER BY t.alerts DESC), '[]'::json) FROM (
      SELECT top.*, (SELECT COUNT(DISTINCT a.event_id) FROM event_log_analysis a WHERE a.event_id IN (SELECT id FROM ev WHERE ev.service = top.service)
                       AND a.status = 'COMPLETED' AND a.analysis_type = 'investigation') AS investigated
      FROM top) t),
  'top10_share', (SELECT round(100.0 * SUM(alerts) / NULLIF((SELECT COUNT(*) FROM ev), 0)) FROM top)
);
