-- 0020 (D1): raw_telegram_daily stores the received frame including CRC.
-- Fresh installs already have these columns and CHECKs: 0010 creates the
-- table from live metadata.py. Every statement here is therefore idempotent.

ALTER TABLE public.raw_telegram_daily ADD COLUMN IF NOT EXISTS original_frame bytea;
ALTER TABLE public.raw_telegram_daily ADD COLUMN IF NOT EXISTS frame_format text;
ALTER TABLE public.raw_telegram_daily ADD COLUMN IF NOT EXISTS crc_included boolean;

-- No backfill exists for a frame that was never stored. Stop instead of
-- inventing one; the operator must resolve legacy keepers first.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.raw_telegram_daily
        WHERE original_frame IS NULL
           OR frame_format IS NULL
           OR crc_included IS NULL
    ) THEN
        RAISE EXCEPTION 'raw_telegram_daily has rows without original_frame/frame_format/crc_included';
    END IF;
END $$;

ALTER TABLE public.raw_telegram_daily ALTER COLUMN original_frame SET NOT NULL;
ALTER TABLE public.raw_telegram_daily ALTER COLUMN frame_format SET NOT NULL;
ALTER TABLE public.raw_telegram_daily ALTER COLUMN crc_included SET NOT NULL;

ALTER TABLE public.raw_telegram_daily
    DROP CONSTRAINT IF EXISTS ck_raw_telegram_daily_frame_format;
ALTER TABLE public.raw_telegram_daily
    ADD CONSTRAINT ck_raw_telegram_daily_frame_format CHECK (frame_format IN ('A', 'B'));

ALTER TABLE public.raw_telegram_daily
    DROP CONSTRAINT IF EXISTS ck_raw_telegram_daily_crc_included;
ALTER TABLE public.raw_telegram_daily
    ADD CONSTRAINT ck_raw_telegram_daily_crc_included CHECK (crc_included);

ALTER TABLE public.raw_telegram_daily
    DROP CONSTRAINT IF EXISTS ck_raw_telegram_daily_original_frame;
ALTER TABLE public.raw_telegram_daily
    ADD CONSTRAINT ck_raw_telegram_daily_original_frame CHECK (octet_length(original_frame) > 0);

ALTER TABLE public.raw_telegram_daily
    DROP CONSTRAINT IF EXISTS ck_raw_telegram_daily_prague_day;
ALTER TABLE public.raw_telegram_daily
    ADD CONSTRAINT ck_raw_telegram_daily_prague_day
    CHECK (day = (anchor_at AT TIME ZONE 'Europe/Prague')::date);

-- Only write path for keepers. Application roles have no DML on the table.
-- One keeper per (meter, Prague day): the latest valid telegram of the day
-- wins by anchor_at, then by first_server_received_at, then by raw id.
-- Returns true when the row was inserted or replaced.
CREATE FUNCTION sjv_raw_telegram_daily_upsert(
    p_meter_id bigint,
    p_original_frame bytea,
    p_frame_format text,
    p_crc_included boolean,
    p_canonical_frame bytea,
    p_frame_hash bytea,
    p_access_number smallint,
    p_time_source text,
    p_anchor_at timestamptz,
    p_first_server_received_at timestamptz,
    p_source_raw_telegram_id bigint,
    p_source_partition_month date,
    p_capture_device_ids bigint[]
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    keeper_day date;
    changed integer;
BEGIN
    IF p_original_frame IS NULL OR octet_length(p_original_frame) = 0 THEN
        RAISE EXCEPTION 'raw keeper requires original_frame'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_crc_included IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'raw keeper requires a frame with CRC included'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_frame_format IS NULL OR p_frame_format NOT IN ('A', 'B') THEN
        RAISE EXCEPTION 'raw keeper requires frame format A or B'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_time_source IS NULL OR p_time_source NOT IN ('boot_epoch', 'device_clock') THEN
        RAISE EXCEPTION 'raw keeper requires a device time source'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_anchor_at IS NULL THEN
        RAISE EXCEPTION 'raw keeper requires anchor_at'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_source_partition_month IS DISTINCT FROM
       date_trunc('month', p_anchor_at AT TIME ZONE 'UTC')::date THEN
        RAISE EXCEPTION 'raw keeper source month does not match anchor_at'
            USING ERRCODE = 'check_violation';
    END IF;

    keeper_day := (p_anchor_at AT TIME ZONE 'Europe/Prague')::date;

    INSERT INTO raw_telegram_daily AS keeper (
        meter_id, day, canonical_frame, frame_hash, access_number, time_source,
        anchor_at, first_server_received_at, source_raw_telegram_id,
        source_partition_month, capture_device_ids, original_frame,
        frame_format, crc_included
    ) VALUES (
        p_meter_id, keeper_day, p_canonical_frame, p_frame_hash, p_access_number,
        p_time_source, p_anchor_at, p_first_server_received_at,
        p_source_raw_telegram_id, p_source_partition_month, p_capture_device_ids,
        p_original_frame, p_frame_format, p_crc_included
    )
    ON CONFLICT (meter_id, day) DO UPDATE
    SET canonical_frame = EXCLUDED.canonical_frame,
        frame_hash = EXCLUDED.frame_hash,
        access_number = EXCLUDED.access_number,
        time_source = EXCLUDED.time_source,
        anchor_at = EXCLUDED.anchor_at,
        first_server_received_at = EXCLUDED.first_server_received_at,
        source_raw_telegram_id = EXCLUDED.source_raw_telegram_id,
        source_partition_month = EXCLUDED.source_partition_month,
        capture_device_ids = EXCLUDED.capture_device_ids,
        original_frame = EXCLUDED.original_frame,
        frame_format = EXCLUDED.frame_format,
        crc_included = EXCLUDED.crc_included
    WHERE (
        EXCLUDED.anchor_at,
        coalesce(EXCLUDED.first_server_received_at, '-infinity'::timestamptz),
        EXCLUDED.source_raw_telegram_id
    ) > (
        keeper.anchor_at,
        coalesce(keeper.first_server_received_at, '-infinity'::timestamptz),
        keeper.source_raw_telegram_id
    );
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed > 0;
END;
$$;

ALTER FUNCTION sjv_raw_telegram_daily_upsert(
    bigint, bytea, text, boolean, bytea, bytea, smallint, text,
    timestamptz, timestamptz, bigint, date, bigint[]
) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_raw_telegram_daily_upsert(
    bigint, bytea, text, boolean, bytea, bytea, smallint, text,
    timestamptz, timestamptz, bigint, date, bigint[]
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_raw_telegram_daily_upsert(
    bigint, bytea, text, boolean, bytea, bytea, smallint, text,
    timestamptz, timestamptz, bigint, date, bigint[]
) TO sjv_collector, sjv_worker;

RESET ROLE;
