-- 0033: sjv_api meter registry grants, meter row locks and meter.register
-- request_id uniqueness. Historical audit rows are not rewritten.
-- Diagnostics for after.id and missing meters rows are comments only; this
-- migration does not create or repair meters from audit history.
-- Fresh installs already have uq_audit_logs_meter_register_request_id from
-- 0024, which creates audit_logs from live metadata. Historical 0032
-- databases do not. Accept an existing index only after a catalog match.

-- Preflight. Stop before the unique index if historical meter.register
-- request_id values cannot support idempotent lookup.
-- require_request_id() stores Python str.strip() output. That removes the
-- characters below, not only ASCII space. PostgreSQL btrim(text) removes
-- only U+0020, so the preflight uses the Python whitespace set explicitly.
-- Historical rows are not rewritten.
DO $$
DECLARE
    py_strip_chars text :=
        chr(9) || chr(10) || chr(11) || chr(12) || chr(13) ||
        chr(28) || chr(29) || chr(30) || chr(31) || chr(32) ||
        chr(133) || chr(160) || chr(5760) ||
        chr(8192) || chr(8193) || chr(8194) || chr(8195) || chr(8196) ||
        chr(8197) || chr(8198) || chr(8199) || chr(8200) || chr(8201) ||
        chr(8202) || chr(8232) || chr(8233) || chr(8239) || chr(8287) ||
        chr(12288);
BEGIN
    IF EXISTS (
        SELECT 1
          FROM public.audit_logs
         WHERE action = 'meter.register'
           AND request_id IS NULL
    ) THEN
        RAISE EXCEPTION
            '0033 preflight: meter.register request_id is NULL'
            USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.audit_logs
         WHERE action = 'meter.register'
           AND request_id IS NOT NULL
           AND btrim(request_id, py_strip_chars) = ''
    ) THEN
        RAISE EXCEPTION
            '0033 preflight: meter.register request_id is empty'
            USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.audit_logs
         WHERE action = 'meter.register'
           AND request_id IS NOT NULL
           AND request_id <> btrim(request_id, py_strip_chars)
    ) THEN
        RAISE EXCEPTION
            '0033 preflight: meter.register request_id changes under Python strip'
            USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.audit_logs
         WHERE action = 'meter.register'
           AND request_id IS NOT NULL
         GROUP BY request_id
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION
            '0033 preflight: duplicate meter.register request_id'
            USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.audit_logs
         WHERE action = 'meter.register'
           AND request_id IS NOT NULL
         GROUP BY btrim(request_id, py_strip_chars)
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION
            '0033 preflight: duplicate meter.register request_id after Python strip'
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

-- Separate diagnostics, not used to stop the index and not used to repair data:
-- SELECT id, request_id, after
--   FROM public.audit_logs
--  WHERE action = 'meter.register'
--    AND (after IS NULL OR after->>'id' IS NULL OR btrim(after->>'id') = '');
-- SELECT id, request_id, after->>'id' AS after_id
--   FROM public.audit_logs
--  WHERE action = 'meter.register'
--    AND after ? 'id'
--    AND after->>'id' !~ '^[1-9][0-9]*$';
-- SELECT a.id AS audit_id, a.request_id, a.after->>'id' AS after_id
--   FROM public.audit_logs AS a
--   LEFT JOIN public.meters AS m
--     ON m.id = (a.after->>'id')::bigint
--  WHERE a.action = 'meter.register'
--    AND a.after->>'id' ~ '^[1-9][0-9]*$'
--    AND m.id IS NULL;

GRANT INSERT (
    manufacturer_code, wmbus_id, wmbus_version, wmbus_type,
    meter_key, driver, model, medium, primary_register, unit,
    aes_key_enc, dedup_window, max_flow_per_hour, status, note
) ON TABLE public.meters TO sjv_api;

GRANT SELECT (
    id, manufacturer_code, wmbus_id, wmbus_version, wmbus_type, meter_key,
    driver, model, medium, primary_register, unit, dedup_window,
    max_flow_per_hour, status, note
) ON TABLE public.meters TO sjv_api;

GRANT INSERT (meter_id, source_stream_id, external_id)
    ON TABLE public.meter_external_ids TO sjv_api;
GRANT SELECT (id, meter_id, source_stream_id, external_id)
    ON TABLE public.meter_external_ids TO sjv_api;

GRANT SELECT (id, code) ON TABLE public.source_streams TO sjv_api;

-- FOR UPDATE by meters.id. sjv_api has no UPDATE on meters, so the lock
-- runs as the owner and never reads AES columns.
CREATE FUNCTION public.sjv_registry_lock_meters(p_meter_ids bigint[])
RETURNS TABLE (
    meter_id bigint,
    status text,
    manufacturer_code text,
    wmbus_id text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    lock_id bigint;
    found_id bigint;
    found_status text;
    found_manufacturer text;
    found_wmbus text;
    requested_count integer;
BEGIN
    IF p_meter_ids IS NULL OR cardinality(p_meter_ids) = 0 THEN
        RAISE EXCEPTION 'sjv_registry_lock_meters: meter ids are required'
            USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM unnest(p_meter_ids) AS candidate(id)
         WHERE candidate.id IS NULL
            OR candidate.id <= 0
    ) THEN
        RAISE EXCEPTION 'sjv_registry_lock_meters: meter ids must be positive'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(DISTINCT candidate.id)
      INTO requested_count
      FROM unnest(p_meter_ids) AS candidate(id);

    FOR lock_id IN
        SELECT DISTINCT candidate.id
          FROM unnest(p_meter_ids) AS candidate(id)
         ORDER BY candidate.id
    LOOP
        SELECT m.id, m.status, btrim(m.manufacturer_code), btrim(m.wmbus_id)
          INTO found_id, found_status, found_manufacturer, found_wmbus
          FROM public.meters AS m
         WHERE m.id = lock_id
         FOR UPDATE OF m;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'sjv_registry_lock_meters: meter % not found', lock_id
                USING ERRCODE = 'no_data_found';
        END IF;

        meter_id := found_id;
        status := found_status;
        manufacturer_code := found_manufacturer;
        wmbus_id := found_wmbus;
        RETURN NEXT;
    END LOOP;

    IF requested_count IS NULL OR requested_count = 0 THEN
        RAISE EXCEPTION 'sjv_registry_lock_meters: meter ids are required'
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

ALTER FUNCTION public.sjv_registry_lock_meters(bigint[]) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION public.sjv_registry_lock_meters(bigint[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.sjv_registry_lock_meters(bigint[]) TO sjv_api;

-- Dual path for the unique index:
--   historical 0032: index is absent, create it;
--   fresh 0024 metadata: index already exists, accept it only on exact match.
-- Do not use CREATE INDEX IF NOT EXISTS. A same-name object is never enough.
--
-- PostgreSQL 19 stores the predicate in pg_index.indpred as internal
-- pg_node_tree data and exposes no public SQL walker for that tree.
-- The approved semantics are therefore proven by re-parsing the approved
-- SQL as canonical partial indexes on a temporary table whose action and
-- request_id types and collations match public.audit_logs, then requiring
-- exact pg_get_expr(..., false) equality. Reversed AND order is accepted.
-- Any other deparsed form is rejected.
--
-- PostgreSQL 19 catalogs do not record which statement created a relation.
-- A matching definition, including a matching guard, therefore cannot prove
-- origin. Before the validator exists, helper names must be absent. The
-- transaction-local phase then distinguishes the first creation from the
-- later verification in the same transaction.
DO $canon_origin_gate$
BEGIN
    IF to_regclass('pg_temp.sjv_0033_pred_canon') IS NOT NULL
       OR to_regclass('pg_temp.sjv_0033_pred_canon_fwd') IS NOT NULL
       OR to_regclass('pg_temp.sjv_0033_pred_canon_rev') IS NOT NULL
       OR to_regclass('pg_temp.sjv_0033_pred_guard') IS NOT NULL THEN
        RAISE EXCEPTION
            '0033 preflight: canonical helper objects already exist before validation (canon=%, fwd=%, rev=%, guard=%)',
            to_regclass('pg_temp.sjv_0033_pred_canon') IS NOT NULL,
            to_regclass('pg_temp.sjv_0033_pred_canon_fwd') IS NOT NULL,
            to_regclass('pg_temp.sjv_0033_pred_canon_rev') IS NOT NULL,
            to_regclass('pg_temp.sjv_0033_pred_guard') IS NOT NULL;
    END IF;
    PERFORM set_config('sjv.canon_0033_phase', 'ready', true);
END
$canon_origin_gate$;

CREATE FUNCTION pg_temp.sjv_0033_validate_meter_register_index(p_stage text)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $validate$
DECLARE
    table_oid oid;
    index_oid oid;
    index_schema name;
    index_relkind "char";
    table_schema name;
    table_name name;
    indrelid oid;
    indisunique boolean;
    indisvalid boolean;
    indisready boolean;
    indislive boolean;
    indnkeyatts smallint;
    indnatts smallint;
    indexprs pg_node_tree;
    indpred pg_node_tree;
    indkey int2vector;
    indclass oidvector;
    indcollation oidvector;
    indoption int2vector;
    amname name;
    request_id_attnum smallint;
    request_id_typid oid;
    request_id_attcollation oid;
    resolved_typid oid;
    type_kind "char";
    type_base oid;
    btree_amoid oid;
    default_opclass_count integer;
    expected_opclass_oid oid;
    expected_opcname name;
    expected_opcintype oid;
    expected_opcdefault boolean;
    expected_opcfamily name;
    expected_opclass_am name;
    actual_opclass_oid oid;
    actual_opcname name;
    actual_opcintype oid;
    actual_opcdefault boolean;
    actual_opcfamily name;
    actual_opclass_am name;
    actual_indcollation oid;
    actual_indoption smallint;
    action_attnum smallint;
    action_typid oid;
    action_typmod integer;
    action_attcollation oid;
    request_id_typmod integer;
    action_type text;
    request_id_type text;
    action_collation text;
    request_id_collation text;
    action_def text;
    request_id_def text;
    canon_oid oid;
    canon_fwd_oid oid;
    canon_rev_oid oid;
    guard_oid oid;
    helper_count integer;
    actual_pred text;
    approved_pred_fwd text;
    approved_pred_rev text;
    saved_pred_fwd text;
    saved_pred_rev text;
    canon_phase text;
    failed text := '';
BEGIN
    table_oid := to_regclass('public.audit_logs');
    IF table_oid IS NULL THEN
        RAISE EXCEPTION '%: public.audit_logs is missing', p_stage;
    END IF;

    SELECT
        index_class.oid,
        index_ns.nspname,
        index_class.relkind
      INTO index_oid, index_schema, index_relkind
      FROM pg_class AS index_class
      JOIN pg_namespace AS index_ns ON index_ns.oid = index_class.relnamespace
     WHERE index_ns.nspname = 'public'
       AND index_class.relname = 'uq_audit_logs_meter_register_request_id';

    IF index_oid IS NULL THEN
        RAISE EXCEPTION
            '%: index public.uq_audit_logs_meter_register_request_id is missing',
            p_stage;
    END IF;

    SELECT
        table_ns.nspname,
        table_class.relname,
        index_data.indrelid,
        index_data.indisunique,
        index_data.indisvalid,
        index_data.indisready,
        index_data.indislive,
        index_data.indnkeyatts,
        index_data.indnatts,
        index_data.indexprs,
        index_data.indpred,
        index_data.indkey,
        index_data.indclass,
        index_data.indcollation,
        index_data.indoption,
        access_method.amname
      INTO
        table_schema,
        table_name,
        indrelid,
        indisunique,
        indisvalid,
        indisready,
        indislive,
        indnkeyatts,
        indnatts,
        indexprs,
        indpred,
        indkey,
        indclass,
        indcollation,
        indoption,
        amname
      FROM pg_class AS index_class
      LEFT JOIN pg_index AS index_data ON index_data.indexrelid = index_class.oid
      LEFT JOIN pg_class AS table_class ON table_class.oid = index_data.indrelid
      LEFT JOIN pg_namespace AS table_ns ON table_ns.oid = table_class.relnamespace
      LEFT JOIN pg_am AS access_method ON access_method.oid = index_class.relam
     WHERE index_class.oid = index_oid;

    SELECT
        attribute_data.attnum,
        attribute_data.atttypid,
        attribute_data.attcollation
      INTO request_id_attnum, request_id_typid, request_id_attcollation
      FROM pg_attribute AS attribute_data
     WHERE attribute_data.attrelid = table_oid
       AND attribute_data.attname = 'request_id'
       AND attribute_data.attnum > 0
       AND NOT attribute_data.attisdropped;

    SELECT attribute_data.attnum
      INTO action_attnum
      FROM pg_attribute AS attribute_data
     WHERE attribute_data.attrelid = table_oid
       AND attribute_data.attname = 'action'
       AND attribute_data.attnum > 0
       AND NOT attribute_data.attisdropped;

    SELECT access_method.oid
      INTO btree_amoid
      FROM pg_am AS access_method
     WHERE access_method.amname = 'btree';

    resolved_typid := request_id_typid;
    WHILE resolved_typid IS NOT NULL LOOP
        SELECT type_data.typtype, type_data.typbasetype
          INTO type_kind, type_base
          FROM pg_type AS type_data
         WHERE type_data.oid = resolved_typid;
        IF NOT FOUND OR type_kind IS DISTINCT FROM 'd' THEN
            EXIT;
        END IF;
        IF type_base IS NULL OR type_base = resolved_typid THEN
            resolved_typid := NULL;
            EXIT;
        END IF;
        resolved_typid := type_base;
    END LOOP;

    SELECT count(*)
      INTO default_opclass_count
      FROM pg_opclass AS opclass
      JOIN pg_am AS access_method ON access_method.oid = opclass.opcmethod
     WHERE access_method.amname = 'btree'
       AND opclass.opcdefault
       AND opclass.opcintype = resolved_typid;

    IF default_opclass_count = 1 THEN
        SELECT
            opclass.oid,
            opclass.opcname,
            opclass.opcintype,
            opclass.opcdefault,
            opfamily.opfname,
            access_method.amname
          INTO
            expected_opclass_oid,
            expected_opcname,
            expected_opcintype,
            expected_opcdefault,
            expected_opcfamily,
            expected_opclass_am
          FROM pg_opclass AS opclass
          JOIN pg_am AS access_method ON access_method.oid = opclass.opcmethod
          JOIN pg_opfamily AS opfamily ON opfamily.oid = opclass.opcfamily
         WHERE access_method.amname = 'btree'
           AND opclass.opcdefault
           AND opclass.opcintype = resolved_typid;
    END IF;

    IF indclass IS NOT NULL THEN
        actual_opclass_oid := indclass[0];
        SELECT
            opclass.opcname,
            opclass.opcintype,
            opclass.opcdefault,
            opfamily.opfname,
            access_method.amname
          INTO
            actual_opcname,
            actual_opcintype,
            actual_opcdefault,
            actual_opcfamily,
            actual_opclass_am
          FROM pg_opclass AS opclass
          JOIN pg_am AS access_method ON access_method.oid = opclass.opcmethod
          JOIN pg_opfamily AS opfamily ON opfamily.oid = opclass.opcfamily
         WHERE opclass.oid = actual_opclass_oid;
    END IF;

    IF indcollation IS NOT NULL THEN
        actual_indcollation := indcollation[0];
    END IF;
    IF indoption IS NOT NULL THEN
        actual_indoption := indoption[0];
    END IF;

    IF index_schema IS DISTINCT FROM 'public' THEN
        failed := failed || ' schema';
    END IF;
    IF index_relkind IS DISTINCT FROM 'i' THEN
        failed := failed || ' relkind';
    END IF;
    IF table_schema IS DISTINCT FROM 'public'
       OR table_name IS DISTINCT FROM 'audit_logs'
       OR indrelid IS DISTINCT FROM table_oid THEN
        failed := failed || ' table';
    END IF;
    IF indisunique IS DISTINCT FROM true THEN
        failed := failed || ' indisunique';
    END IF;
    IF amname IS DISTINCT FROM 'btree' THEN
        failed := failed || ' amname';
    END IF;
    IF indnkeyatts IS DISTINCT FROM 1 THEN
        failed := failed || ' indnkeyatts';
    END IF;
    IF indnatts IS DISTINCT FROM 1 THEN
        failed := failed || ' indnatts';
    END IF;
    IF indisvalid IS DISTINCT FROM true THEN
        failed := failed || ' indisvalid';
    END IF;
    IF indisready IS DISTINCT FROM true THEN
        failed := failed || ' indisready';
    END IF;
    IF indislive IS DISTINCT FROM true THEN
        failed := failed || ' indislive';
    END IF;
    IF indexprs IS NOT NULL THEN
        failed := failed || ' indexprs';
    END IF;
    IF request_id_attnum IS NULL THEN
        failed := failed || ' request_id_attnum';
    END IF;
    IF action_attnum IS NULL THEN
        failed := failed || ' action_attnum';
    END IF;
    IF indkey IS NULL
       OR request_id_attnum IS NULL
       OR indkey[0] IS DISTINCT FROM request_id_attnum THEN
        failed := failed || ' indkey';
    END IF;
    IF indpred IS NULL THEN
        failed := failed || ' indpred';
    END IF;
    IF btree_amoid IS NULL THEN
        failed := failed || ' btree_am';
    END IF;
    IF request_id_typid IS NULL OR resolved_typid IS NULL THEN
        failed := failed || ' request_id_type';
    END IF;
    IF default_opclass_count IS DISTINCT FROM 1
       OR expected_opclass_oid IS NULL
       OR expected_opcdefault IS DISTINCT FROM true
       OR expected_opclass_am IS DISTINCT FROM 'btree'
       OR expected_opcintype IS DISTINCT FROM resolved_typid THEN
        failed := failed || ' default_opclass';
    END IF;
    IF indclass IS NULL
       OR actual_opclass_oid IS NULL
       OR actual_opclass_oid IS DISTINCT FROM expected_opclass_oid
       OR actual_opcname IS NULL
       OR actual_opcdefault IS DISTINCT FROM true
       OR actual_opclass_am IS DISTINCT FROM 'btree'
       OR actual_opcintype IS DISTINCT FROM resolved_typid THEN
        failed := failed || ' indclass';
    END IF;
    IF indcollation IS NULL
       OR request_id_attcollation IS NULL
       OR actual_indcollation IS DISTINCT FROM request_id_attcollation THEN
        failed := failed || ' indcollation';
    END IF;
    IF indoption IS NULL
       OR actual_indoption IS DISTINCT FROM 0 THEN
        failed := failed || ' indoption';
    END IF;

    IF failed <> '' THEN
        RAISE EXCEPTION
            '%: index uq_audit_logs_meter_register_request_id does not match the approved definition (failed:%; schema=%, relkind=%, table_schema=%, table=%, unique=%, am=%, nkeyatts=%, natts=%, valid=%, ready=%, live=%, indexprs_null=%, request_id_attnum=%, action_attnum=%, indkey0=%, request_id_typid=%, resolved_typid=%, expected_opclass_oid=%, expected_opcname=%, expected_opcintype=%, expected_opcdefault=%, expected_opcfamily=%, expected_opclass_am=%, actual_opclass_oid=%, actual_opcname=%, actual_opcintype=%, actual_opcdefault=%, actual_opcfamily=%, actual_opclass_am=%, expected_indcollation=%, actual_indcollation=%, expected_indoption=0, actual_indoption=%)',
            p_stage,
            failed,
            index_schema,
            index_relkind,
            table_schema,
            table_name,
            indisunique,
            amname,
            indnkeyatts,
            indnatts,
            indisvalid,
            indisready,
            indislive,
            indexprs IS NULL,
            request_id_attnum,
            action_attnum,
            CASE WHEN indkey IS NULL THEN NULL ELSE indkey[0] END,
            request_id_typid,
            resolved_typid,
            expected_opclass_oid,
            expected_opcname,
            expected_opcintype,
            expected_opcdefault,
            expected_opcfamily,
            expected_opclass_am,
            actual_opclass_oid,
            actual_opcname,
            actual_opcintype,
            actual_opcdefault,
            actual_opcfamily,
            actual_opclass_am,
            request_id_attcollation,
            actual_indcollation,
            actual_indoption;
    END IF;

    SELECT
        attribute_data.atttypid,
        attribute_data.atttypmod,
        attribute_data.attcollation,
        format_type(attribute_data.atttypid, attribute_data.atttypmod),
        CASE
            WHEN attribute_data.attcollation = 0 THEN NULL
            ELSE quote_ident(collation_ns.nspname) || '.' || quote_ident(collation_data.collname)
        END
      INTO action_typid, action_typmod, action_attcollation, action_type, action_collation
      FROM pg_attribute AS attribute_data
      LEFT JOIN pg_collation AS collation_data
        ON collation_data.oid = attribute_data.attcollation
      LEFT JOIN pg_namespace AS collation_ns
        ON collation_ns.oid = collation_data.collnamespace
     WHERE attribute_data.attrelid = table_oid
       AND attribute_data.attnum = action_attnum;

    SELECT
        attribute_data.atttypmod,
        format_type(attribute_data.atttypid, attribute_data.atttypmod),
        CASE
            WHEN attribute_data.attcollation = 0 THEN NULL
            ELSE quote_ident(collation_ns.nspname) || '.' || quote_ident(collation_data.collname)
        END
      INTO request_id_typmod, request_id_type, request_id_collation
      FROM pg_attribute AS attribute_data
      LEFT JOIN pg_collation AS collation_data
        ON collation_data.oid = attribute_data.attcollation
      LEFT JOIN pg_namespace AS collation_ns
        ON collation_ns.oid = collation_data.collnamespace
     WHERE attribute_data.attrelid = table_oid
       AND attribute_data.attnum = request_id_attnum;

    IF action_type IS NULL OR request_id_type IS NULL THEN
        RAISE EXCEPTION
            '%: public.audit_logs is missing action or request_id type information',
            p_stage;
    END IF;

    action_def := action_type;
    IF action_collation IS NOT NULL THEN
        action_def := action_def || ' COLLATE ' || action_collation;
    END IF;
    request_id_def := request_id_type;
    IF request_id_collation IS NOT NULL THEN
        request_id_def := request_id_def || ' COLLATE ' || request_id_collation;
    END IF;

    canon_oid := to_regclass('pg_temp.sjv_0033_pred_canon');
    canon_fwd_oid := to_regclass('pg_temp.sjv_0033_pred_canon_fwd');
    canon_rev_oid := to_regclass('pg_temp.sjv_0033_pred_canon_rev');
    guard_oid := to_regclass('pg_temp.sjv_0033_pred_guard');
    helper_count :=
        (canon_oid IS NOT NULL)::integer
        + (canon_fwd_oid IS NOT NULL)::integer
        + (canon_rev_oid IS NOT NULL)::integer
        + (guard_oid IS NOT NULL)::integer;

    IF helper_count NOT IN (0, 4) THEN
        RAISE EXCEPTION
            '%: canonical helper objects in pg_temp are incomplete or conflicting (canon=%, fwd=%, rev=%, guard=%)',
            p_stage,
            canon_oid IS NOT NULL,
            canon_fwd_oid IS NOT NULL,
            canon_rev_oid IS NOT NULL,
            guard_oid IS NOT NULL;
    END IF;

    canon_phase := current_setting('sjv.canon_0033_phase', true);
    -- First call is allowed only after the origin gate and only when no
    -- helper object exists. A later call may verify objects created by that
    -- first call. Pre-existing objects are never accepted by name or by a
    -- matching guard.
    IF canon_phase IS NOT DISTINCT FROM 'ready' THEN
        IF helper_count IS DISTINCT FROM 0 THEN
            RAISE EXCEPTION
                '%: first validation call found pre-existing canonical helper objects (phase=%, canon=%, fwd=%, rev=%, guard=%)',
                p_stage,
                canon_phase,
                canon_oid IS NOT NULL,
                canon_fwd_oid IS NOT NULL,
                canon_rev_oid IS NOT NULL,
                guard_oid IS NOT NULL;
        END IF;
    ELSIF canon_phase IS NOT DISTINCT FROM 'created' THEN
        IF helper_count IS DISTINCT FROM 4 THEN
            RAISE EXCEPTION
                '%: later validation call is missing canonical helper objects created by the first call (phase=%, canon=%, fwd=%, rev=%, guard=%)',
                p_stage,
                canon_phase,
                canon_oid IS NOT NULL,
                canon_fwd_oid IS NOT NULL,
                canon_rev_oid IS NOT NULL,
                guard_oid IS NOT NULL;
        END IF;
    ELSE
        RAISE EXCEPTION
            '%: canonical validation phase is missing or unknown (phase=%)',
            p_stage,
            canon_phase;
    END IF;

    IF helper_count = 0 THEN
        EXECUTE format(
            'CREATE TEMP TABLE sjv_0033_pred_canon (action %s, request_id %s) ON COMMIT DROP',
            action_def,
            request_id_def
        );
        canon_oid := to_regclass('pg_temp.sjv_0033_pred_canon');
        IF canon_oid IS NULL THEN
            RAISE EXCEPTION
                '%: canonical predicate table could not be created',
                p_stage;
        END IF;
        EXECUTE
            'CREATE UNIQUE INDEX sjv_0033_pred_canon_fwd
                ON pg_temp.sjv_0033_pred_canon (request_id)
                WHERE action = ''meter.register''
                  AND request_id IS NOT NULL';
        EXECUTE
            'CREATE UNIQUE INDEX sjv_0033_pred_canon_rev
                ON pg_temp.sjv_0033_pred_canon (request_id)
                WHERE request_id IS NOT NULL
                  AND action = ''meter.register''';
        canon_fwd_oid := to_regclass('pg_temp.sjv_0033_pred_canon_fwd');
        canon_rev_oid := to_regclass('pg_temp.sjv_0033_pred_canon_rev');
    END IF;

    -- Reused or newly created canonical objects are never trusted by name.
    DECLARE
        canon_relkind "char";
        canon_persistence "char";
        canon_namespace oid;
        canon_column_count integer;
        canon_action_name name;
        canon_action_typid oid;
        canon_action_typmod integer;
        canon_action_collation oid;
        canon_request_name name;
        canon_request_typid oid;
        canon_request_typmod integer;
        canon_request_collation oid;
        canon_request_attnum smallint;
        canon_index_name name;
        canon_index_oid oid;
        canon_index_relkind "char";
        canon_index_namespace oid;
        canon_indrelid oid;
        canon_indisunique boolean;
        canon_indisvalid boolean;
        canon_indisready boolean;
        canon_indislive boolean;
        canon_indnkeyatts smallint;
        canon_indnatts smallint;
        canon_indexprs pg_node_tree;
        canon_indpred pg_node_tree;
        canon_indkey int2vector;
        canon_indclass oidvector;
        canon_indcollation oidvector;
        canon_indoption int2vector;
        canon_amname name;
        canon_opclass_oid oid;
        canon_opcdefault boolean;
        canon_opcintype oid;
        canon_opclass_am name;
        canon_pred text;
        guard_relkind "char";
        guard_persistence "char";
        guard_namespace oid;
        guard_column_count integer;
        guard_fwd_name name;
        guard_fwd_typid oid;
        guard_rev_name name;
        guard_rev_typid oid;
        guard_row_count integer;
        canon_failed text := '';
    BEGIN
        SELECT
            canon_class.relkind,
            canon_class.relpersistence,
            canon_class.relnamespace
          INTO canon_relkind, canon_persistence, canon_namespace
          FROM pg_class AS canon_class
         WHERE canon_class.oid = canon_oid;

        SELECT count(*)
          INTO canon_column_count
          FROM pg_attribute AS attribute_data
         WHERE attribute_data.attrelid = canon_oid
           AND attribute_data.attnum > 0
           AND NOT attribute_data.attisdropped;

        SELECT
            attribute_data.attname,
            attribute_data.atttypid,
            attribute_data.atttypmod,
            attribute_data.attcollation
          INTO
            canon_action_name,
            canon_action_typid,
            canon_action_typmod,
            canon_action_collation
          FROM pg_attribute AS attribute_data
         WHERE attribute_data.attrelid = canon_oid
           AND attribute_data.attnum = 1
           AND NOT attribute_data.attisdropped;

        SELECT
            attribute_data.attnum,
            attribute_data.attname,
            attribute_data.atttypid,
            attribute_data.atttypmod,
            attribute_data.attcollation
          INTO
            canon_request_attnum,
            canon_request_name,
            canon_request_typid,
            canon_request_typmod,
            canon_request_collation
          FROM pg_attribute AS attribute_data
         WHERE attribute_data.attrelid = canon_oid
           AND attribute_data.attnum = 2
           AND NOT attribute_data.attisdropped;

        IF canon_relkind IS DISTINCT FROM 'r'
           OR canon_persistence IS DISTINCT FROM 't'
           OR canon_namespace IS DISTINCT FROM pg_my_temp_schema()
           OR canon_column_count IS DISTINCT FROM 2
           OR canon_action_name IS DISTINCT FROM 'action'
           OR canon_action_typid IS DISTINCT FROM action_typid
           OR canon_action_typmod IS DISTINCT FROM action_typmod
           OR canon_action_collation IS DISTINCT FROM action_attcollation
           OR canon_request_name IS DISTINCT FROM 'request_id'
           OR canon_request_typid IS DISTINCT FROM request_id_typid
           OR canon_request_typmod IS DISTINCT FROM request_id_typmod
           OR canon_request_collation IS DISTINCT FROM request_id_attcollation
           OR canon_request_attnum IS DISTINCT FROM 2 THEN
            RAISE EXCEPTION
                '%: canonical table pg_temp.sjv_0033_pred_canon does not match the approved definition (relkind=%, persistence=%, temp_schema=%, columns=%, col1=%/%/%/%, col2=%/%/%/%, expected_action=%/%/%, expected_request_id=%/%/%)',
                p_stage,
                canon_relkind,
                canon_persistence,
                canon_namespace IS NOT DISTINCT FROM pg_my_temp_schema(),
                canon_column_count,
                canon_action_name,
                canon_action_typid,
                canon_action_typmod,
                canon_action_collation,
                canon_request_name,
                canon_request_typid,
                canon_request_typmod,
                canon_request_collation,
                action_typid,
                action_typmod,
                action_attcollation,
                request_id_typid,
                request_id_typmod,
                request_id_attcollation;
        END IF;

        FOREACH canon_index_name IN ARRAY ARRAY[
            'sjv_0033_pred_canon_fwd'::name,
            'sjv_0033_pred_canon_rev'::name
        ]
        LOOP
            canon_index_oid := to_regclass('pg_temp.' || canon_index_name);
            IF canon_index_oid IS NULL THEN
                RAISE EXCEPTION
                    '%: canonical index pg_temp.% is missing',
                    p_stage,
                    canon_index_name;
            END IF;

            SELECT
                canon_class.relkind,
                canon_class.relnamespace,
                canon_index.indrelid,
                canon_index.indisunique,
                canon_index.indisvalid,
                canon_index.indisready,
                canon_index.indislive,
                canon_index.indnkeyatts,
                canon_index.indnatts,
                canon_index.indexprs,
                canon_index.indpred,
                canon_index.indkey,
                canon_index.indclass,
                canon_index.indcollation,
                canon_index.indoption,
                access_method.amname
              INTO
                canon_index_relkind,
                canon_index_namespace,
                canon_indrelid,
                canon_indisunique,
                canon_indisvalid,
                canon_indisready,
                canon_indislive,
                canon_indnkeyatts,
                canon_indnatts,
                canon_indexprs,
                canon_indpred,
                canon_indkey,
                canon_indclass,
                canon_indcollation,
                canon_indoption,
                canon_amname
              FROM pg_class AS canon_class
              LEFT JOIN pg_index AS canon_index
                ON canon_index.indexrelid = canon_class.oid
              LEFT JOIN pg_am AS access_method
                ON access_method.oid = canon_class.relam
             WHERE canon_class.oid = canon_index_oid;

            canon_opclass_oid := NULL;
            canon_opcdefault := NULL;
            canon_opcintype := NULL;
            canon_opclass_am := NULL;
            IF canon_indclass IS NOT NULL THEN
                canon_opclass_oid := canon_indclass[0];
                SELECT
                    opclass.opcdefault,
                    opclass.opcintype,
                    access_method.amname
                  INTO
                    canon_opcdefault,
                    canon_opcintype,
                    canon_opclass_am
                  FROM pg_opclass AS opclass
                  JOIN pg_am AS access_method
                    ON access_method.oid = opclass.opcmethod
                 WHERE opclass.oid = canon_opclass_oid;
            END IF;

            canon_pred := NULL;
            IF canon_indpred IS NOT NULL THEN
                canon_pred := pg_get_expr(canon_indpred, canon_oid, false);
            END IF;

            canon_failed := '';
            IF canon_index_relkind IS DISTINCT FROM 'i' THEN
                canon_failed := canon_failed || ' relkind';
            END IF;
            IF canon_index_namespace IS DISTINCT FROM pg_my_temp_schema() THEN
                canon_failed := canon_failed || ' schema';
            END IF;
            IF canon_indrelid IS DISTINCT FROM canon_oid THEN
                canon_failed := canon_failed || ' table';
            END IF;
            IF canon_indisunique IS DISTINCT FROM true THEN
                canon_failed := canon_failed || ' indisunique';
            END IF;
            IF canon_amname IS DISTINCT FROM 'btree' THEN
                canon_failed := canon_failed || ' amname';
            END IF;
            IF canon_indnkeyatts IS DISTINCT FROM 1
               OR canon_indnatts IS DISTINCT FROM 1 THEN
                canon_failed := canon_failed || ' attrs';
            END IF;
            IF canon_indisvalid IS DISTINCT FROM true
               OR canon_indisready IS DISTINCT FROM true
               OR canon_indislive IS DISTINCT FROM true THEN
                canon_failed := canon_failed || ' state';
            END IF;
            IF canon_indexprs IS NOT NULL THEN
                canon_failed := canon_failed || ' indexprs';
            END IF;
            IF canon_indkey IS NULL
               OR canon_indkey[0] IS DISTINCT FROM canon_request_attnum THEN
                canon_failed := canon_failed || ' indkey';
            END IF;
            IF canon_opclass_oid IS DISTINCT FROM expected_opclass_oid
               OR canon_opcdefault IS DISTINCT FROM true
               OR canon_opclass_am IS DISTINCT FROM 'btree'
               OR canon_opcintype IS DISTINCT FROM resolved_typid THEN
                canon_failed := canon_failed || ' indclass';
            END IF;
            IF canon_indcollation IS NULL
               OR canon_indcollation[0] IS DISTINCT FROM canon_request_collation THEN
                canon_failed := canon_failed || ' indcollation';
            END IF;
            IF canon_indoption IS NULL
               OR canon_indoption[0] IS DISTINCT FROM 0 THEN
                canon_failed := canon_failed || ' indoption';
            END IF;
            IF canon_indpred IS NULL OR canon_pred IS NULL THEN
                canon_failed := canon_failed || ' indpred';
            END IF;

            IF canon_failed <> '' THEN
                RAISE EXCEPTION
                    '%: canonical index pg_temp.% does not match the approved definition (failed:%; relkind=%, table_oid=%, unique=%, am=%, nkeyatts=%, natts=%, valid=%, ready=%, live=%, indexprs_null=%, indkey0=%, expected_attnum=%, opclass=%, expected_opclass=%, collation=%, expected_collation=%, indoption=%, pred=%)',
                    p_stage,
                    canon_index_name,
                    canon_failed,
                    canon_index_relkind,
                    canon_indrelid,
                    canon_indisunique,
                    canon_amname,
                    canon_indnkeyatts,
                    canon_indnatts,
                    canon_indisvalid,
                    canon_indisready,
                    canon_indislive,
                    canon_indexprs IS NULL,
                    CASE WHEN canon_indkey IS NULL THEN NULL ELSE canon_indkey[0] END,
                    canon_request_attnum,
                    canon_opclass_oid,
                    expected_opclass_oid,
                    CASE WHEN canon_indcollation IS NULL THEN NULL ELSE canon_indcollation[0] END,
                    canon_request_collation,
                    CASE WHEN canon_indoption IS NULL THEN NULL ELSE canon_indoption[0] END,
                    canon_pred;
            END IF;

            IF canon_index_name = 'sjv_0033_pred_canon_fwd' THEN
                approved_pred_fwd := canon_pred;
            ELSE
                approved_pred_rev := canon_pred;
            END IF;
        END LOOP;

        IF approved_pred_fwd IS NULL
           OR approved_pred_rev IS NULL
           OR approved_pred_fwd IS NOT DISTINCT FROM approved_pred_rev THEN
            RAISE EXCEPTION
                '%: canonical predicates are missing or not distinct (fwd=%, rev=%)',
                p_stage,
                approved_pred_fwd,
                approved_pred_rev;
        END IF;

        IF helper_count = 0 THEN
            EXECUTE
                'CREATE TEMP TABLE sjv_0033_pred_guard (
                    pred_fwd text NOT NULL,
                    pred_rev text NOT NULL
                 ) ON COMMIT DROP';
            INSERT INTO pg_temp.sjv_0033_pred_guard (pred_fwd, pred_rev)
            VALUES (approved_pred_fwd, approved_pred_rev);
            guard_oid := to_regclass('pg_temp.sjv_0033_pred_guard');
        END IF;

        SELECT
            guard_class.relkind,
            guard_class.relpersistence,
            guard_class.relnamespace
          INTO guard_relkind, guard_persistence, guard_namespace
          FROM pg_class AS guard_class
         WHERE guard_class.oid = guard_oid;

        SELECT count(*)
          INTO guard_column_count
          FROM pg_attribute AS attribute_data
         WHERE attribute_data.attrelid = guard_oid
           AND attribute_data.attnum > 0
           AND NOT attribute_data.attisdropped;

        SELECT attribute_data.attname, attribute_data.atttypid
          INTO guard_fwd_name, guard_fwd_typid
          FROM pg_attribute AS attribute_data
         WHERE attribute_data.attrelid = guard_oid
           AND attribute_data.attnum = 1
           AND NOT attribute_data.attisdropped;

        SELECT attribute_data.attname, attribute_data.atttypid
          INTO guard_rev_name, guard_rev_typid
          FROM pg_attribute AS attribute_data
         WHERE attribute_data.attrelid = guard_oid
           AND attribute_data.attnum = 2
           AND NOT attribute_data.attisdropped;

        EXECUTE
            'SELECT count(*), min(pred_fwd), min(pred_rev)
               FROM pg_temp.sjv_0033_pred_guard'
           INTO guard_row_count, saved_pred_fwd, saved_pred_rev;

        IF guard_oid IS NULL
           OR guard_relkind IS DISTINCT FROM 'r'
           OR guard_persistence IS DISTINCT FROM 't'
           OR guard_namespace IS DISTINCT FROM pg_my_temp_schema()
           OR guard_column_count IS DISTINCT FROM 2
           OR guard_fwd_name IS DISTINCT FROM 'pred_fwd'
           OR guard_rev_name IS DISTINCT FROM 'pred_rev'
           OR guard_fwd_typid IS DISTINCT FROM 'text'::regtype
           OR guard_rev_typid IS DISTINCT FROM 'text'::regtype
           OR guard_row_count IS DISTINCT FROM 1
           OR saved_pred_fwd IS NULL
           OR saved_pred_rev IS NULL
           OR saved_pred_fwd IS NOT DISTINCT FROM saved_pred_rev
           OR approved_pred_fwd IS DISTINCT FROM saved_pred_fwd
           OR approved_pred_rev IS DISTINCT FROM saved_pred_rev THEN
            RAISE EXCEPTION
                '%: canonical predicate guard does not match the verified index predicates (guard=%, relkind=%, persistence=%, columns=%, rows=%, saved_fwd=%, saved_rev=%, actual_fwd=%, actual_rev=%)',
                p_stage,
                guard_oid IS NOT NULL,
                guard_relkind,
                guard_persistence,
                guard_column_count,
                guard_row_count,
                saved_pred_fwd,
                saved_pred_rev,
                approved_pred_fwd,
                approved_pred_rev;
        END IF;
    END;

    actual_pred := pg_get_expr(indpred, table_oid, false);

    IF actual_pred IS NULL
       OR approved_pred_fwd IS NULL
       OR approved_pred_rev IS NULL
       OR (
            actual_pred IS DISTINCT FROM approved_pred_fwd
            AND actual_pred IS DISTINCT FROM approved_pred_rev
          ) THEN
        RAISE EXCEPTION
            '%: index uq_audit_logs_meter_register_request_id predicate does not match action = ''meter.register'' AND request_id IS NOT NULL (actual=%, approved_fwd=%, approved_rev=%)',
            p_stage,
            actual_pred,
            approved_pred_fwd,
            approved_pred_rev;
    END IF;

    IF canon_phase IS NOT DISTINCT FROM 'ready' THEN
        PERFORM set_config('sjv.canon_0033_phase', 'created', true);
    END IF;
END
$validate$;

DO $index_ensure$
DECLARE
    index_oid oid;
BEGIN
    IF to_regclass('public.audit_logs') IS NULL THEN
        RAISE EXCEPTION '0033 preflight: public.audit_logs is missing';
    END IF;

    SELECT index_class.oid
      INTO index_oid
      FROM pg_class AS index_class
      JOIN pg_namespace AS index_ns ON index_ns.oid = index_class.relnamespace
     WHERE index_ns.nspname = 'public'
       AND index_class.relname = 'uq_audit_logs_meter_register_request_id';

    IF index_oid IS NOT NULL THEN
        PERFORM pg_temp.sjv_0033_validate_meter_register_index('0033 preflight');
    ELSE
        CREATE UNIQUE INDEX uq_audit_logs_meter_register_request_id
            ON public.audit_logs (request_id)
            WHERE action = 'meter.register'
              AND request_id IS NOT NULL;
    END IF;
END
$index_ensure$;

DO $index_verify$
BEGIN
    PERFORM pg_temp.sjv_0033_validate_meter_register_index('0033 verify');
END
$index_verify$;

DROP FUNCTION pg_temp.sjv_0033_validate_meter_register_index(text);

RESET ROLE;
