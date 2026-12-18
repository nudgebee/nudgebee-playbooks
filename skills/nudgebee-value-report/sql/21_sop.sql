-- SOPs (runbooks / procedures from the knowledge base) the investigations used.
-- found = the knowledge pre-step offered the agent an SOP; followed = the agent opened and read it itself
-- (via load_skills). "Followed" means read and used as the plan, not that every step was executed.
-- @include investigations
sop_refs AS (
  SELECT r.conversation_id, r.message_id, r.created_at, r.metadata->>'via' = 'load_skills' AS loaded,
         COALESCE(r.metadata->>'name', r.metadata->>'document_id') AS name
  FROM llm_conversation_references r
  WHERE r.conversation_id IN (SELECT id::text FROM completed)
    AND r.reference_type = 'knowledge_base'
    AND r.metadata->>'kind' IN ('kb_document', 'skill')
    AND r.metadata->>'purpose' = 'procedure'
    AND COALESCE(r.metadata->>'kb_id', '') <> ''
    AND COALESCE(r.metadata->>'document_id', '') <> ''
),
sop_first AS (
  SELECT DISTINCT ON (s.conversation_id) s.conversation_id,
         GREATEST(EXTRACT(EPOCH FROM (s.created_at - m.created_at)), 0) AS seconds
  FROM sop_refs s
  JOIN llm_conversation_messages m
    ON m.id = CASE WHEN s.message_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN s.message_id::uuid END
  ORDER BY s.conversation_id, s.created_at
),
top_sops AS (
  SELECT name, COUNT(DISTINCT conversation_id) AS investigations, bool_or(loaded) AS followed
  FROM sop_refs GROUP BY name ORDER BY investigations DESC LIMIT 10
)
SELECT json_build_object(
  'found', (SELECT COUNT(DISTINCT conversation_id) FROM sop_refs),
  'followed', (SELECT COUNT(DISTINCT conversation_id) FROM sop_refs WHERE loaded),
  'distinct_sops', (SELECT COUNT(DISTINCT name) FROM sop_refs),
  'find_measured', (SELECT COUNT(*) FROM sop_first),
  'find_median_s', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) FROM sop_first),
  'find_mean_s', (SELECT avg(LEAST(seconds, 3600)) FROM sop_first),
  'top', (SELECT COALESCE(json_agg(top_sops), '[]'::json) FROM top_sops)
);
