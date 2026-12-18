-- Investigations by hour of day and by weekday/weekend, in the report's time zone: coverage around the clock.
WITH z AS (SELECT COALESCE((SELECT name FROM pg_timezone_names WHERE name = :'tz' LIMIT 1), 'UTC') AS name),
inv AS (
  SELECT (c.created_at AT TIME ZONE 'UTC') AT TIME ZONE (SELECT name FROM z) AS t
  FROM llm_conversations c
  WHERE c.account_id = ANY(:'accounts'::uuid[]) AND c.source = 'Investigation' AND c.status = 'COMPLETED'
    AND c.created_at >= :'from'::timestamp AND c.created_at < :'to'::timestamp
)
SELECT json_build_object(
  'by_hour', (SELECT json_agg(json_build_object('hour', h, 'investigations', (SELECT COUNT(*) FROM inv WHERE EXTRACT(HOUR FROM t) = h)) ORDER BY h)
              FROM generate_series(0, 23) h),
  'weekend', (SELECT COUNT(*) FROM inv WHERE EXTRACT(ISODOW FROM t) IN (6, 7)),
  'night', (SELECT COUNT(*) FROM inv WHERE EXTRACT(ISODOW FROM t) NOT IN (6, 7) AND (EXTRACT(HOUR FROM t) < 9 OR EXTRACT(HOUR FROM t) >= 18)),
  'office', (SELECT COUNT(*) FROM inv WHERE EXTRACT(ISODOW FROM t) NOT IN (6, 7) AND EXTRACT(HOUR FROM t) >= 9 AND EXTRACT(HOUR FROM t) < 18)
);
