-- Quality: how much of the alert load was explained, how thorough each investigation was, and what people said.
-- Coverage counts distinct issues (account + fingerprint) over the alerts Nudgebee analyses automatically
-- (HIGH/CRITICAL, not duplicates, not change records / log floods / anomalies) — the Analytics tab's
-- "Problems we explained". Never mix per-alert and per-issue counts here.
-- @include investigations
eligible AS (
  SELECT e.id, e.cloud_account_id, e.fingerprint
  FROM events e
  WHERE e.tenant = :'tenant'::uuid
    AND e.cloud_account_id = ANY(:'accounts'::uuid[])
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.priority IN ('HIGH', 'CRITICAL')
    AND e.nb_status IS DISTINCT FROM 'DUPLICATE'
    AND e.aggregation_key NOT IN ('ConfigurationChange/KubernetesResource/Change', 'HighErrorCriticalLogs', 'Anomaly')
),
analysed AS (
  SELECT DISTINCT ela.event_id
  FROM event_log_analysis ela
  WHERE ela.event_id IN (SELECT id FROM eligible)
    AND ela.status = 'COMPLETED'
    AND ela.analysis_type NOT IN ('playbook_fold', 'remediation_planning')
),
check_calls AS (
  SELECT tc.conversation_id,
    CASE
      WHEN tc.tool_name IN ('kubectl_execute') OR cmd.word IN ('kubectl', 'helm') THEN 'kubernetes'
      WHEN tc.tool_name IN ('aws_execute', 'gcloud_execute', 'azure_execute', 'resource_search_execute',
        'cloud_resource_search_execute', 'vm_execute', 'vm_list_execute', 'server_command_executor')
        OR cmd.word IN ('aws', 'gcloud', 'gsutil', 'bq', 'az') THEN 'cloud'
      WHEN tc.tool_name IN ('logs_execute_v2', 'fetch_logs_direct', 'logs') OR cmd.word = 'nbctl logs' THEN 'logs'
      WHEN tc.tool_name IN ('prometheus_execute', 'analyze_metric_series', 'metrics_list', 'metrics', 'metrics_label_values',
        'metrics_series_match', 'metrics_labels_list', 'datadog_metrics_execute', 'promql_query', 'search_metrics',
        'site24x7_metrics', 'sciencelogic_metrics', 'anomaly_execute') OR cmd.word = 'nbctl metrics' THEN 'metrics'
      WHEN tc.tool_name IN ('traces_execute', 'traces', 'datadog_traces_execute') OR cmd.word = 'nbctl traces' THEN 'traces'
      WHEN tc.tool_name IN ('code_analyzer', 'cli', 'file_view', 'rg', 'file_find', 'git', 'repo_clone', 'github_execute',
        'gh', 'glab', 'git_fetch', 'load_repo_context', 'github') OR cmd.word IN ('gh', 'git', 'glab') THEN 'code'
      WHEN tc.tool_name IN ('postgres_query_execute', 'postgres') OR cmd.word IN ('psql', 'mysql', 'redis-cli') THEN 'databases'
    END AS source
  FROM llm_conversation_tool_calls tc
  CROSS JOIN LATERAL (SELECT CASE WHEN tc.tool_name = 'shell_execute' THEN
      substring(tc.parameters FROM '"command"\s*:\s*"\s*(?:[A-Za-z_]+=\$\()?(nbctl\s+(?:logs|metrics|traces)|[a-z0-9_-]+)') END AS raw) w
  CROSS JOIN LATERAL (SELECT regexp_replace(w.raw, '\s+', ' ', 'g') AS word) cmd
  WHERE tc.conversation_id IN (SELECT id FROM completed)
    AND tc.metadata->>'parent_tool_call_id' IS NULL
),
per_conv AS (
  SELECT c.id, COUNT(k.source) AS checks, COUNT(DISTINCT k.source) AS sources
  FROM completed c LEFT JOIN check_calls k ON k.conversation_id = c.id AND k.source IS NOT NULL
  GROUP BY c.id
),
feedback AS (
  SELECT COUNT(*) FILTER (WHERE f.useful) AS helpful, COUNT(*) FILTER (WHERE f.useful = false) AS not_helpful
  FROM llm_conversation_feedback f
  WHERE f.module = 'investigate' AND f.cloud_account_id = ANY(:'accounts'::uuid[])
    AND f.updated_at >= :'from'::timestamp AND f.updated_at < :'to'::timestamp
)
SELECT json_build_object(
  'eligible_issues', (SELECT COUNT(DISTINCT (cloud_account_id, fingerprint)) FROM eligible),
  'explained_issues', (SELECT COUNT(DISTINCT (e.cloud_account_id, e.fingerprint)) FROM eligible e WHERE e.id IN (SELECT event_id FROM analysed)),
  'checks_total', (SELECT COALESCE(SUM(checks), 0) FROM per_conv),
  'checks_median', (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY checks) FROM per_conv),
  'two_plus_sources', (SELECT COUNT(*) FROM per_conv WHERE sources >= 2),
  'three_plus_sources', (SELECT COUNT(*) FROM per_conv WHERE sources >= 3),
  'checks_by_source', (SELECT COALESCE(json_object_agg(source, n), '{}'::json) FROM
                        (SELECT source, COUNT(*) n FROM check_calls WHERE source IS NOT NULL GROUP BY source) x),
  'feedback_helpful', (SELECT helpful FROM feedback),
  'feedback_not_helpful', (SELECT not_helpful FROM feedback)
);
