-- Noise Nudgebee found in the alert rules themselves: alert-tuning suggestions computed from each rule's firing history.
-- estimated_reduction is the % of firings the suggested threshold would have avoided.
-- Duplicates and suppressed alerts are left out: the report already counts them as handled.
WITH ev AS (
  SELECT e.fingerprint, e.cloud_account_id, COUNT(*) AS firings,
         -- the same short, self-clearing, untouched alerts 10_alerts counts, so the report can avoid counting them twice
         COUNT(*) FILTER (WHERE e.ends_at IS NOT NULL AND e.starts_at IS NOT NULL
                            AND e.ends_at - e.starts_at BETWEEN interval '0' AND interval '5 minutes'
                            AND e.nb_status_changed_by IS NULL
                            AND NOT EXISTS (SELECT 1 FROM event_resolution r WHERE r.event_id = e.id)
                            AND NOT EXISTS (SELECT 1 FROM event_log_analysis a WHERE a.event_id = e.id AND a.status = 'COMPLETED'
                                              AND a.analysis_type = 'investigation')) AS short_firings
  FROM events e
  WHERE e.tenant = :'tenant'::uuid AND e.cloud_account_id = ANY(:'accounts'::uuid[])
    AND e.created_at >= :'from'::timestamp AND e.created_at < :'to'::timestamp
    AND e.nb_status IS DISTINCT FROM 'DUPLICATE' AND e.nb_status IS DISTINCT FROM 'SUPPRESSED' AND e.nb_status IS DISTINCT FROM 'DROPPED'
    AND e.aggregation_key IS DISTINCT FROM 'ConfigurationChange/KubernetesResource/Change'
  GROUP BY 1, 2
),
sugg AS (
  SELECT DISTINCT ON (s.cloud_account_id, s.fingerprint)
         s.cloud_account_id, s.fingerprint, s.alert_name, s.metric_name, s.current_threshold, s.suggested_threshold,
         s.operator, s.confidence, s.estimated_reduction, s.apply_status, s.alert_quality->>'classification' AS quality,
         s.alert_quality->>'recommendation' AS recommendation, (s.alert_quality->>'flapping_rate')::numeric AS flapping_rate,
         COALESCE(ev.firings, 0) AS firings_in_window, COALESCE(ev.short_firings, 0) AS short_firings
  FROM event_threshold_suggestions s
  LEFT JOIN ev ON ev.fingerprint = s.fingerprint AND ev.cloud_account_id = s.cloud_account_id
  WHERE s.cloud_account_id = ANY(:'accounts'::uuid[])
  ORDER BY s.cloud_account_id, s.fingerprint, s.computed_at DESC NULLS LAST
),
tunable AS (
  SELECT * FROM sugg
  WHERE suggested_threshold IS NOT NULL AND COALESCE(estimated_reduction, 0) > 0 AND firings_in_window > 0
    AND apply_status IS DISTINCT FROM 'applied'  -- already tuned: nothing left to collect
)
SELECT json_build_object(
  'rules_scored', (SELECT COUNT(*) FROM sugg),
  'by_quality', (SELECT COALESCE(json_object_agg(q, n), '{}'::json) FROM (SELECT COALESCE(quality, 'unscored') q, COUNT(*) n FROM sugg GROUP BY 1) x),
  'firings_by_quality', (SELECT COALESCE(json_object_agg(q, n), '{}'::json) FROM (SELECT COALESCE(quality, 'unscored') q, SUM(firings_in_window) n FROM sugg GROUP BY 1) x),
  'tunable_rules', (SELECT COUNT(*) FROM tunable),
  'tunable_firings', (SELECT COALESCE(SUM(firings_in_window), 0) FROM tunable),
  'avoidable_firings', (SELECT COALESCE(round(SUM(firings_in_window * estimated_reduction / 100.0)), 0) FROM tunable),
  'tunable_short_firings', (SELECT COALESCE(SUM(short_firings), 0) FROM tunable),
  'applied', (SELECT COUNT(*) FROM sugg WHERE apply_status = 'applied'),
  'top_tunable', (SELECT COALESCE(json_agg(t), '[]'::json) FROM (
      SELECT alert_name, metric_name, operator, current_threshold, suggested_threshold, confidence,
             estimated_reduction, firings_in_window, quality
      FROM tunable ORDER BY firings_in_window * estimated_reduction DESC LIMIT 10) t),
  'false_positive_classified', (SELECT COUNT(*) FROM event_classification c
      WHERE c.cloud_account_id = ANY(:'accounts'::uuid[]) AND c.classification = 'false_positive'
        AND c.classified_at >= :'from'::timestamp AND c.classified_at < :'to'::timestamp)
);
