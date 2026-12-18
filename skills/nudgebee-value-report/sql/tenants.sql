-- Tenants in this database, with their accounts and recent alert volume. Used to pick the report scope.
SELECT COALESCE(json_agg(t ORDER BY t.alerts_30d DESC), '[]'::json)
FROM (
  SELECT tn.id, tn.name::text AS name,
    (SELECT COUNT(*) FROM cloud_accounts ca WHERE ca.tenant = tn.id) AS accounts,
    (SELECT COUNT(*) FROM events e WHERE e.tenant = tn.id AND e.created_at > now() - interval '30 days') AS alerts_30d,
    (SELECT COUNT(*) FROM llm_conversations c WHERE c.tenant_id = tn.id AND c.created_at > now() - interval '30 days') AS ai_runs_30d
  FROM tenant tn
) t;
