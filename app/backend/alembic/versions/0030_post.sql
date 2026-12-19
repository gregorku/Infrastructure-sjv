-- 0030: grants and CHECK needed by TX2 raw persist / decode_queue enqueue.
-- Does not change MQTT wire, ACK literals, or raw_telegrams retention.

ALTER TABLE public.ingest_message_keys
    DROP CONSTRAINT IF EXISTS ck_ingest_message_keys_outcome;
ALTER TABLE public.ingest_message_keys
    ADD CONSTRAINT ck_ingest_message_keys_outcome CHECK (
        outcome IN (
            'accepted',
            'duplicate',
            'probable_duplicate',
            'needs_review',
            'duplicate_delivery',
            'uncertain',
            'id_collision',
            'suspect_replay',
            'unknown_meter',
            'crc_error',
            'invalid',
            'too_old',
            'unresolved',
            'conflict'
        )
    );

-- Duplicate radio attach increments the keeper counters of an existing telegram.
GRANT UPDATE (receipt_count, capture_device_ids)
    ON TABLE public.raw_telegrams TO sjv_collector;

-- Receipt is inserted before persist; TX2 then binds raw provenance and time.
GRANT UPDATE (
    raw_telegram_id,
    raw_partition_month,
    captured_at_est,
    time_source,
    time_uncertainty_ms,
    time_flags
) ON TABLE public.ingest_receipts TO sjv_collector;

-- Collector may create only a raw_telegrams month partition for the telegram anchor.
CREATE FUNCTION sjv_ensure_raw_telegram_partition(month_start date)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    PERFORM sjv_create_month_partition('public.raw_telegrams'::regclass, month_start);
END;
$$;

ALTER FUNCTION sjv_ensure_raw_telegram_partition(date) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_ensure_raw_telegram_partition(date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_ensure_raw_telegram_partition(date) TO sjv_collector;

RESET ROLE;
