-- 0033: sjv_api meter registry grants, meter row locks and meter.register
-- request_id uniqueness. Historical audit rows are not rewritten.
-- Diagnostics for after.id and missing meters rows are comments only; this
-- migration does not create or repair meters from audit history.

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

CREATE UNIQUE INDEX uq_audit_logs_meter_register_request_id
    ON public.audit_logs (request_id)
    WHERE action = 'meter.register'
      AND request_id IS NOT NULL;

RESET ROLE;
