#!/usr/bin/env python3
"""SQL that creates (or refreshes) the report's own database role.

    report_role.py --password-stdin     read a password on stdin, print the SQL to run as a database admin
    report_role.py --placeholder        print the same SQL with a placeholder password, for an admin to edit

The role can log in and SELECT the columns the report's queries read, nothing else: no other table, no
credentials, no chat messages, prompts, or tool-call arguments and outputs. It can read alert titles, RCA
summaries and fix plans (what the report summarises) and the JSON metadata of runs, references and fixes. It is read-only by default, capped at 3 connections
and 60 s per statement. Tables or columns this installation's version does not have are skipped.
"""
import base64
import hashlib
import hmac
import os
import sys

ROLE = "nudgebee_report"
PLACEHOLDER = "CHANGE-ME-to-a-long-random-password"

# table -> columns the queries in ../sql read. Keep in step with them: a query that needs a column not listed
# here fails with "permission denied", which collect reports as a skipped section.
GRANTS = {
    "tenant": ["id", "name"],
    "cloud_accounts": ["id", "tenant", "account_name", "cloud_provider", "account_type", "account_env"],
    "events": ["id", "tenant", "cloud_account_id", "fingerprint", "aggregation_key", "computed_priority", "priority",
               "nb_status", "nb_status_changed_by", "status", "source", "starts_at", "ends_at", "created_at", "title",
               "service_key", "subject_namespace", "subject_owner", "subject_name"],
    "event_duplicates": ["cloud_account_id", "fingerprint", "absolute_first_seen_at"],
    "event_resolution": ["event_id", "type", "status", "resolver_type", "pr_lifecycle_state", "data", "created_at"],
    "event_log_analysis": ["id", "event_id", "cloud_account_id", "event_fingerprint", "status", "analysis_type",
                           "analysis", "summary", "recorded_at", "updated_at", "trigger", "started_at"],
    "event_analysis_mapping": ["event_id", "analysis_type", "analysis_id"],
    "event_classification": ["cloud_account_id", "classification", "classified_at"],
    "event_threshold_suggestions": ["cloud_account_id", "fingerprint", "alert_name", "metric_name", "operator",
                                    "current_threshold", "suggested_threshold", "confidence", "estimated_reduction",
                                    "apply_status", "alert_quality", "computed_at"],
    "event_page_decisions": ["tenant_id", "outcome", "decided_at"],
    "incidents": ["id", "cloud_account_id", "status", "started_at", "closed_at"],
    "incident_members": ["id", "incident_id"],
    "llm_conversations": ["id", "account_id", "tenant_id", "user_id", "source", "status", "title", "created_at",
                          "updated_at"],
    "llm_conversation_messages": ["id", "conversation_id", "role", "message_type", "status", "created_at",
                                  "responded_at", "metadata"],
    "llm_conversation_agent": ["conversation_id", "parent_agent_id", "created_at", "updated_at"],
    "llm_conversation_tool_calls": ["conversation_id", "tool_name", "tool_type", "metadata"],
    "llm_conversation_references": ["conversation_id", "message_id", "reference_type", "metadata", "created_at"],
    "llm_conversation_feedback": ["module", "useful", "cloud_account_id", "updated_at"],
    "llm_conversation_token_usage": ["conversation_id", "llm_model", "llm_provider", "input_tokens", "output_tokens",
                                     "cached_input_tokens", "cache_creation_tokens", "thinking_tokens", "cost_usd"],
    "llm_model_pricing": ["model_name", "provider_name", "tenant_id", "cost_per_million_input_tokens",
                          "cost_per_million_output_tokens", "cost_per_million_cached_input_tokens",
                          "cost_per_million_cache_creation_tokens"],
    "knowledge_graph_service_node": ["cloud_account_id", "node_type"],
    "knowledge_graph_service_edge": ["cloud_account_id"],
}


def scram_verifier(password, iterations=4096):
    """A SCRAM-SHA-256 verifier, so the server (and its statement log) never sees the password itself."""
    salt = os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    b64 = lambda b: base64.b64encode(b).decode()
    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def sql_literal(s):
    return "'" + s.replace("'", "''") + "'"


def build(verifier):
    grants = ",\n    ".join(
        f"({sql_literal(t)}, ARRAY[{', '.join(sql_literal(c) for c in cols)}])" for t, cols in GRANTS.items())
    return f"""-- Creates or refreshes the {ROLE} role: SELECT on the report's columns only, read-only by default.
-- Run as a database admin. Safe to run again: it resets the role's grants and password.
BEGIN;
DO $nb$
DECLARE
  g record;
  have text[];
BEGIN
  -- Written so that replacing the placeholder text below does not also change this check.
  IF left({sql_literal(verifier)}, 10) = 'CHANGE' || '-ME-' THEN
    RAISE EXCEPTION 'replace the placeholder password in this SQL before running it';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
    CREATE ROLE {ROLE} LOGIN;
  END IF;
  ALTER ROLE {ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 3;
  EXECUTE format('ALTER ROLE {ROLE} PASSWORD %L', {sql_literal(verifier)});
  ALTER ROLE {ROLE} SET default_transaction_read_only = on;
  ALTER ROLE {ROLE} SET statement_timeout = '60s';
  ALTER ROLE {ROLE} SET search_path = pg_catalog, public;
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO {ROLE}', current_database());
  GRANT USAGE ON SCHEMA public TO {ROLE};
  REVOKE CREATE ON SCHEMA public FROM {ROLE};
  -- On PostgreSQL 14 and older every role can still create objects in schema public through PUBLIC, unless an
  -- admin has run REVOKE CREATE ON SCHEMA public FROM PUBLIC (the default from version 15).
  IF current_setting('server_version_num')::int < 150000
     AND has_schema_privilege('public', 'public', 'CREATE') THEN
    RAISE NOTICE 'PUBLIC can create objects in schema public; consider REVOKE CREATE ON SCHEMA public FROM PUBLIC';
  END IF;
  -- Start from nothing, then grant the listed columns of the tables this version has.
  REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {ROLE};
  FOR g IN SELECT * FROM (VALUES
    {grants}
  ) AS t(tbl, cols) LOOP
    SELECT array_agg(c.column_name::text) INTO have
      FROM information_schema.columns c
     WHERE c.table_schema = 'public' AND c.table_name = g.tbl AND c.column_name = ANY(g.cols);
    IF have IS NOT NULL THEN
      EXECUTE format('GRANT SELECT (%s) ON public.%I TO {ROLE}',
                     (SELECT string_agg(quote_ident(x), ', ') FROM unnest(have) x), g.tbl);
    END IF;
  END LOOP;
END
$nb$;
COMMIT;
"""


def main():
    if sys.argv[1:] == ["--password-stdin"]:
        password = sys.stdin.readline().rstrip("\n")
        if len(password) < 16:
            sys.exit("report_role.py: password too short")
        sys.stdout.write(build(scram_verifier(password)))
    elif sys.argv[1:] == ["--placeholder"]:
        sys.stdout.write(build(PLACEHOLDER).replace(
            "-- Run as a database admin.", "-- Run as a database admin. Replace the password below first."))
        sys.stdout.write(f"-- Then save it: nbdb login, with postgresql://{ROLE}:<password>@<host>:<port>/<database>\n")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
