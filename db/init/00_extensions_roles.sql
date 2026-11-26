-- Runs first (docker-entrypoint-initdb.d / CI). Executed as the database owner (superuser in the container).
CREATE EXTENSION IF NOT EXISTS vector;

-- The MCP server connects as this role. It can only read: every transaction is read-only,
-- statements time out, and it has SELECT grants on the erp and docs schemas only.
-- Dev password below; use a secret in any shared environment.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'copilot_ro') THEN
    CREATE ROLE copilot_ro LOGIN PASSWORD 'copilot_ro';
  END IF;
END
$$;

ALTER ROLE copilot_ro SET default_transaction_read_only = on;
ALTER ROLE copilot_ro SET statement_timeout = '5s';
ALTER ROLE copilot_ro SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE copilot_ro SET search_path = erp, public;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
