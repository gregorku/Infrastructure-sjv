-- 0034: ensure sjv_provision exists with the approved attributes.
-- Password is not set here. Fresh installs take it from 20-roles.sql via
-- \getenv. An existing database needs a later out-of-band password set
-- through the same secret channel; this migration stores no secret.
-- CREATE ROLE requires a superuser or CREATEROLE. sjv_owner has neither.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_provision') THEN
        CREATE ROLE sjv_provision
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS;
    END IF;

    ALTER ROLE sjv_provision
        LOGIN
        NOSUPERUSER
        NOCREATEDB
        NOCREATEROLE
        NOINHERIT
        NOBYPASSRLS;

    IF EXISTS (
        SELECT 1
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted ON granted.oid = membership.roleid
        JOIN pg_roles AS member ON member.oid = membership.member
        WHERE granted.rolname = 'sjv_owner'
          AND member.rolname = 'sjv_provision'
    ) THEN
        REVOKE sjv_owner FROM sjv_provision;
    END IF;
END
$$;
