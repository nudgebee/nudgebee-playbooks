-- What the investigations cost in LLM spend (the customer's own model bill on an on-prem install).
-- Stored cost first; older rows without one are priced from the model price table.
-- @include investigations
usage AS (
  SELECT COALESCE(t.cost_usd, (
           GREATEST(t.input_tokens - COALESCE(t.cached_input_tokens, 0), 0) * p.cost_per_million_input_tokens
           + COALESCE(t.cached_input_tokens, 0) * COALESCE(p.cost_per_million_cached_input_tokens, p.cost_per_million_input_tokens)
           + COALESCE(t.cache_creation_tokens, 0) * COALESCE(p.cost_per_million_cache_creation_tokens, p.cost_per_million_input_tokens)
           + (t.output_tokens + COALESCE(t.thinking_tokens, 0)) * p.cost_per_million_output_tokens) / 1000000.0) AS cost,
         t.input_tokens + t.output_tokens AS tokens, t.conversation_id
  FROM llm_conversation_token_usage t
  LEFT JOIN llm_model_pricing p ON p.model_name = t.llm_model AND p.provider_name = t.llm_provider AND p.tenant_id IS NULL
  WHERE t.conversation_id IN (SELECT id FROM filtered)
)
SELECT json_build_object(
  'investigations_priced', (SELECT COUNT(DISTINCT conversation_id) FROM usage),
  'cost_usd', (SELECT SUM(cost) FROM usage),
  'unpriced_calls', (SELECT COUNT(*) FROM usage WHERE cost IS NULL),
  'tokens', (SELECT SUM(tokens) FROM usage)
);
