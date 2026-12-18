-- The issues that fired most often in the window — the best candidates for a permanent fix.
WITH ev AS (
  SELECT e.id, e.cloud_account_id, e.fingerprint, e.aggregation_key, e.title, e.subject_name, e.subject_namespace,
         e.computed_priority, e.created_at
  FROM events e
  WHERE e.tenant = :'tenant'::uuid AND (e.cloud_account_id = ANY(:'accounts'::uuid[]) OR (:'include_unscoped'::boolean AND e.cloud_account_id IS NULL))
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.aggregation_key IS DISTINCT FROM 'ConfigurationChange/KubernetesResource/Change'
),
chains AS (
  SELECT cloud_account_id, fingerprint, COUNT(*) AS firings, MIN(created_at) AS first_in_window,
         (array_agg(title ORDER BY created_at DESC))[1] AS title,
         (array_agg(aggregation_key ORDER BY created_at DESC))[1] AS class,
         (array_agg(computed_priority ORDER BY created_at DESC))[1] AS priority,
         (array_agg(id ORDER BY created_at DESC))[1] AS latest_event_id
  FROM ev GROUP BY 1, 2
)
SELECT json_build_object(
  'issues_recurring', (SELECT COUNT(*) FROM chains WHERE firings > 1),
  'issues_total', (SELECT COUNT(*) FROM chains),
  'firings_from_recurring', (SELECT COALESCE(SUM(firings), 0) FROM chains WHERE firings > 1),
  'top', (SELECT COALESCE(json_agg(t), '[]'::json) FROM (
      SELECT c.title, c.class, c.priority, c.firings,
             (SELECT min(d.absolute_first_seen_at)::date::text FROM event_duplicates d
               WHERE d.fingerprint = c.fingerprint AND d.cloud_account_id = c.cloud_account_id) AS first_seen,
             EXISTS (SELECT 1 FROM event_log_analysis a WHERE a.event_fingerprint = c.fingerprint
                       AND a.cloud_account_id = c.cloud_account_id AND a.status = 'COMPLETED'
                       AND a.analysis_type = 'investigation') AS explained
      FROM chains c ORDER BY c.firings DESC LIMIT 10) t)
);
