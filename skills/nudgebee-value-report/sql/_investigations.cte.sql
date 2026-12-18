-- Shared by the investigation queries (collect inlines it where a file says @include investigations).
-- Automatic alert investigations, the population of the product's Analytics tab.
WITH filtered AS (
  SELECT c.id, c.status, c.created_at, c.updated_at, c.title
  FROM llm_conversations c
  WHERE c.account_id = ANY(:'accounts'::uuid[])
    AND c.created_at >= :'from'::timestamp AND c.created_at < :'to'::timestamp
    AND c.source = 'Investigation'
    AND c.title ~ '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
    AND c.title <> 'Event details retrieval by ID'
    AND c.title NOT LIKE 'Get the details of Event with id%'
    AND EXISTS (SELECT 1 FROM llm_conversation_messages m
                WHERE m.conversation_id = c.id AND m.message_type = 'generation' AND m.role = 'human')
),
completed AS (SELECT * FROM filtered WHERE status = 'COMPLETED'),
-- The alert each finished investigation ran for (its title names the event; there is no foreign key).
conversation_event AS (
  SELECT id, substring(title FROM '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')::uuid AS event_id
  FROM completed
),
