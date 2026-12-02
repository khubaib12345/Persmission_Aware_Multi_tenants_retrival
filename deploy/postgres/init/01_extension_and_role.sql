-- Runs once on an empty data volume. Creates pgvector and the restricted
-- runtime role used by the API. Change the password for any non-local use and
-- keep it in sync with DATABASE_URL / APP_DB_PASSWORD.
CREATE EXTENSION IF NOT EXISTS vector;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'securerag_app') THEN
        CREATE ROLE securerag_app LOGIN PASSWORD 'securerag_app_password'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE securerag TO securerag_app;
GRANT USAGE ON SCHEMA public TO securerag_app;
