-- Fallback for installs older than the started_at / trigger columns on event_log_analysis.
-- The run's start is approximated by when its row was recorded, and runs are not filtered by how they
-- started, so a re-run can be included. The report marks these times as approximate.
-- How the investigations did per alert class: where Nudgebee is strongest, and where an SOP would help most.
-- @include investigations
per_inv AS (
  SELECT ce.id, e.aggregation_key AS class,
         EXISTS (SELECT 1 FROM llm_conversation_references r WHERE r.conversation_id = ce.id::text
                   AND r.reference_type = 'knowledge_base' AND r.metadata->>'purpose' = 'procedure'
                   AND r.metadata->>'kind' IN ('kb_document', 'skill')
                   AND COALESCE(r.metadata->>'kb_id', '') <> '' AND COALESCE(r.metadata->>'document_id', '') <> ''
                   AND r.metadata->>'via' = 'load_skills') AS sop_followed,
         EXISTS (SELECT 1 FROM event_analysis_mapping mp JOIN event_log_analysis a ON a.id = mp.analysis_id
                 WHERE mp.event_id = ce.event_id AND mp.analysis_type = 'remediation' AND a.status = 'COMPLETED'
                   AND a.analysis ~ '"actions"\s*:\s*\[\s*\{') AS fix,
         -- legacy: any run of the alert, its finished root-cause stage, earliest one
         (SELECT MIN(EXTRACT(EPOCH FROM (COALESCE(i.updated_at, i.recorded_at) - e.created_at)))
            FROM event_analysis_mapping mp JOIN event_log_analysis a ON a.id = mp.analysis_id
            JOIN event_analysis_mapping mi ON mi.event_id = mp.event_id AND mi.analysis_type = 'investigation'
            JOIN event_log_analysis i ON i.id = mi.analysis_id
           WHERE mp.event_id = ce.event_id AND mp.analysis_type = 'log_analysis'
             AND i.status = 'COMPLETED'
             AND COALESCE(i.updated_at, i.recorded_at) >= e.created_at) AS rc_s
  FROM conversation_event ce JOIN events e ON e.id = ce.event_id
)
SELECT COALESCE(json_agg(t ORDER BY t.investigations DESC), '[]'::json) FROM (
  SELECT class, COUNT(*) AS investigations,
         COUNT(*) FILTER (WHERE sop_followed) AS sop_followed,
         COUNT(*) FILTER (WHERE fix) AS fix_proposed,
         percentile_cont(0.5) WITHIN GROUP (ORDER BY rc_s) AS rc_median_s
  FROM per_inv GROUP BY class ORDER BY COUNT(*) DESC LIMIT 12
) t;
