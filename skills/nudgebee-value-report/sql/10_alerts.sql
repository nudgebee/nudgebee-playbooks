-- Alert load and how Nudgebee condensed it. Windowed on events.created_at (when Nudgebee received the alert).
-- Kubernetes config-change records are not alerts and are left out everywhere, as the product does.
WITH ev AS (
  SELECT e.id, e.cloud_account_id, e.fingerprint, e.aggregation_key, e.computed_priority, e.priority, e.nb_status,
         e.status, e.source, e.starts_at, e.ends_at, e.created_at, e.nb_status_changed_by, e.title
  FROM events e
  WHERE e.tenant = :'tenant'::uuid
    AND (e.cloud_account_id = ANY(:'accounts'::uuid[]) OR (:'include_unscoped'::boolean AND e.cloud_account_id IS NULL))
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.aggregation_key IS DISTINCT FROM 'ConfigurationChange/KubernetesResource/Change'
),
local_time AS (
  SELECT (created_at AT TIME ZONE 'UTC') AT TIME ZONE
         COALESCE((SELECT name FROM pg_timezone_names WHERE name = :'tz' LIMIT 1), 'UTC') AS t
  FROM ev
),
short_self_resolved AS (
  -- Fired and cleared within 5 minutes, nobody changed its status, and nothing was run against it:
  -- the classic false-positive / flapping alert an engineer still has to look at.
  SELECT COUNT(*) AS n
  FROM ev
  WHERE ev.ends_at IS NOT NULL AND ev.starts_at IS NOT NULL
    AND ev.ends_at - ev.starts_at BETWEEN interval '0' AND interval '5 minutes'
    AND ev.nb_status_changed_by IS NULL
    AND ev.nb_status IS DISTINCT FROM 'DUPLICATE' AND ev.nb_status NOT IN ('SUPPRESSED', 'DROPPED')  -- already counted as handled
    AND NOT EXISTS (SELECT 1 FROM event_resolution r WHERE r.event_id = ev.id)
    -- investigated alerts already earn the investigation credit
    AND NOT EXISTS (SELECT 1 FROM event_log_analysis a WHERE a.event_id = ev.id AND a.status = 'COMPLETED' AND a.analysis_type = 'investigation')
),
by_class AS (
  SELECT aggregation_key, COUNT(*) AS alerts, COUNT(DISTINCT fingerprint) AS issues
  FROM ev GROUP BY aggregation_key ORDER BY alerts DESC LIMIT 10
),
by_source AS (
  SELECT COALESCE(NULLIF(source, ''), 'unknown') AS source, COUNT(*) AS alerts
  FROM ev GROUP BY 1 ORDER BY alerts DESC LIMIT 8
)
SELECT json_build_object(
  'alerts', (SELECT COUNT(*) FROM ev),
  'unique_issues', (SELECT COUNT(DISTINCT (cloud_account_id, fingerprint)) FROM ev),
  'urgent_issues', (SELECT COUNT(DISTINCT (cloud_account_id, fingerprint)) FROM ev WHERE computed_priority IN ('P0', 'P1')),
  'duplicates', (SELECT COUNT(*) FROM ev WHERE nb_status = 'DUPLICATE'),
  'suppressed', (SELECT COUNT(*) FROM ev WHERE nb_status IN ('SUPPRESSED', 'DROPPED')),
  'low_priority', (SELECT COUNT(*) FROM ev WHERE nb_status IS DISTINCT FROM 'DUPLICATE' AND computed_priority IN ('P2', 'P3')),
  'short_self_resolved', (SELECT n FROM short_self_resolved),
  'off_hours', (SELECT COUNT(*) FILTER (WHERE EXTRACT(ISODOW FROM t) IN (6, 7) OR EXTRACT(HOUR FROM t) < 9 OR EXTRACT(HOUR FROM t) >= 18) FROM local_time),
  'by_priority', (SELECT COALESCE(json_object_agg(p, n), '{}'::json) FROM (SELECT COALESCE(computed_priority, 'unscored') p, COUNT(*) n FROM ev GROUP BY 1) x),
  'by_status', (SELECT COALESCE(json_object_agg(s, n), '{}'::json) FROM (SELECT COALESCE(nb_status, 'none') s, COUNT(*) n FROM ev GROUP BY 1) x),
  'top_classes', (SELECT COALESCE(json_agg(by_class), '[]'::json) FROM by_class),
  'by_source', (SELECT COALESCE(json_agg(by_source), '[]'::json) FROM by_source)
);
