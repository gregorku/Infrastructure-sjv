-- 0042: ensure sjv_decode_d5 exists with the approved attributes.
-- Password is not set here. Fresh installs take it from 20-roles.sql via
-- \getenv. An existing database needs a later out-of-band password set
-- through the same secret channel; this migration stores no secret.
-- CREATE ROLE requires a superuser or CREATEROLE. sjv_owner has neither.
-- PUBLIC privileges are not changed here.
-- Ownership is never transferred. Default ACLs are never rewritten.

DO $$
DECLARE
    granted_role text;
    role_oid oid;
    owned_object text;
    default_acl_hit text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_decode_d5') THEN
        CREATE ROLE sjv_decode_d5
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS;
    END IF;

    ALTER ROLE sjv_decode_d5
        LOGIN
        NOSUPERUSER
        NOCREATEDB
        NOCREATEROLE
        NOINHERIT
        NOBYPASSRLS;

    FOR granted_role IN
        SELECT granted.rolname
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted ON granted.oid = membership.roleid
        JOIN pg_roles AS member ON member.oid = membership.member
        WHERE member.rolname = 'sjv_decode_d5'
    LOOP
        EXECUTE format('REVOKE %I FROM sjv_decode_d5', granted_role);
    END LOOP;

    FOR granted_role IN
        SELECT member.rolname
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted ON granted.oid = membership.roleid
        JOIN pg_roles AS member ON member.oid = membership.member
        WHERE granted.rolname = 'sjv_decode_d5'
    LOOP
        EXECUTE format('REVOKE sjv_decode_d5 FROM %I', granted_role);
    END LOOP;

    SELECT oid INTO role_oid
      FROM pg_roles
     WHERE rolname = 'sjv_decode_d5';

    IF EXISTS (
        SELECT 1
          FROM pg_auth_members AS membership
          JOIN pg_roles AS member ON member.oid = membership.member
         WHERE member.rolname = 'sjv_decode_d5'
    ) OR EXISTS (
        SELECT 1
          FROM pg_auth_members AS membership
          JOIN pg_roles AS granted ON granted.oid = membership.roleid
         WHERE granted.rolname = 'sjv_decode_d5'
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 still has role membership after revoke'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_roles
         WHERE rolname = 'sjv_decode_d5'
           AND rolcanlogin
           AND NOT rolsuper
           AND NOT rolcreatedb
           AND NOT rolcreaterole
           AND NOT rolinherit
           AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 attributes are not the approved set'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT owned.kind || ' ' || owned.name INTO owned_object
      FROM (
            SELECT 'database'::text AS kind, datname::text AS name
              FROM pg_database
             WHERE datdba = role_oid
            UNION ALL
            SELECT 'tablespace', spcname
              FROM pg_tablespace
             WHERE spcowner = role_oid
            UNION ALL
            SELECT 'schema', nspname
              FROM pg_namespace
             WHERE nspowner = role_oid
            UNION ALL
            SELECT 'relation', n.nspname || '.' || c.relname
              FROM pg_class AS c
              JOIN pg_namespace AS n ON n.oid = c.relnamespace
             WHERE c.relowner = role_oid
            UNION ALL
            SELECT 'routine', n.nspname || '.' || p.proname
              FROM pg_proc AS p
              JOIN pg_namespace AS n ON n.oid = p.pronamespace
             WHERE p.proowner = role_oid
            UNION ALL
            SELECT 'type', n.nspname || '.' || t.typname
              FROM pg_type AS t
              JOIN pg_namespace AS n ON n.oid = t.typnamespace
             WHERE t.typowner = role_oid
            UNION ALL
            SELECT 'language', lanname
              FROM pg_language
             WHERE lanowner = role_oid
            UNION ALL
            SELECT 'extension', extname
              FROM pg_extension
             WHERE extowner = role_oid
            UNION ALL
            SELECT 'collation', n.nspname || '.' || c.collname
              FROM pg_collation AS c
              JOIN pg_namespace AS n ON n.oid = c.collnamespace
             WHERE c.collowner = role_oid
            UNION ALL
            SELECT 'conversion', n.nspname || '.' || c.conname
              FROM pg_conversion AS c
              JOIN pg_namespace AS n ON n.oid = c.connamespace
             WHERE c.conowner = role_oid
            UNION ALL
            SELECT 'operator', n.nspname || '.' || o.oprname
              FROM pg_operator AS o
              JOIN pg_namespace AS n ON n.oid = o.oprnamespace
             WHERE o.oprowner = role_oid
            UNION ALL
            SELECT 'operator class', n.nspname || '.' || c.opcname
              FROM pg_opclass AS c
              JOIN pg_namespace AS n ON n.oid = c.opcnamespace
             WHERE c.opcowner = role_oid
            UNION ALL
            SELECT 'operator family', n.nspname || '.' || f.opfname
              FROM pg_opfamily AS f
              JOIN pg_namespace AS n ON n.oid = f.opfnamespace
             WHERE f.opfowner = role_oid
            UNION ALL
            SELECT 'text search configuration', n.nspname || '.' || c.cfgname
              FROM pg_ts_config AS c
              JOIN pg_namespace AS n ON n.oid = c.cfgnamespace
             WHERE c.cfgowner = role_oid
            UNION ALL
            SELECT 'text search dictionary', n.nspname || '.' || d.dictname
              FROM pg_ts_dict AS d
              JOIN pg_namespace AS n ON n.oid = d.dictnamespace
             WHERE d.dictowner = role_oid
            UNION ALL
            SELECT 'text search parser', n.nspname || '.' || p.prsname
              FROM pg_ts_parser AS p
              JOIN pg_namespace AS n ON n.oid = p.prsnamespace
             WHERE p.prsowner = role_oid
            UNION ALL
            SELECT 'text search template', n.nspname || '.' || t.tmplname
              FROM pg_ts_template AS t
              JOIN pg_namespace AS n ON n.oid = t.tmplnamespace
             WHERE t.tmplowner = role_oid
            UNION ALL
            SELECT 'foreign-data wrapper', fdwname
              FROM pg_foreign_data_wrapper
             WHERE fdwowner = role_oid
            UNION ALL
            SELECT 'foreign server', srvname
              FROM pg_foreign_server
             WHERE srvowner = role_oid
            UNION ALL
            SELECT 'large object', lom.oid::text
              FROM pg_largeobject_metadata AS lom
             WHERE lom.lomowner = role_oid
            UNION ALL
            SELECT 'event trigger', evtname
              FROM pg_event_trigger
             WHERE evtowner = role_oid
            UNION ALL
            SELECT 'publication', pubname
              FROM pg_publication
             WHERE pubowner = role_oid
            UNION ALL
            SELECT 'subscription', subname
              FROM pg_subscription
             WHERE subowner = role_oid
            UNION ALL
            SELECT 'extended statistics', n.nspname || '.' || s.stxname
              FROM pg_statistic_ext AS s
              JOIN pg_namespace AS n ON n.oid = s.stxnamespace
             WHERE s.stxowner = role_oid
            UNION ALL
            SELECT 'default privileges',
                   pg_get_userbyid(defacl.defaclrole)
                   || ' '
                   || coalesce(nsp.nspname, '-')
                   || ' '
                   || defacl.defaclobjtype
              FROM pg_default_acl AS defacl
              LEFT JOIN pg_namespace AS nsp ON nsp.oid = defacl.defaclnamespace
             WHERE defacl.defaclrole = role_oid
      ) AS owned
     LIMIT 1;
    IF owned_object IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 owns %; ownership is not transferred',
            owned_object
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT format(
               'role=%s grantor=%s grantee=%s schema=%s type=%s',
               pg_get_userbyid(defacl.defaclrole),
               pg_get_userbyid(acl.grantor),
               pg_get_userbyid(acl.grantee),
               coalesce(nsp.nspname, '-'),
               defacl.defaclobjtype
           )
      INTO default_acl_hit
      FROM pg_default_acl AS defacl
      LEFT JOIN pg_namespace AS nsp ON nsp.oid = defacl.defaclnamespace
      CROSS JOIN LATERAL aclexplode(defacl.defaclacl) AS acl
     WHERE acl.grantee = role_oid
        OR acl.grantor = role_oid
     LIMIT 1;
    IF default_acl_hit IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 is a grantor or grantee in pg_default_acl (%). Remove that specific default privilege before retrying; this migration does not rewrite default ACLs',
            default_acl_hit
            USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM pg_default_acl
         WHERE defaclrole = role_oid
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 is defaclrole in pg_default_acl; this migration does not rewrite default ACLs'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;
