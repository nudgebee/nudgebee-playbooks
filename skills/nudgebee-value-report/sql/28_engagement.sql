-- How the team used Nudgebee's AI beyond the automatic investigations: questions people asked it themselves,
-- automations that called it, and the background AI work (alert triage, incident analysis) done for them.
WITH c AS (
  SELECT c.source, c.user_id, c.status
  FROM llm_conversations c
  WHERE (c.account_id = ANY(:'accounts'::uuid[]) OR (c.account_id IS NULL AND c.tenant_id = :'tenant'::uuid))
    AND c.created_at >= :'from'::timestamp AND c.created_at < :'to'::timestamp
    AND c.source IS DISTINCT FROM 'Investigation'
)
SELECT json_build_object(
  'people', (SELECT COUNT(DISTINCT user_id) FROM c WHERE user_id IS NOT NULL),
  'asked_by_people', (SELECT COUNT(*) FROM c WHERE user_id IS NOT NULL),
  'background', (SELECT COUNT(*) FROM c WHERE user_id IS NULL),
  'by_source', (SELECT COALESCE(json_agg(t ORDER BY t.runs DESC), '[]'::json) FROM (
      SELECT COALESCE(source, 'unknown') AS source, COUNT(*) AS runs, COUNT(DISTINCT user_id) AS people
      FROM c GROUP BY 1 ORDER BY 2 DESC LIMIT 10) t)
);
