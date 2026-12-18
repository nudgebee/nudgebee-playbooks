-- Incidents Nudgebee grouped the alerts into (merged incidents are folded into another and not counted).
SELECT json_build_object(
  'opened', (SELECT COUNT(*) FROM incidents i WHERE i.cloud_account_id = ANY(:'accounts'::uuid[]) AND i.status <> 'merged'
              AND i.started_at >= :'from'::timestamp AND i.started_at < :'to'::timestamp),
  'closed', (SELECT COUNT(*) FROM incidents i WHERE i.cloud_account_id = ANY(:'accounts'::uuid[]) AND i.status <> 'merged'
              AND i.closed_at >= :'from'::timestamp AND i.closed_at < :'to'::timestamp),
  'with_cause', (SELECT COUNT(*) FROM incidents i WHERE i.cloud_account_id = ANY(:'accounts'::uuid[]) AND i.status <> 'merged'
              AND i.started_at >= :'from'::timestamp AND i.started_at < :'to'::timestamp
              AND COALESCE(i.analysis->>'cause', '') <> ''),
  'median_alerts_per_incident', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY n) FROM (
              SELECT COUNT(m.id) n FROM incidents i JOIN incident_members m ON m.incident_id = i.id
              WHERE i.cloud_account_id = ANY(:'accounts'::uuid[]) AND i.status <> 'merged'
                AND i.started_at >= :'from'::timestamp AND i.started_at < :'to'::timestamp
              GROUP BY i.id) x)
);
