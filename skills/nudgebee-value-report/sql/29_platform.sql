-- What Nudgebee knows about the estate (the service map investigations use), and its paging decisions.
SELECT json_build_object(
  'graph_nodes', (SELECT COUNT(*) FROM knowledge_graph_service_node n WHERE n.cloud_account_id = ANY(:'accounts'::uuid[])),
  'graph_edges', (SELECT COUNT(*) FROM knowledge_graph_service_edge g WHERE g.cloud_account_id = ANY(:'accounts'::uuid[])),
  'graph_node_types', (SELECT COALESCE(json_object_agg(t, n), '{}'::json) FROM (
      SELECT node_type t, COUNT(*) n FROM knowledge_graph_service_node WHERE cloud_account_id = ANY(:'accounts'::uuid[])
      GROUP BY 1 ORDER BY 2 DESC LIMIT 8) x),
  'page_decisions', (SELECT COALESCE(json_object_agg(o, n), '{}'::json) FROM (
      SELECT outcome o, COUNT(*) n FROM event_page_decisions d
      WHERE d.tenant_id = :'tenant'::uuid AND d.decided_at >= :'from'::timestamp AND d.decided_at < :'to'::timestamp
      GROUP BY 1) x)
);
