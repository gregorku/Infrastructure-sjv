-- 0043: D5 allowlist and restricted SECURITY DEFINER lookup.
-- Runs as sjv_owner. Production worker keeps EXECUTE on the general
-- AES lookup. D5 loses table SELECT and the general lookup.
-- Default ACLs are not rewritten. Allowlist writes stay with sjv_owner.

CREATE TABLE IF NOT EXISTS public.sjv_decode_d5_telegram_allowlist (
    raw_telegram_id bigint NOT NULL,
    meter_id bigint NOT NULL,
    wmbus_id text NOT NULL,
    driver text NOT NULL,
    access_number smallint NOT NULL,
    expected_year integer NOT NULL,
    CONSTRAINT pk_sjv_decode_d5_telegram_allowlist PRIMARY KEY (raw_telegram_id),
    CONSTRAINT ck_sjv_decode_d5_allowlist_ids
        CHECK (raw_telegram_id IN (3082, 7447)),
    CONSTRAINT ck_sjv_decode_d5_allowlist_meter
        CHECK (meter_id = 75),
    CONSTRAINT ck_sjv_decode_d5_allowlist_wmbus
        CHECK (wmbus_id = '21771942'),
    CONSTRAINT ck_sjv_decode_d5_allowlist_driver
        CHECK (driver = 'sontex868'),
    CONSTRAINT ck_sjv_decode_d5_allowlist_access
        CHECK (
            (raw_telegram_id = 3082 AND access_number = 13 AND expected_year = 2026)
            OR (raw_telegram_id = 7447 AND access_number = 22 AND expected_year = 2027)
        )
);

ALTER TABLE public.sjv_decode_d5_telegram_allowlist OWNER TO sjv_owner;

INSERT INTO public.sjv_decode_d5_telegram_allowlist (
    raw_telegram_id, meter_id, wmbus_id, driver, access_number, expected_year
) VALUES
    (3082, 75, '21771942', 'sontex868', 13, 2026),
    (7447, 75, '21771942', 'sontex868', 22, 2027)
ON CONFLICT (raw_telegram_id) DO NOTHING;

DO $$
BEGIN
    IF (
        SELECT count(*) FROM public.sjv_decode_d5_telegram_allowlist
    ) <> 2 THEN
        RAISE EXCEPTION
            '0043: D5 allowlist must contain exactly the two approved telegrams'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.sjv_decode_d5_telegram_allowlist
         WHERE raw_telegram_id = 3082
           AND meter_id = 75
           AND wmbus_id = '21771942'
           AND driver = 'sontex868'
           AND access_number = 13
           AND expected_year = 2026
    ) OR NOT EXISTS (
        SELECT 1
          FROM public.sjv_decode_d5_telegram_allowlist
         WHERE raw_telegram_id = 7447
           AND meter_id = 75
           AND wmbus_id = '21771942'
           AND driver = 'sontex868'
           AND access_number = 22
           AND expected_year = 2027
    ) THEN
        RAISE EXCEPTION
            '0043: D5 allowlist rows do not match the approved identity'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION public.sjv_decode_d5_access_number(p_frame bytea)
RETURNS integer
LANGUAGE plpgsql
IMMUTABLE
SET search_path = public, pg_temp
AS $$
DECLARE
    ci_field integer;
BEGIN
    IF p_frame IS NULL OR octet_length(p_frame) < 12 THEN
        RETURN NULL;
    END IF;
    ci_field := get_byte(p_frame, 10);
    IF ci_field IN (114, 91, 124) THEN
        IF octet_length(p_frame) <= 15 THEN
            RETURN NULL;
        END IF;
        RETURN get_byte(p_frame, 15);
    END IF;
    RETURN get_byte(p_frame, 11);
END;
$$;

CREATE OR REPLACE FUNCTION public.sjv_decode_d5_require_telegram(
    p_raw_telegram_id bigint,
    p_partition_month date
)
RETURNS TABLE (
    raw_telegram_id bigint,
    partition_month date,
    meter_id bigint,
    canonical_frame bytea,
    access_number integer,
    driver text,
    wmbus_id text,
    manufacturer_code text,
    medium text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    allowed public.sjv_decode_d5_telegram_allowlist%ROWTYPE;
    telegram_meter_id bigint;
    telegram_frame bytea;
    telegram_access integer;
    frame_access integer;
    meter_driver text;
    meter_wmbus text;
    meter_manufacturer text;
    meter_medium text;
BEGIN
    IF current_setting('transaction_read_only') IS DISTINCT FROM 'on' THEN
        RAISE EXCEPTION 'sjv_decode_d5: read-only transaction is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_raw_telegram_id IS NULL OR p_raw_telegram_id <= 0
       OR p_partition_month IS NULL THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram id and month are required'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT *
      INTO allowed
      FROM public.sjv_decode_d5_telegram_allowlist AS allowlist
     WHERE allowlist.raw_telegram_id = p_raw_telegram_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram is not allowlisted'
            USING ERRCODE = 'no_data_found';
    END IF;

    SELECT t.meter_id, t.canonical_frame, t.access_number
      INTO telegram_meter_id, telegram_frame, telegram_access
      FROM public.raw_telegrams AS t
     WHERE t.id = p_raw_telegram_id
       AND t.partition_month = p_partition_month;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram not found'
            USING ERRCODE = 'no_data_found';
    END IF;
    IF EXTRACT(YEAR FROM p_partition_month)::integer
       IS DISTINCT FROM allowed.expected_year THEN
        RAISE EXCEPTION 'sjv_decode_d5: partition mismatch'
            USING ERRCODE = 'check_violation';
    END IF;
    IF telegram_meter_id IS DISTINCT FROM allowed.meter_id THEN
        RAISE EXCEPTION 'sjv_decode_d5: identity mismatch'
            USING ERRCODE = 'check_violation';
    END IF;
    IF telegram_frame IS NULL OR octet_length(telegram_frame) <> 191 THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram not found'
            USING ERRCODE = 'check_violation';
    END IF;

    frame_access := public.sjv_decode_d5_access_number(telegram_frame);
    IF frame_access IS NULL
       OR frame_access IS DISTINCT FROM allowed.access_number
       OR telegram_access IS DISTINCT FROM allowed.access_number THEN
        RAISE EXCEPTION 'sjv_decode_d5: access number mismatch'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT m.driver, m.wmbus_id, m.manufacturer_code, m.medium
      INTO meter_driver, meter_wmbus, meter_manufacturer, meter_medium
      FROM public.meters AS m
     WHERE m.id = allowed.meter_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sjv_decode_d5: identity mismatch'
            USING ERRCODE = 'check_violation';
    END IF;
    IF btrim(meter_driver) IS DISTINCT FROM allowed.driver
       OR btrim(meter_wmbus) IS DISTINCT FROM allowed.wmbus_id THEN
        RAISE EXCEPTION 'sjv_decode_d5: identity mismatch'
            USING ERRCODE = 'check_violation';
    END IF;

    raw_telegram_id := p_raw_telegram_id;
    partition_month := p_partition_month;
    meter_id := allowed.meter_id;
    canonical_frame := telegram_frame;
    access_number := allowed.access_number;
    driver := meter_driver;
    wmbus_id := meter_wmbus;
    manufacturer_code := meter_manufacturer;
    medium := meter_medium;
    RETURN NEXT;
END;
$$;

CREATE OR REPLACE FUNCTION public.sjv_decode_d5_load_telegram(
    p_raw_telegram_id bigint
)
RETURNS TABLE (
    raw_telegram_id bigint,
    partition_month date,
    meter_id bigint,
    canonical_frame bytea,
    access_number integer,
    driver text,
    wmbus_id text,
    manufacturer_code text,
    medium text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    found_month date;
    found_count integer;
BEGIN
    IF current_setting('transaction_read_only') IS DISTINCT FROM 'on' THEN
        RAISE EXCEPTION 'sjv_decode_d5: read-only transaction is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_raw_telegram_id IS NULL OR p_raw_telegram_id <= 0 THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram id is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.sjv_decode_d5_telegram_allowlist AS allowlist
         WHERE allowlist.raw_telegram_id = p_raw_telegram_id
    ) THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram is not allowlisted'
            USING ERRCODE = 'no_data_found';
    END IF;

    SELECT count(*), min(t.partition_month)
      INTO found_count, found_month
      FROM public.raw_telegrams AS t
     WHERE t.id = p_raw_telegram_id;
    IF found_count IS DISTINCT FROM 1 OR found_month IS NULL THEN
        RAISE EXCEPTION 'sjv_decode_d5: telegram not found'
            USING ERRCODE = 'no_data_found';
    END IF;

    RETURN QUERY
    SELECT required.raw_telegram_id,
           required.partition_month,
           required.meter_id,
           required.canonical_frame,
           required.access_number,
           required.driver,
           required.wmbus_id,
           required.manufacturer_code,
           required.medium
      FROM public.sjv_decode_d5_require_telegram(
          p_raw_telegram_id, found_month
      ) AS required;
END;
$$;

CREATE OR REPLACE FUNCTION public.sjv_decode_d5_aes_key_for_raw_telegram(
    p_raw_telegram_id bigint,
    p_partition_month date
)
RETURNS TABLE (
    key_id bigint,
    aes_key_enc bytea,
    valid_from timestamptz,
    valid_to timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    PERFORM 1
      FROM public.sjv_decode_d5_require_telegram(
          p_raw_telegram_id, p_partition_month
      );
    RETURN QUERY
    SELECT lookup.key_id, lookup.aes_key_enc, lookup.valid_from, lookup.valid_to
      FROM public.sjv_meter_aes_key_for_raw_telegram(
          p_raw_telegram_id, p_partition_month
      ) AS lookup;
END;
$$;

ALTER FUNCTION public.sjv_decode_d5_access_number(bytea) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_decode_d5_require_telegram(bigint, date) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_decode_d5_load_telegram(bigint) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_decode_d5_aes_key_for_raw_telegram(bigint, date)
    OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.sjv_decode_d5_telegram_allowlist FROM PUBLIC;
REVOKE ALL ON TABLE public.sjv_decode_d5_telegram_allowlist
    FROM sjv_readonly, sjv_api, sjv_collector, sjv_worker, sjv_maintenance,
         sjv_provision, sjv_decode_d5, pgbackrest;

REVOKE ALL ON FUNCTION public.sjv_decode_d5_access_number(bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_require_telegram(bigint, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_load_telegram(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_aes_key_for_raw_telegram(bigint, date)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_access_number(bytea)
    FROM sjv_decode_d5, sjv_worker, sjv_api, sjv_collector, sjv_readonly,
         sjv_maintenance, sjv_provision, pgbackrest;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_require_telegram(bigint, date)
    FROM sjv_decode_d5, sjv_worker, sjv_api, sjv_collector, sjv_readonly,
         sjv_maintenance, sjv_provision, pgbackrest;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_load_telegram(bigint)
    FROM sjv_worker, sjv_api, sjv_collector, sjv_readonly, sjv_maintenance,
         sjv_provision, pgbackrest;
REVOKE ALL ON FUNCTION public.sjv_decode_d5_aes_key_for_raw_telegram(bigint, date)
    FROM sjv_worker, sjv_api, sjv_collector, sjv_readonly, sjv_maintenance,
         sjv_provision, pgbackrest;

DO $$
DECLARE
    rec record;
    owner_oid oid;
BEGIN
    SELECT oid INTO owner_oid FROM pg_roles WHERE rolname = 'sjv_owner';
    IF current_user IS DISTINCT FROM 'sjv_owner' THEN
        RAISE EXCEPTION
            '0043: grants must run as sjv_owner'
            USING ERRCODE = 'check_violation';
    END IF;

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
END
$$;

REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_for_raw_telegram(bigint, date)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_raw_telegram_capture_time(bigint, date)
    FROM sjv_decode_d5;
REVOKE ALL ON FUNCTION public.sjv_meter_aes_key_for_time(bigint, timestamptz, text, integer)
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
GRANT EXECUTE ON FUNCTION public.sjv_decode_d5_load_telegram(bigint)
    TO sjv_decode_d5;
GRANT EXECUTE ON FUNCTION public.sjv_decode_d5_aes_key_for_raw_telegram(bigint, date)
    TO sjv_decode_d5;

DO $$
DECLARE
    role_oid oid;
    unexpected text;
BEGIN
    SELECT oid INTO role_oid FROM pg_roles WHERE rolname = 'sjv_decode_d5';

    IF EXISTS (
        SELECT 1
          FROM pg_auth_members AS membership
          JOIN pg_roles AS member ON member.oid = membership.member
         WHERE member.rolname = 'sjv_decode_d5'
    ) THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 is a member of another role'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_auth_members AS membership
          JOIN pg_roles AS granted ON granted.oid = membership.roleid
         WHERE granted.rolname = 'sjv_decode_d5'
    ) THEN
        RAISE EXCEPTION
            '0043: another role is a member of sjv_decode_d5'
            USING ERRCODE = 'check_violation';
    END IF;

    IF has_function_privilege(
        'sjv_worker',
        'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)',
        'EXECUTE'
    ) IS NOT TRUE THEN
        RAISE EXCEPTION
            '0043: sjv_worker lost EXECUTE on the general AES lookup'
            USING ERRCODE = 'check_violation';
    END IF;
    IF has_function_privilege(
        'sjv_worker',
        'public.sjv_raw_telegram_capture_time(bigint,date)',
        'EXECUTE'
    ) IS NOT TRUE THEN
        RAISE EXCEPTION
            '0043: sjv_worker lost EXECUTE on capture time'
            USING ERRCODE = 'check_violation';
    END IF;
    IF has_function_privilege(
        'sjv_decode_d5',
        'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 still has EXECUTE on the general AES lookup'
            USING ERRCODE = 'check_violation';
    END IF;
    IF has_table_privilege('sjv_decode_d5', 'public.raw_telegrams', 'SELECT')
       OR has_table_privilege('sjv_decode_d5', 'public.meters', 'SELECT')
       OR has_table_privilege('sjv_decode_d5', 'public.meter_aes_keys', 'SELECT')
       OR has_table_privilege('sjv_decode_d5', 'public.decode_queue', 'SELECT')
       OR has_table_privilege('sjv_decode_d5', 'public.meter_readings', 'SELECT')
       OR has_table_privilege('sjv_decode_d5', 'public.reading_provenance', 'SELECT')
       OR has_table_privilege(
            'sjv_decode_d5', 'public.sjv_decode_d5_telegram_allowlist', 'SELECT'
          ) THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 still has a forbidden table SELECT'
            USING ERRCODE = 'check_violation';
    END IF;
    IF has_column_privilege(
        'sjv_decode_d5', 'public.raw_telegrams', 'canonical_frame', 'SELECT'
    ) OR has_column_privilege(
        'sjv_decode_d5', 'public.meters', 'wmbus_id', 'SELECT'
    ) THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 still has a forbidden column SELECT'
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
            '0043: sjv_decode_d5 has unexpected table-level privilege %',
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
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 has unexpected column privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT proc.oid::regprocedure::text || ':' || acl.privilege_type
      INTO unexpected
      FROM pg_proc AS proc
      CROSS JOIN LATERAL aclexplode(proc.proacl) AS acl
     WHERE acl.grantee = role_oid
       AND NOT (
           acl.privilege_type = 'EXECUTE'
           AND NOT acl.is_grantable
           AND proc.oid IN (
               'public.sjv_decode_d5_load_telegram(bigint)'::regprocedure,
               'public.sjv_decode_d5_aes_key_for_raw_telegram(bigint,date)'::regprocedure
           )
       )
     LIMIT 1;
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 has unexpected routine privilege %',
            unexpected
            USING ERRCODE = 'check_violation';
    END IF;
    IF (
        SELECT count(*)
          FROM pg_proc AS proc
          CROSS JOIN LATERAL aclexplode(proc.proacl) AS acl
         WHERE acl.grantee = role_oid
           AND acl.privilege_type = 'EXECUTE'
           AND NOT acl.is_grantable
           AND proc.oid IN (
               'public.sjv_decode_d5_load_telegram(bigint)'::regprocedure,
               'public.sjv_decode_d5_aes_key_for_raw_telegram(bigint,date)'::regprocedure
           )
    ) <> 2 THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 is missing EXECUTE on the D5 functions'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_proc
         WHERE oid = 'public.sjv_decode_d5_aes_key_for_raw_telegram(bigint,date)'::regprocedure
           AND prosecdef
           AND proowner = 'sjv_owner'::regrole
           AND proconfig @> ARRAY['search_path=public, pg_temp']
    ) OR NOT EXISTS (
        SELECT 1
          FROM pg_proc
         WHERE oid = 'public.sjv_decode_d5_load_telegram(bigint)'::regprocedure
           AND prosecdef
           AND proowner = 'sjv_owner'::regrole
           AND proconfig @> ARRAY['search_path=public, pg_temp']
    ) THEN
        RAISE EXCEPTION
            '0043: D5 SECURITY DEFINER functions are not the approved set'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

RESET ROLE;
