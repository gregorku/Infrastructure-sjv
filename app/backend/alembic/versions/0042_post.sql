-- 0042: read-only grants for offline D5 telegram validation.
-- Runs as sjv_owner. REVOKE is attempted only on objects this role owns.
-- Direct privileges on objects owned by another role are not revoked here
-- and not bypassed with superuser rights; the migration fails instead.
-- PUBLIC privileges, including PUBLIC EXECUTE on trigger functions, stay.
-- Only aclexplode grantee = sjv_decode_d5 is a direct grant. grantee 0 is PUBLIC.

DO $$
DECLARE
    function_oid oid;
    function_owner text;
    function_config text[];
BEGIN
    function_oid := to_regprocedure(
        'public.sjv_meter_aes_key_for_raw_telegram(bigint, date)'
    );
    IF function_oid IS NULL THEN
        RAISE EXCEPTION
            '0042: public.sjv_meter_aes_key_for_raw_telegram(bigint, date) is missing'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT owner.rolname, proc.proconfig
      INTO function_owner, function_config
      FROM pg_proc AS proc
      JOIN pg_roles AS owner ON owner.oid = proc.proowner
     WHERE proc.oid = function_oid;

    IF function_owner IS DISTINCT FROM 'sjv_owner' THEN
        RAISE EXCEPTION
            '0042: sjv_meter_aes_key_for_raw_telegram owner is not sjv_owner'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_proc
         WHERE oid = function_oid
           AND prosecdef
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_meter_aes_key_for_raw_telegram is not SECURITY DEFINER'
            USING ERRCODE = 'check_violation';
    END IF;
    IF function_config IS NULL
       OR NOT (function_config @> ARRAY['search_path=public, pg_temp']) THEN
        RAISE EXCEPTION
            '0042: sjv_meter_aes_key_for_raw_telegram search_path changed'
            USING ERRCODE = 'check_violation';
    END IF;
    IF pg_get_function_identity_arguments(function_oid)
       IS DISTINCT FROM 'p_raw_telegram_id bigint, p_partition_month date' THEN
        RAISE EXCEPTION
            '0042: sjv_meter_aes_key_for_raw_telegram signature changed'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

DO $$
DECLARE
    role_oid oid;
    owner_oid oid;
    foreign_grant text;
BEGIN
    SELECT oid INTO role_oid FROM pg_roles WHERE rolname = 'sjv_decode_d5';
    SELECT oid INTO owner_oid FROM pg_roles WHERE rolname = current_user;
    IF role_oid IS NULL OR owner_oid IS NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 or current grantor role is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF current_user IS DISTINCT FROM 'sjv_owner' THEN
        RAISE EXCEPTION
            '0042: grants must run as sjv_owner'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_database
         WHERE datname = current_database()
           AND datdba = owner_oid
    ) THEN
        RAISE EXCEPTION
            '0042: current database is not owned by sjv_owner'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT hit.detail INTO foreign_grant
      FROM (
            SELECT format(
                       'database %s privilege %s',
                       db.datname,
                       acl.privilege_type
                   ) AS detail
              FROM pg_database AS db
              CROSS JOIN LATERAL aclexplode(db.datacl) AS acl
             WHERE db.datdba IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format('schema %s privilege %s', nsp.nspname, acl.privilege_type)
              FROM pg_namespace AS nsp
              CROSS JOIN LATERAL aclexplode(nsp.nspacl) AS acl
             WHERE nsp.nspowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
               AND (
                    nsp.nspname IS DISTINCT FROM 'public'
                    OR acl.grantee IS DISTINCT FROM role_oid
                    OR acl.privilege_type IS DISTINCT FROM 'USAGE'
                    OR acl.is_grantable IS DISTINCT FROM FALSE
               )
            UNION ALL
            SELECT format(
                       'relation %s.%s privilege %s',
                       nsp.nspname,
                       rel.relname,
                       acl.privilege_type
                   )
              FROM pg_class AS rel
              JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
              CROSS JOIN LATERAL aclexplode(rel.relacl) AS acl
             WHERE rel.relowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'column %s.%s.%s privilege %s',
                       nsp.nspname,
                       rel.relname,
                       att.attname,
                       acl.privilege_type
                   )
              FROM pg_attribute AS att
              JOIN pg_class AS rel ON rel.oid = att.attrelid
              JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
              CROSS JOIN LATERAL aclexplode(att.attacl) AS acl
             WHERE rel.relowner IS DISTINCT FROM owner_oid
               AND att.attnum > 0
               AND NOT att.attisdropped
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'routine %s privilege %s',
                       proc.oid::regprocedure,
                       acl.privilege_type
                   )
              FROM pg_proc AS proc
              CROSS JOIN LATERAL aclexplode(proc.proacl) AS acl
             WHERE proc.proowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'type %s.%s privilege %s',
                       nsp.nspname,
                       typ.typname,
                       acl.privilege_type
                   )
              FROM pg_type AS typ
              JOIN pg_namespace AS nsp ON nsp.oid = typ.typnamespace
              CROSS JOIN LATERAL aclexplode(typ.typacl) AS acl
             WHERE typ.typowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'language %s privilege %s',
                       lang.lanname,
                       acl.privilege_type
                   )
              FROM pg_language AS lang
              CROSS JOIN LATERAL aclexplode(lang.lanacl) AS acl
             WHERE lang.lanowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'tablespace %s privilege %s',
                       spc.spcname,
                       acl.privilege_type
                   )
              FROM pg_tablespace AS spc
              CROSS JOIN LATERAL aclexplode(spc.spcacl) AS acl
             WHERE spc.spcowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'foreign-data wrapper %s privilege %s',
                       fdw.fdwname,
                       acl.privilege_type
                   )
              FROM pg_foreign_data_wrapper AS fdw
              CROSS JOIN LATERAL aclexplode(fdw.fdwacl) AS acl
             WHERE fdw.fdwowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'foreign server %s privilege %s',
                       srv.srvname,
                       acl.privilege_type
                   )
              FROM pg_foreign_server AS srv
              CROSS JOIN LATERAL aclexplode(srv.srvacl) AS acl
             WHERE srv.srvowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'large object %s privilege %s',
                       lom.oid,
                       acl.privilege_type
                   )
              FROM pg_largeobject_metadata AS lom
              CROSS JOIN LATERAL aclexplode(lom.lomacl) AS acl
             WHERE lom.lomowner IS DISTINCT FROM owner_oid
               AND acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'parameter %s privilege %s',
                       par.parname,
                       acl.privilege_type
                   )
              FROM pg_parameter_acl AS par
              CROSS JOIN LATERAL aclexplode(par.paracl) AS acl
             WHERE acl.grantee = role_oid
      ) AS hit
     LIMIT 1;
    IF foreign_grant IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has a direct privilege on an object not owned by sjv_owner (%)',
            foreign_grant
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

DO $$
DECLARE
    rec record;
    owner_oid oid;
BEGIN
    SELECT oid INTO owner_oid FROM pg_roles WHERE rolname = 'sjv_owner';

    FOR rec IN
        SELECT nsp.nspname, rel.relname, rel.relkind
          FROM pg_class AS rel
          JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
         WHERE rel.relowner = owner_oid
           AND rel.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
           AND nsp.nspname NOT IN ('pg_catalog', 'information_schema')
    LOOP
        IF rec.relkind = 'S' THEN
            EXECUTE format(
                'REVOKE ALL ON SEQUENCE %I.%I FROM sjv_decode_d5',
                rec.nspname,
                rec.relname
            );
        ELSE
            EXECUTE format(
                'REVOKE ALL ON TABLE %I.%I FROM sjv_decode_d5',
                rec.nspname,
                rec.relname
            );
        END IF;
    END LOOP;

    -- Table-level REVOKE does not remove separately granted column privileges.
    FOR rec IN
        SELECT DISTINCT
               nsp.nspname,
               rel.relname,
               att.attname,
               acl.privilege_type
          FROM pg_attribute AS att
          JOIN pg_class AS rel ON rel.oid = att.attrelid
          JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
          CROSS JOIN LATERAL aclexplode(att.attacl) AS acl
         WHERE rel.relowner = owner_oid
           AND att.attnum > 0
           AND NOT att.attisdropped
           AND acl.grantee = 'sjv_decode_d5'::regrole
           AND acl.privilege_type IN ('SELECT', 'INSERT', 'UPDATE', 'REFERENCES')
           AND nsp.nspname NOT IN ('pg_catalog', 'information_schema')
    LOOP
        EXECUTE format(
            'REVOKE %s (%I) ON TABLE %I.%I FROM sjv_decode_d5',
            rec.privilege_type,
            rec.attname,
            rec.nspname,
            rec.relname
        );
    END LOOP;

    FOR rec IN
        SELECT proc.oid, proc.prokind
          FROM pg_proc AS proc
          JOIN pg_namespace AS nsp ON nsp.oid = proc.pronamespace
         WHERE proc.proowner = owner_oid
           AND nsp.nspname NOT IN ('pg_catalog', 'information_schema')
    LOOP
        IF rec.prokind = 'p' THEN
            EXECUTE format(
                'REVOKE ALL ON PROCEDURE %s FROM sjv_decode_d5',
                rec.oid::regprocedure
            );
        ELSE
            EXECUTE format(
                'REVOKE ALL ON FUNCTION %s FROM sjv_decode_d5',
                rec.oid::regprocedure
            );
        END IF;
    END LOOP;

    FOR rec IN
        SELECT nsp.nspname, typ.typname
          FROM pg_type AS typ
          JOIN pg_namespace AS nsp ON nsp.oid = typ.typnamespace
          CROSS JOIN LATERAL aclexplode(typ.typacl) AS acl
         WHERE typ.typowner = owner_oid
           AND acl.grantee = 'sjv_decode_d5'::regrole
           AND nsp.nspname NOT IN ('pg_catalog', 'information_schema')
    LOOP
        EXECUTE format(
            'REVOKE ALL ON TYPE %I.%I FROM sjv_decode_d5',
            rec.nspname,
            rec.typname
        );
    END LOOP;

    FOR rec IN
        SELECT lang.lanname
          FROM pg_language AS lang
          CROSS JOIN LATERAL aclexplode(lang.lanacl) AS acl
         WHERE lang.lanowner = owner_oid
           AND acl.grantee = 'sjv_decode_d5'::regrole
    LOOP
        EXECUTE format(
            'REVOKE ALL ON LANGUAGE %I FROM sjv_decode_d5',
            rec.lanname
        );
    END LOOP;

    FOR rec IN
        SELECT spc.spcname
          FROM pg_tablespace AS spc
          CROSS JOIN LATERAL aclexplode(spc.spcacl) AS acl
         WHERE spc.spcowner = owner_oid
           AND acl.grantee = 'sjv_decode_d5'::regrole
    LOOP
        EXECUTE format(
            'REVOKE ALL ON TABLESPACE %I FROM sjv_decode_d5',
            rec.spcname
        );
    END LOOP;

    FOR rec IN
        SELECT fdw.fdwname
          FROM pg_foreign_data_wrapper AS fdw
          CROSS JOIN LATERAL aclexplode(fdw.fdwacl) AS acl
         WHERE fdw.fdwowner = owner_oid
           AND acl.grantee = 'sjv_decode_d5'::regrole
    LOOP
        EXECUTE format(
            'REVOKE ALL ON FOREIGN DATA WRAPPER %I FROM sjv_decode_d5',
            rec.fdwname
        );
    END LOOP;

    FOR rec IN
        SELECT srv.srvname
          FROM pg_foreign_server AS srv
          CROSS JOIN LATERAL aclexplode(srv.srvacl) AS acl
         WHERE srv.srvowner = owner_oid
           AND acl.grantee = 'sjv_decode_d5'::regrole
    LOOP
        EXECUTE format(
            'REVOKE ALL ON FOREIGN SERVER %I FROM sjv_decode_d5',
            rec.srvname
        );
    END LOOP;

    FOR rec IN
        SELECT lom.oid
          FROM pg_largeobject_metadata AS lom
          CROSS JOIN LATERAL aclexplode(lom.lomacl) AS acl
         WHERE lom.lomowner = owner_oid
           AND acl.grantee = 'sjv_decode_d5'::regrole
    LOOP
        EXECUTE format(
            'REVOKE ALL ON LARGE OBJECT %s FROM sjv_decode_d5',
            rec.oid
        );
    END LOOP;

    FOR rec IN
        SELECT db.datname
          FROM pg_database AS db
         WHERE db.datdba = owner_oid
           AND db.datname IS DISTINCT FROM current_database()
    LOOP
        EXECUTE format(
            'REVOKE ALL ON DATABASE %I FROM sjv_decode_d5',
            rec.datname
        );
    END LOOP;

    FOR rec IN
        SELECT nsp.nspname
          FROM pg_namespace AS nsp
         WHERE nsp.nspowner = owner_oid
           AND nsp.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
    LOOP
        EXECUTE format(
            'REVOKE ALL ON SCHEMA %I FROM sjv_decode_d5',
            rec.nspname
        );
    END LOOP;
    -- public is owned by pg_database_owner. sjv_owner may revoke D5 there
    -- as the database owner, then the later GRANT restores only USAGE.
    EXECUTE 'REVOKE ALL ON SCHEMA public FROM sjv_decode_d5';
    EXECUTE format(
        'REVOKE ALL ON DATABASE %I FROM sjv_decode_d5',
        current_database()
    );
END
$$;

REVOKE ALL ON TABLE public.meter_aes_keys FROM sjv_decode_d5;
REVOKE ALL ON TABLE public.decode_queue FROM sjv_decode_d5;
REVOKE ALL ON TABLE public.meter_readings FROM sjv_decode_d5;
REVOKE ALL ON TABLE public.reading_provenance FROM sjv_decode_d5;
REVOKE ALL ON TABLE public.meter_hca_telegram_frames FROM sjv_decode_d5;
REVOKE ALL ON TABLE public.meter_hca_telegram_snapshots FROM sjv_decode_d5;
REVOKE ALL ON TABLE public.meter_hca_monthly_history FROM sjv_decode_d5;

REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_insert(bigint, bytea, timestamptz, text, text, bytea)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_document_validity(bigint, timestamptz)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_rotate(bigint, bytea, timestamptz, bytea)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_for_time(bigint, timestamptz, text, integer)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_replay_mac(bigint)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_open_meta(bigint)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_raw_telegram_capture_time(bigint, date)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_for_raw_telegram(bigint, date)
    FROM sjv_decode_d5;

DO $$
BEGIN
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO sjv_decode_d5',
        current_database()
    );
END
$$;
GRANT USAGE ON SCHEMA public TO sjv_decode_d5;

GRANT SELECT (
    id, partition_month, meter_id, canonical_frame, anchor_at, time_source,
    decode_status
) ON TABLE public.raw_telegrams TO sjv_decode_d5;

GRANT SELECT (
    id, driver, wmbus_id, manufacturer_code, medium
) ON TABLE public.meters TO sjv_decode_d5;

GRANT EXECUTE ON FUNCTION public.sjv_meter_aes_key_for_raw_telegram(bigint, date)
    TO sjv_decode_d5;

DO $$
DECLARE
    role_oid oid;
    unexpected text;
    public_missing text;
BEGIN
    SELECT oid INTO role_oid FROM pg_roles WHERE rolname = 'sjv_decode_d5';

    SELECT acl.privilege_type INTO unexpected
      FROM pg_database AS db
      CROSS JOIN LATERAL aclexplode(
          coalesce(db.datacl, acldefault('d', db.datdba))
      ) AS acl
     WHERE db.datname = current_database()
       AND acl.grantee = role_oid
       AND (
           acl.privilege_type IS DISTINCT FROM 'CONNECT'
           OR acl.is_grantable
       )
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has unexpected database privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_database AS db
          CROSS JOIN LATERAL aclexplode(
              coalesce(db.datacl, acldefault('d', db.datdba))
          ) AS acl
         WHERE db.datname = current_database()
           AND acl.grantee = role_oid
           AND acl.privilege_type = 'CONNECT'
           AND NOT acl.is_grantable
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 is missing CONNECT'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT db.datname || ':' || acl.privilege_type INTO unexpected
      FROM pg_database AS db
      CROSS JOIN LATERAL aclexplode(db.datacl) AS acl
     WHERE db.datname IS DISTINCT FROM current_database()
       AND acl.grantee = role_oid
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has a direct privilege on another database %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT nsp.nspname || ':' || acl.privilege_type INTO unexpected
      FROM pg_namespace AS nsp
      CROSS JOIN LATERAL aclexplode(
          coalesce(nsp.nspacl, acldefault('n', nsp.nspowner))
      ) AS acl
     WHERE acl.grantee = role_oid
       AND NOT (
           nsp.nspname = 'public'
           AND acl.privilege_type = 'USAGE'
           AND NOT acl.is_grantable
       )
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has unexpected schema privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_namespace AS nsp
          CROSS JOIN LATERAL aclexplode(
              coalesce(nsp.nspacl, acldefault('n', nsp.nspowner))
          ) AS acl
         WHERE nsp.nspname = 'public'
           AND acl.grantee = role_oid
           AND acl.privilege_type = 'USAGE'
           AND NOT acl.is_grantable
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 is missing USAGE on schema public'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT nsp.nspname || '.' || rel.relname || ':' || acl.privilege_type
      INTO unexpected
      FROM pg_class AS rel
      JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
      CROSS JOIN LATERAL aclexplode(rel.relacl) AS acl
     WHERE acl.grantee = role_oid
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has unexpected table-level privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT nsp.nspname || '.' || rel.relname || '.' || att.attname
           || ':' || acl.privilege_type
      INTO unexpected
      FROM pg_attribute AS att
      JOIN pg_class AS rel ON rel.oid = att.attrelid
      JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
      CROSS JOIN LATERAL aclexplode(att.attacl) AS acl
     WHERE acl.grantee = role_oid
       AND NOT (
           acl.privilege_type = 'SELECT'
           AND NOT acl.is_grantable
           AND (
               (
                   nsp.nspname = 'public'
                   AND rel.relname = 'raw_telegrams'
                   AND att.attname IN (
                       'id', 'partition_month', 'meter_id', 'canonical_frame',
                       'anchor_at', 'time_source', 'decode_status'
                   )
               )
               OR (
                   nsp.nspname = 'public'
                   AND rel.relname = 'meters'
                   AND att.attname IN (
                       'id', 'driver', 'wmbus_id', 'manufacturer_code', 'medium'
                   )
               )
           )
       )
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has unexpected column privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;
    IF (
        SELECT count(*)
          FROM pg_attribute AS att
          JOIN pg_class AS rel ON rel.oid = att.attrelid
          JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
          CROSS JOIN LATERAL aclexplode(att.attacl) AS acl
         WHERE acl.grantee = role_oid
           AND acl.privilege_type = 'SELECT'
           AND NOT acl.is_grantable
           AND nsp.nspname = 'public'
           AND (
               (
                   rel.relname = 'raw_telegrams'
                   AND att.attname IN (
                       'id', 'partition_month', 'meter_id', 'canonical_frame',
                       'anchor_at', 'time_source', 'decode_status'
                   )
               )
               OR (
                   rel.relname = 'meters'
                   AND att.attname IN (
                       'id', 'driver', 'wmbus_id', 'manufacturer_code', 'medium'
                   )
               )
           )
    ) <> 12 THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 is missing an approved column SELECT'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT proc.oid::regprocedure::text || ':' || acl.privilege_type
      INTO unexpected
      FROM pg_proc AS proc
      CROSS JOIN LATERAL aclexplode(proc.proacl) AS acl
     WHERE acl.grantee = role_oid
       AND NOT (
           proc.oid = 'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)'::regprocedure
           AND acl.privilege_type = 'EXECUTE'
           AND NOT acl.is_grantable
       )
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has unexpected routine privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_proc AS proc
          CROSS JOIN LATERAL aclexplode(proc.proacl) AS acl
         WHERE proc.oid = 'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)'::regprocedure
           AND acl.grantee = role_oid
           AND acl.privilege_type = 'EXECUTE'
           AND NOT acl.is_grantable
    ) THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 is missing EXECUTE on the AES lookup function'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT hit.detail INTO unexpected
      FROM (
            SELECT format(
                       'type %s.%s privilege %s',
                       nsp.nspname,
                       typ.typname,
                       acl.privilege_type
                   ) AS detail
              FROM pg_type AS typ
              JOIN pg_namespace AS nsp ON nsp.oid = typ.typnamespace
              CROSS JOIN LATERAL aclexplode(typ.typacl) AS acl
             WHERE acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'language %s privilege %s',
                       lang.lanname,
                       acl.privilege_type
                   )
              FROM pg_language AS lang
              CROSS JOIN LATERAL aclexplode(lang.lanacl) AS acl
             WHERE acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'tablespace %s privilege %s',
                       spc.spcname,
                       acl.privilege_type
                   )
              FROM pg_tablespace AS spc
              CROSS JOIN LATERAL aclexplode(spc.spcacl) AS acl
             WHERE acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'foreign-data wrapper %s privilege %s',
                       fdw.fdwname,
                       acl.privilege_type
                   )
              FROM pg_foreign_data_wrapper AS fdw
              CROSS JOIN LATERAL aclexplode(fdw.fdwacl) AS acl
             WHERE acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'foreign server %s privilege %s',
                       srv.srvname,
                       acl.privilege_type
                   )
              FROM pg_foreign_server AS srv
              CROSS JOIN LATERAL aclexplode(srv.srvacl) AS acl
             WHERE acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'large object %s privilege %s',
                       lom.oid,
                       acl.privilege_type
                   )
              FROM pg_largeobject_metadata AS lom
              CROSS JOIN LATERAL aclexplode(lom.lomacl) AS acl
             WHERE acl.grantee = role_oid
            UNION ALL
            SELECT format(
                       'parameter %s privilege %s',
                       par.parname,
                       acl.privilege_type
                   )
              FROM pg_parameter_acl AS par
              CROSS JOIN LATERAL aclexplode(par.paracl) AS acl
             WHERE acl.grantee = role_oid
      ) AS hit
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: sjv_decode_d5 has unexpected direct privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT proc.oid::regprocedure::text INTO public_missing
      FROM pg_proc AS proc
     WHERE proc.oid IN (
            'public.sjv_ingest_fragment_set_status()'::regprocedure,
            'public.sjv_ingest_fragment_delivery_role()'::regprocedure,
            'public.sjv_meter_readings_protect()'::regprocedure,
            'public.sjv_meter_daily_values_reading_ok()'::regprocedure,
            'public.sjv_esp_payload_item_esp_queue_v1()'::regprocedure
       )
       AND NOT EXISTS (
            SELECT 1
              FROM aclexplode(
                  coalesce(proc.proacl, acldefault('f', proc.proowner))
              ) AS acl
             WHERE acl.grantee = 0
               AND acl.privilege_type = 'EXECUTE'
       )
     LIMIT 1;
    IF public_missing IS NOT NULL THEN
        RAISE EXCEPTION
            '0042: PUBLIC EXECUTE is missing on trigger function %',
            public_missing
            USING ERRCODE = 'check_violation';
    END IF;
    IF (
        SELECT count(*)
          FROM pg_proc AS proc
         WHERE proc.oid IN (
                'public.sjv_ingest_fragment_set_status()'::regprocedure,
                'public.sjv_ingest_fragment_delivery_role()'::regprocedure,
                'public.sjv_meter_readings_protect()'::regprocedure,
                'public.sjv_meter_daily_values_reading_ok()'::regprocedure,
                'public.sjv_esp_payload_item_esp_queue_v1()'::regprocedure
           )
    ) <> 5 THEN
        RAISE EXCEPTION
            '0042: expected five PUBLIC trigger functions are missing'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

RESET ROLE;
