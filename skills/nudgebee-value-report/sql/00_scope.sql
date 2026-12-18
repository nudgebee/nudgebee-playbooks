-- Who and what the report covers.
SELECT json_build_object(
  'tenant', (SELECT json_build_object('id', id, 'name', name::text) FROM tenant WHERE id = :'tenant'::uuid),
  'accounts', (SELECT COALESCE(json_agg(json_build_object('id', id, 'name', account_name, 'provider', cloud_provider,
                 'type', account_type, 'env', account_env) ORDER BY account_name), '[]'::json)
               FROM cloud_accounts WHERE id = ANY(:'accounts'::uuid[])),
  'from', :'from', 'to', :'to', 'time_zone', :'tz',
  'generated_at', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI "UTC"'),
  'first_alert_ever', (SELECT min(created_at)::text FROM events WHERE tenant = :'tenant'::uuid),
  'postgres', current_setting('server_version')
);
