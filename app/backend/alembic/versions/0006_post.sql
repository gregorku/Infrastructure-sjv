-- R37-O4-B: collector origin, proof_basis whitelist, uint ranges, P4 helpers.

-- ---------------------------------------------------------------------------
-- device_external_ids.origin += collector (U3)
-- ---------------------------------------------------------------------------
ALTER TABLE device_external_ids DROP CONSTRAINT ck_device_external_ids_origin;

ALTER TABLE device_external_ids ADD CONSTRAINT ck_device_external_ids_origin CHECK (
    origin IN ('admin', 'heartbeat', 'api', 'import', 'collector')
);

-- ---------------------------------------------------------------------------
-- ingest_payload_items: types + proof_basis whitelist + range CHECKs
-- ---------------------------------------------------------------------------
ALTER TABLE ingest_payload_items
    ALTER COLUMN rx_boot TYPE bigint
    USING rx_boot::bigint;

ALTER TABLE ingest_payload_items
    ALTER COLUMN rx_uptime_ms TYPE numeric(20, 0)
    USING rx_uptime_ms::numeric(20, 0);

ALTER TABLE ingest_payload_items
    ALTER COLUMN device_rx_unix_ms TYPE numeric(20, 0)
    USING device_rx_unix_ms::numeric(20, 0);

ALTER TABLE ingest_payload_items DROP CONSTRAINT ck_ingest_payload_items_proof_basis;

ALTER TABLE ingest_payload_items ADD CONSTRAINT ck_ingest_payload_items_proof_basis CHECK (
    proof_basis IS NULL
    OR (
        proof_basis = 'esp_queue_v1'
        AND msg_key IS NOT NULL AND btrim(msg_key) <> ''
        AND msg_key_namespace IS NOT NULL AND btrim(msg_key_namespace) <> ''
    )
);

-- Range CHECKs may already exist on a fresh 0001→0006 path: 0001/0002 create
-- tables from live metadata.py, which already declares these constraints.
-- Upgrades from a 0005 database still need them added. Ensure (skip if the
-- normalized definition already matches; otherwise DROP + ADD).
CREATE FUNCTION pg_temp.sjv_ensure_check(
    p_table regclass,
    p_name text,
    p_check_body text
)
RETURNS void
LANGUAGE plpgsql
AS $ensure$
DECLARE
    existing_def text;
    have text;
    want text;
BEGIN
    want := regexp_replace(lower(p_check_body), '\s+', '', 'g');
    want := regexp_replace(want, '::[a-z_][a-z0-9_]*', '', 'g');
    want := regexp_replace(want, '[()]', '', 'g');

    SELECT pg_get_constraintdef(c.oid)
    INTO existing_def
    FROM pg_constraint AS c
    WHERE c.conrelid = p_table
      AND c.conname = p_name
      AND c.contype = 'c';

    IF existing_def IS NOT NULL THEN
        have := regexp_replace(lower(existing_def), '\s+', '', 'g');
        have := regexp_replace(have, '^check', '');
        have := regexp_replace(have, '::[a-z_][a-z0-9_]*', '', 'g');
        have := regexp_replace(have, '[()]', '', 'g');
        IF have = want THEN
            RETURN;
        END IF;
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', p_table, p_name);
    END IF;

    EXECUTE format(
        'ALTER TABLE %s ADD CONSTRAINT %I CHECK (%s)',
        p_table,
        p_name,
        p_check_body
    );
END;
$ensure$;

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_payload_items'::regclass,
    'ck_ingest_payload_items_rx_boot',
    'rx_boot IS NULL OR (rx_boot >= 0 AND rx_boot <= 4294967295)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_payload_items'::regclass,
    'ck_ingest_payload_items_rx_uptime_ms',
    'rx_uptime_ms IS NULL OR (rx_uptime_ms >= 0 AND rx_uptime_ms <= 18446744073709551615)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_payload_items'::regclass,
    'ck_ingest_payload_items_device_rx_unix_ms',
    'device_rx_unix_ms IS NULL OR (device_rx_unix_ms >= 0 AND device_rx_unix_ms <= 18446744073709551615)'
);

-- ---------------------------------------------------------------------------
-- ingest_receipts: same types so evaluate_item can store full uint ranges
-- ---------------------------------------------------------------------------
ALTER TABLE ingest_receipts
    ALTER COLUMN rx_boot TYPE bigint
    USING rx_boot::bigint;

ALTER TABLE ingest_receipts
    ALTER COLUMN rx_uptime_ms TYPE numeric(20, 0)
    USING rx_uptime_ms::numeric(20, 0);

ALTER TABLE ingest_receipts
    ALTER COLUMN device_rx_unix_ms TYPE numeric(20, 0)
    USING device_rx_unix_ms::numeric(20, 0);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_receipts'::regclass,
    'ck_ingest_receipts_rx_boot',
    'rx_boot IS NULL OR (rx_boot >= 0 AND rx_boot <= 4294967295)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_receipts'::regclass,
    'ck_ingest_receipts_rx_uptime_ms',
    'rx_uptime_ms IS NULL OR (rx_uptime_ms >= 0 AND rx_uptime_ms <= 18446744073709551615)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_receipts'::regclass,
    'ck_ingest_receipts_device_rx_unix_ms',
    'device_rx_unix_ms IS NULL OR (device_rx_unix_ms >= 0 AND device_rx_unix_ms <= 18446744073709551615)'
);

-- ---------------------------------------------------------------------------
-- sjv_esp_p4_assert — read-only P4 check (DEFINER)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.sjv_esp_p4_assert(
    p_device_id bigint,
    p_instance_id text
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    locked_id bigint;
    active_count integer;
    active_value text;
BEGIN
    IF p_device_id IS NULL THEN
        RAISE EXCEPTION 'sjv_esp_p4: device_id is required'
            USING ERRCODE = 'SJ001';
    END IF;
    IF p_instance_id IS NULL OR p_instance_id !~ '^[0-9a-f]{16}$' THEN
        RAISE EXCEPTION 'sjv_esp_p4: instance_id must be 16 lowercase hex characters'
            USING ERRCODE = 'SJ001';
    END IF;

    SELECT d.id INTO locked_id
    FROM public.devices AS d
    WHERE d.id = p_device_id
    FOR UPDATE;
    IF locked_id IS NULL THEN
        RAISE EXCEPTION 'sjv_esp_p4: device % not found', p_device_id
            USING ERRCODE = 'SJ004';
    END IF;

    -- Lock active rows first (FOR UPDATE cannot combine with aggregates).
    PERFORM e.id
    FROM public.device_external_ids AS e
    WHERE e.device_id = p_device_id
      AND e.kind = 'esp_instance'
      AND e.valid_to IS NULL
    ORDER BY e.id
    FOR UPDATE;

    SELECT count(*)::integer, min(e.value)
    INTO active_count, active_value
    FROM public.device_external_ids AS e
    WHERE e.device_id = p_device_id
      AND e.kind = 'esp_instance'
      AND e.valid_to IS NULL;

    IF active_count <> 1 OR active_value IS DISTINCT FROM p_instance_id THEN
        RAISE EXCEPTION
            'sjv_esp_p4: active esp_instance for device % does not match %',
            p_device_id, p_instance_id
            USING ERRCODE = 'SJ004';
    END IF;
END;
$fn$;

ALTER FUNCTION public.sjv_esp_p4_assert(bigint, text) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION public.sjv_esp_p4_assert(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.sjv_esp_p4_assert(bigint, text) TO sjv_collector;

-- ---------------------------------------------------------------------------
-- sjv_esp_instance_register_free — first registration only (DEFINER)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.sjv_esp_instance_register_free(
    p_device_id bigint,
    p_value text
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    locked_id bigint;
    d_active_count integer;
    d_active_value text;
    v_device_id bigint;
BEGIN
    IF p_device_id IS NULL THEN
        RAISE EXCEPTION 'sjv_esp_register: device_id is required'
            USING ERRCODE = 'SJ001';
    END IF;
    IF p_value IS NULL OR p_value !~ '^[0-9a-f]{16}$' THEN
        RAISE EXCEPTION 'sjv_esp_register: value must be 16 lowercase hex characters'
            USING ERRCODE = 'SJ001';
    END IF;

    -- Lock order: devices D → active esp_instance of D → active row value=V
    SELECT d.id INTO locked_id
    FROM public.devices AS d
    WHERE d.id = p_device_id
    FOR UPDATE;
    IF locked_id IS NULL THEN
        RAISE EXCEPTION 'sjv_esp_register: device % not found', p_device_id
            USING ERRCODE = 'SJ001';
    END IF;

    PERFORM e.id
    FROM public.device_external_ids AS e
    WHERE e.device_id = p_device_id
      AND e.kind = 'esp_instance'
      AND e.valid_to IS NULL
    ORDER BY e.id
    FOR UPDATE;

    SELECT count(*)::integer, min(e.value)
    INTO d_active_count, d_active_value
    FROM public.device_external_ids AS e
    WHERE e.device_id = p_device_id
      AND e.kind = 'esp_instance'
      AND e.valid_to IS NULL;

    SELECT e.device_id INTO v_device_id
    FROM public.device_external_ids AS e
    WHERE e.kind = 'esp_instance'
      AND e.value = p_value
      AND e.valid_to IS NULL
    FOR UPDATE;

    IF d_active_count = 1 AND d_active_value = p_value THEN
        -- Idempotent: D already has active V.
        RETURN;
    END IF;

    IF d_active_count >= 1 THEN
        RAISE EXCEPTION
            'sjv_esp_register: rotation from % to % is forbidden',
            d_active_value, p_value
            USING ERRCODE = 'SJ014';
    END IF;

    IF v_device_id IS NOT NULL AND v_device_id IS DISTINCT FROM p_device_id THEN
        RAISE EXCEPTION
            'sjv_esp_register: instance % is active on device %',
            p_value, v_device_id
            USING ERRCODE = 'SJ015';
    END IF;

    IF d_active_count = 0 AND v_device_id IS NULL THEN
        INSERT INTO public.device_external_ids (
            device_id, kind, value, valid_from, valid_to, origin
        ) VALUES (
            p_device_id,
            'esp_instance',
            p_value,
            now(),
            NULL,
            'collector'
        );
        RETURN;
    END IF;

    -- Active V already belongs to D but was not counted above: inconsistent.
    RAISE EXCEPTION 'sjv_esp_register: inconsistent active esp_instance state'
        USING ERRCODE = 'SJ001';
END;
$fn$;

ALTER FUNCTION public.sjv_esp_instance_register_free(bigint, text) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION public.sjv_esp_instance_register_free(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.sjv_esp_instance_register_free(bigint, text) TO sjv_collector;

-- ---------------------------------------------------------------------------
-- BEFORE INSERT trigger on ingest_payload_items (INVOKER)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.sjv_esp_payload_item_esp_queue_v1()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public
AS $fn$
DECLARE
    payload_transport text;
    payload_device_id bigint;
    parts text[];
    instance_id text;
    boot_text text;
    seq_text text;
    boot_val numeric;
    seq_val numeric;
BEGIN
    IF NEW.proof_basis IS DISTINCT FROM 'esp_queue_v1' THEN
        RETURN NEW;
    END IF;

    SELECT p.transport, p.device_id
    INTO payload_transport, payload_device_id
    FROM public.ingest_payloads AS p
    WHERE p.id = NEW.payload_id
      AND p.partition_month = NEW.payload_partition_month;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'sjv_esp_item: payload % / % not found',
            NEW.payload_id, NEW.payload_partition_month
            USING ERRCODE = 'SJ001';
    END IF;

    IF payload_transport IS DISTINCT FROM 'mqtt' THEN
        RAISE EXCEPTION 'sjv_esp_item: transport must be mqtt for esp_queue_v1'
            USING ERRCODE = 'SJ001';
    END IF;

    IF payload_device_id IS NULL THEN
        RAISE EXCEPTION 'sjv_esp_item: payload device_id is required for esp_queue_v1'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.msg_key_namespace IS DISTINCT FROM 'mqtt' THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key_namespace must be mqtt'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.msg_key IS NULL THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key is required'
            USING ERRCODE = 'SJ001';
    END IF;

    parts := string_to_array(NEW.msg_key, '-');
    IF array_length(parts, 1) IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key must have exactly three parts'
            USING ERRCODE = 'SJ001';
    END IF;

    instance_id := parts[1];
    boot_text := parts[2];
    seq_text := parts[3];

    IF instance_id !~ '^[0-9a-f]{16}$' THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key instance_id must be 16 lowercase hex'
            USING ERRCODE = 'SJ001';
    END IF;

    IF boot_text !~ '^[0-9]+$' OR seq_text !~ '^[0-9]+$' THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key boot/seq must be decimal digits'
            USING ERRCODE = 'SJ001';
    END IF;

    boot_val := boot_text::numeric;
    seq_val := seq_text::numeric;

    IF boot_val > 4294967295 OR seq_val > 4294967295 THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key boot/seq out of uint32 range'
            USING ERRCODE = 'SJ001';
    END IF;

    IF boot_text IS DISTINCT FROM boot_val::text
       OR seq_text IS DISTINCT FROM seq_val::text THEN
        RAISE EXCEPTION 'sjv_esp_item: msg_key boot/seq must be canonical (no leading zeros)'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.rx_instance_id IS NULL OR NEW.rx_instance_id !~ '^[0-9a-f]{16}$' THEN
        RAISE EXCEPTION 'sjv_esp_item: rx_instance_id must be 16 lowercase hex'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.rx_instance_id IS DISTINCT FROM instance_id THEN
        RAISE EXCEPTION 'sjv_esp_item: rx_instance_id must match msg_key instance_id'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.rx_boot IS NULL OR NEW.rx_boot <> boot_val THEN
        RAISE EXCEPTION 'sjv_esp_item: rx_boot must match msg_key boot_counter'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.rx_boot < 0 OR NEW.rx_boot > 4294967295 THEN
        RAISE EXCEPTION 'sjv_esp_item: rx_boot out of uint32 range'
            USING ERRCODE = 'SJ001';
    END IF;

    IF NEW.rx_uptime_ms IS NULL
       OR NEW.rx_uptime_ms < 0
       OR NEW.rx_uptime_ms > 18446744073709551615 THEN
        RAISE EXCEPTION 'sjv_esp_item: rx_uptime_ms out of uint64 range'
            USING ERRCODE = 'SJ001';
    END IF;

    PERFORM public.sjv_esp_p4_assert(payload_device_id, NEW.rx_instance_id);

    RETURN NEW;
END;
$fn$;

ALTER FUNCTION public.sjv_esp_payload_item_esp_queue_v1() OWNER TO sjv_owner;

CREATE TRIGGER trg_ingest_payload_items_esp_queue_v1
    BEFORE INSERT ON ingest_payload_items
    FOR EACH ROW
    EXECUTE FUNCTION public.sjv_esp_payload_item_esp_queue_v1();

RESET ROLE;
