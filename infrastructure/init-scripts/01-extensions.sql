-- Enable PostgreSQL extensions for NetSphere AI.
--
-- Runs once, when the postgres volume is first initialised. Every extension
-- here ships with the official postgres image (contrib). Do NOT create tables
-- or enum types here: the schema, including all enum types, is owned by Alembic
-- (`alembic upgrade head`), and pre-creating the types makes the initial
-- migration fail with "type ... already exists".

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "citext";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
CREATE EXTENSION IF NOT EXISTS "fuzzystrmatch";
-- Query statistics (collects data once added to shared_preload_libraries).
CREATE EXTENSION IF NOT EXISTS "pg_stat_statements";

GRANT ALL PRIVILEGES ON DATABASE netsphere TO netsphere;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO netsphere;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO netsphere;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO netsphere;
