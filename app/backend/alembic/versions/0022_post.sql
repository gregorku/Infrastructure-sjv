-- 0022 (R36, R41/M4): device_telemetry partitions, grants and the telemetry
-- message kind. Fresh installs already carry 'telemetry' in both CHECKs because
-- 0001 builds them from live metadata; the drop and re-add is idempotent.

ALTER TABLE public.ingest_receipts
    DROP CONSTRAINT IF EXISTS ck_ingest_receipts_message_kind;
ALTER TABLE public.ingest_receipts
    ADD CONSTRAINT ck_ingest_receipts_message_kind CHECK (
        message_kind IN ('raw_wmbus', 'decoded', 'event', 'heartbeat', 'telemetry', 'import_row')
    );

ALTER TABLE public.ingest_message_keys
    DROP CONSTRAINT IF EXISTS ck_ingest_message_keys_message_kind;
ALTER TABLE public.ingest_message_keys
    ADD CONSTRAINT ck_ingest_message_keys_message_kind CHECK (
        message_kind IN ('telegram', 'decoded', 'event', 'heartbeat', 'telemetry', 'import_row')
    );

CREATE OR REPLACE FUNCTION sjv_create_month_partition(parent regclass, month_start date)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    start_month date;
    end_month date;
    child text;
BEGIN
    IF parent NOT IN (
        'public.ingest_payloads'::regclass,
        'public.ingest_payload_items'::regclass,
        'public.ingest_receipts'::regclass,
        'public.ingest_dedup_candidates'::regclass,
        'public.ingest_rejections'::regclass,
        'public.raw_telegrams'::regclass,
        'public.decoded_observations'::regclass,
        'public.device_events'::regclass,
        'public.device_telemetry'::regclass
    ) THEN
        RAISE EXCEPTION 'partition parent is not an ingest table';
    END IF;
    start_month := date_trunc('month', month_start::timestamp)::date;
    end_month := (start_month + interval '1 month')::date;
    child := regexp_replace(parent::text, '^public\.', '') || '_p' || to_char(start_month, 'YYYYMM');
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS %I PARTITION OF %s FOR VALUES FROM (%L) TO (%L)',
        child,
        parent,
        start_month,
        end_month
    );
END;
$$;

REVOKE ALL ON FUNCTION sjv_create_month_partition(regclass, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_create_month_partition(regclass, date) TO sjv_maintenance;

DO $$
DECLARE
    start_month date;
    step integer;
BEGIN
    start_month := date_trunc('month', (now() AT TIME ZONE 'UTC'))::date;
    FOR step IN 0..3 LOOP
        PERFORM sjv_create_month_partition(
            'public.device_telemetry'::regclass,
            (start_month + make_interval(months => step))::date
        );
    END LOOP;
END $$;

ALTER TABLE public.device_telemetry OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.device_telemetry FROM PUBLIC;

-- MQTT telemetry topic (collector) and HTTPS ingest (api). Rows are immutable
-- for application roles; removal is the 36-month partition detach only.
GRANT SELECT, INSERT ON TABLE public.device_telemetry TO sjv_collector;
GRANT SELECT, INSERT ON TABLE public.device_telemetry TO sjv_api;
GRANT SELECT ON TABLE public.device_telemetry TO sjv_readonly;

RESET ROLE;
