-- Executed only when PostgreSQL initializes a new volume.
\set ON_ERROR_STOP on
\set ECHO none
\set dev_database 0
\getenv dev_database OCM_DEV_DATABASE
\if :dev_database
-- Local development retains CREATEDB for Django's disposable test databases.
\else
BEGIN;
SET LOCAL log_statement = 'none';
SET LOCAL log_min_error_statement = 'panic';
DO $$ BEGIN
  IF current_user <> 'openclubmanager_bootstrap' THEN
    RAISE EXCEPTION 'Unexpected production database bootstrap role';
  END IF;
END $$;
-- Passwords come from the private environment, never shell arguments or files.
\getenv app_password POSTGRES_PASSWORD
CREATE ROLE openclubmanager LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_password';
ALTER DATABASE openclubmanager OWNER TO openclubmanager;
REVOKE ALL ON DATABASE openclubmanager FROM PUBLIC;
-- Trusted Docker operators retain local Unix-socket administration.
-- SCRAM network authentication cannot use this administrator without a password.
ALTER ROLE openclubmanager_bootstrap PASSWORD NULL;
COMMIT;
\endif
