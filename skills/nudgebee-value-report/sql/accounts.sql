-- The tenant's accounts: the default scope, and the check that --accounts belong to the tenant.
SELECT COALESCE(json_agg(id::text ORDER BY id), '[]'::json) FROM cloud_accounts WHERE tenant = :'tenant'::uuid;
