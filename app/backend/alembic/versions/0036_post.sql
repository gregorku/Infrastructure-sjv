-- 0036: permanent Sontex HCA storage. Phase 1 creates tables, lock/read
-- functions, protective triggers and grants. It does not add a writer or a
-- decode worker. Application roles have no DML on the HCA tables.
-- INSERT lock order stays meter FOR UPDATE, then the telegram advisory lock,
-- then the raw telegram check.
-- PostgreSQL locks an UPDATE target row before BEFORE UPDATE. Snapshot and
-- history UPDATE triggers therefore do not reacquire meter or telegram locks.
-- A future SECURITY DEFINER writer must call sjv_hca_begin_telegram_write
-- first, then INSERT or UPDATE. This migration does not create that writer
-- and does not use a client-settable session variable as a write guard.
-- Snapshot provenance binds to the founding trusted ingest_receipts row with
-- status accepted. duplicate and duplicate_delivery are later deliveries.
-- Missing meter_source_assignments does not reject a raw telegram and is not
-- treated as a confirmed source assignment.
-- Dual path for ix_ingest_receipts_raw_telegram_id:
--   fresh 0001 already creates the metadata index;
--   upgrade from 0035 creates it when it is absent.
-- CREATE INDEX IF NOT EXISTS is not proof of a matching definition.
-- A same-name object is accepted only after catalog verification.

DO $$
BEGIN
    IF to_regclass('public.meter_hca_telegram_frames') IS NOT NULL
       OR to_regclass('public.meter_hca_telegram_snapshots') IS NOT NULL
       OR to_regclass('public.meter_hca_monthly_history') IS NOT NULL THEN
        RAISE EXCEPTION '0036 preflight: HCA tables already exist'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

DO $preflight_receipts_index$
DECLARE
    parent_oid oid;
    existing_index record;
BEGIN
    parent_oid := to_regclass('public.ingest_receipts');
    IF parent_oid IS NULL THEN
        RAISE EXCEPTION '0036 preflight: public.ingest_receipts is missing';
    END IF;

    SELECT
        index_class.relkind,
        index_data.indrelid,
        index_data.indisunique,
        index_data.indisprimary,
        index_data.indisvalid,
        index_data.indisready,
        index_data.indislive,
        index_data.indnkeyatts,
        index_data.indnatts,
        index_data.indpred,
        index_data.indexprs,
        access_method.amname,
        pg_get_indexdef(index_data.indexrelid, 1, true) AS key1,
        pg_get_indexdef(index_data.indexrelid, 2, true) AS key2
      INTO existing_index
      FROM pg_class AS index_class
      JOIN pg_namespace AS namespace_data
        ON namespace_data.oid = index_class.relnamespace
      LEFT JOIN pg_index AS index_data
        ON index_data.indexrelid = index_class.oid
      LEFT JOIN pg_am AS access_method
        ON access_method.oid = index_class.relam
     WHERE namespace_data.nspname = 'public'
       AND index_class.relname = 'ix_ingest_receipts_raw_telegram_id';

    IF FOUND THEN
        IF existing_index.relkind IS DISTINCT FROM 'I'
           OR existing_index.indrelid IS DISTINCT FROM parent_oid
           OR existing_index.indisunique IS DISTINCT FROM false
           OR existing_index.indisprimary IS DISTINCT FROM false
           OR existing_index.indisvalid IS DISTINCT FROM true
           OR existing_index.indisready IS DISTINCT FROM true
           OR existing_index.indislive IS DISTINCT FROM true
           OR existing_index.amname IS DISTINCT FROM 'btree'
           OR existing_index.indnkeyatts IS DISTINCT FROM 2
           OR existing_index.indnatts IS DISTINCT FROM 2
           OR existing_index.indpred IS NOT NULL
           OR existing_index.indexprs IS NOT NULL
           OR existing_index.key1 IS DISTINCT FROM 'raw_telegram_id'
           OR existing_index.key2 IS DISTINCT FROM 'raw_partition_month' THEN
            RAISE EXCEPTION
                '0036 preflight: existing index ix_ingest_receipts_raw_telegram_id does not match the approved definition';
        END IF;
    END IF;
END
$preflight_receipts_index$;

CREATE INDEX IF NOT EXISTS ix_ingest_receipts_raw_telegram_id
    ON public.ingest_receipts (raw_telegram_id, raw_partition_month);

DO $verify_receipts_index$
DECLARE
    parent_oid oid;
    parent_index_oid oid;
    child_count integer;
    attached_count integer;
    bad_link text;
    existing_index record;
BEGIN
    parent_oid := to_regclass('public.ingest_receipts');
    parent_index_oid := to_regclass('public.ix_ingest_receipts_raw_telegram_id');

    IF parent_oid IS NULL THEN
        RAISE EXCEPTION '0036 verify: public.ingest_receipts is missing';
    END IF;
    IF parent_index_oid IS NULL THEN
        RAISE EXCEPTION '0036 verify: parent index ix_ingest_receipts_raw_telegram_id is missing';
    END IF;

    SELECT
        index_class.relkind,
        index_data.indrelid,
        index_data.indisunique,
        index_data.indisprimary,
        index_data.indisvalid,
        index_data.indisready,
        index_data.indislive,
        index_data.indnkeyatts,
        index_data.indnatts,
        index_data.indpred,
        index_data.indexprs,
        access_method.amname,
        pg_get_indexdef(index_data.indexrelid, 1, true) AS key1,
        pg_get_indexdef(index_data.indexrelid, 2, true) AS key2
      INTO existing_index
      FROM pg_class AS index_class
      JOIN pg_index AS index_data ON index_data.indexrelid = index_class.oid
      JOIN pg_am AS access_method ON access_method.oid = index_class.relam
     WHERE index_class.oid = parent_index_oid;

    IF NOT FOUND THEN
        RAISE EXCEPTION '0036 verify: parent index catalog row is missing';
    END IF;

    IF existing_index.relkind IS DISTINCT FROM 'I'
       OR existing_index.indrelid IS DISTINCT FROM parent_oid
       OR existing_index.indisunique IS DISTINCT FROM false
       OR existing_index.indisprimary IS DISTINCT FROM false
       OR existing_index.indisvalid IS DISTINCT FROM true
       OR existing_index.indisready IS DISTINCT FROM true
       OR existing_index.indislive IS DISTINCT FROM true
       OR existing_index.amname IS DISTINCT FROM 'btree'
       OR existing_index.indnkeyatts IS DISTINCT FROM 2
       OR existing_index.indnatts IS DISTINCT FROM 2
       OR existing_index.indpred IS NOT NULL
       OR existing_index.indexprs IS NOT NULL
       OR existing_index.key1 IS DISTINCT FROM 'raw_telegram_id'
       OR existing_index.key2 IS DISTINCT FROM 'raw_partition_month' THEN
        RAISE EXCEPTION
            '0036 verify: parent index ix_ingest_receipts_raw_telegram_id does not match the approved definition';
    END IF;

    SELECT count(*)
      INTO child_count
      FROM pg_inherits AS inheritance
     WHERE inheritance.inhparent = parent_oid;

    SELECT count(*)
      INTO attached_count
      FROM pg_inherits AS index_inheritance
     WHERE index_inheritance.inhparent = parent_index_oid;

    IF attached_count IS DISTINCT FROM child_count THEN
        RAISE EXCEPTION
            '0036 verify: attached child indexes (%) do not match child partitions (%)',
            attached_count, child_count;
    END IF;

    SELECT child_tbl.relname
      INTO bad_link
      FROM pg_inherits AS table_inheritance
      JOIN pg_class AS child_tbl ON child_tbl.oid = table_inheritance.inhrelid
      LEFT JOIN LATERAL (
            SELECT
                ci.indexrelid,
                ci.indrelid,
                ci.indisunique,
                ci.indisvalid,
                ci.indisready,
                ci.indislive,
                ci.indnkeyatts,
                ci.indnatts,
                ci.indpred,
                ci.indexprs,
                pg_get_indexdef(ci.indexrelid, 1, true) AS key1,
                pg_get_indexdef(ci.indexrelid, 2, true) AS key2
              FROM pg_index AS ci
              JOIN pg_inherits AS index_inheritance
                ON index_inheritance.inhrelid = ci.indexrelid
             WHERE ci.indrelid = child_tbl.oid
               AND index_inheritance.inhparent = parent_index_oid
      ) AS child_meta ON true
     WHERE table_inheritance.inhparent = parent_oid
       AND (
            child_meta.indexrelid IS NULL
            OR child_meta.indrelid IS DISTINCT FROM child_tbl.oid
            OR child_meta.indisunique IS DISTINCT FROM false
            OR child_meta.indisvalid IS DISTINCT FROM true
            OR child_meta.indisready IS DISTINCT FROM true
            OR child_meta.indislive IS DISTINCT FROM true
            OR child_meta.indnkeyatts IS DISTINCT FROM 2
            OR child_meta.indnatts IS DISTINCT FROM 2
            OR child_meta.indpred IS NOT NULL
            OR child_meta.indexprs IS NOT NULL
            OR child_meta.key1 IS DISTINCT FROM 'raw_telegram_id'
            OR child_meta.key2 IS DISTINCT FROM 'raw_partition_month'
       )
     LIMIT 1;

    IF bad_link IS NOT NULL THEN
        RAISE EXCEPTION
            '0036 verify: child partition % is missing a valid attached index matching ix_ingest_receipts_raw_telegram_id',
            bad_link;
    END IF;
END
$verify_receipts_index$;

CREATE TABLE public.meter_hca_telegram_frames (
    raw_telegram_id bigint NOT NULL,
    raw_partition_month date NOT NULL,
    meter_id bigint NOT NULL,
    frame_hash bytea NOT NULL,
    canonical_frame bytea NOT NULL,
    frame_normalizer_version text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_meter_hca_telegram_frames
        PRIMARY KEY (raw_telegram_id, raw_partition_month),
    CONSTRAINT ck_meter_hca_telegram_frames_month
        CHECK (raw_partition_month = date_trunc('month', raw_partition_month::timestamp)::date),
    CONSTRAINT ck_meter_hca_telegram_frames_hash_len
        CHECK (octet_length(frame_hash) = 32),
    CONSTRAINT ck_meter_hca_telegram_frames_canonical
        CHECK (canonical_frame IS NOT NULL AND octet_length(canonical_frame) > 0),
    CONSTRAINT ck_meter_hca_telegram_frames_hash_match
        CHECK (
            frame_hash IS NOT NULL
            AND canonical_frame IS NOT NULL
            AND frame_hash = pg_catalog.sha256(canonical_frame)
        ),
    CONSTRAINT ck_meter_hca_telegram_frames_normalizer
        CHECK (btrim(frame_normalizer_version) <> ''),
    CONSTRAINT uq_meter_hca_telegram_frames_meter
        UNIQUE (raw_telegram_id, raw_partition_month, meter_id),
    CONSTRAINT uq_meter_hca_telegram_frames_identity
        UNIQUE (raw_telegram_id, raw_partition_month, meter_id, frame_hash),
    CONSTRAINT fk_meter_hca_telegram_frames_meter_id_meters
        FOREIGN KEY (meter_id) REFERENCES public.meters (id)
);

CREATE TABLE public.meter_hca_telegram_snapshots (
    id bigint GENERATED BY DEFAULT AS IDENTITY,
    meter_id bigint NOT NULL,
    source_stream_id bigint NOT NULL,
    ingest_source_id bigint NOT NULL,
    raw_telegram_id bigint NOT NULL,
    raw_partition_month date NOT NULL,
    frame_hash bytea NOT NULL,
    access_number smallint,
    telegram_anchor_at timestamptz NOT NULL,
    current_consumption_hca numeric(18, 6) NOT NULL,
    consumption_at_set_date_hca numeric(18, 6),
    base_date date NOT NULL,
    set_date_text text,
    decoder_version text NOT NULL,
    hca_normalizer_version text NOT NULL,
    frame_normalizer_version text NOT NULL,
    driver text NOT NULL,
    decoded_content_hash bytea NOT NULL,
    superseded_at timestamptz,
    superseded_by_snapshot_id bigint,
    decode_request_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_meter_hca_telegram_snapshots PRIMARY KEY (id),
    CONSTRAINT ck_meter_hca_telegram_snapshots_month
        CHECK (raw_partition_month = date_trunc('month', raw_partition_month::timestamp)::date),
    CONSTRAINT ck_meter_hca_telegram_snapshots_base_month
        CHECK (base_date = date_trunc('month', base_date::timestamp)::date),
    CONSTRAINT ck_meter_hca_telegram_snapshots_driver
        CHECK (driver = 'sontex868'),
    CONSTRAINT ck_meter_hca_telegram_snapshots_frame_hash
        CHECK (octet_length(frame_hash) = 32),
    CONSTRAINT ck_meter_hca_telegram_snapshots_decoded_hash
        CHECK (octet_length(decoded_content_hash) = 32),
    CONSTRAINT ck_meter_hca_telegram_snapshots_versions
        CHECK (
            btrim(decoder_version) <> ''
            AND btrim(hca_normalizer_version) <> ''
            AND btrim(frame_normalizer_version) <> ''
        ),
    CONSTRAINT ck_meter_hca_telegram_snapshots_request
        CHECK (btrim(decode_request_id) <> ''),
    CONSTRAINT ck_meter_hca_telegram_snapshots_supersede
        CHECK (
            (superseded_at IS NULL AND superseded_by_snapshot_id IS NULL)
            OR (
                superseded_at IS NOT NULL
                AND superseded_by_snapshot_id IS NOT NULL
                AND superseded_by_snapshot_id <> id
            )
        ),
    CONSTRAINT uq_meter_hca_telegram_snapshots_decode_version
        UNIQUE (
            raw_telegram_id,
            raw_partition_month,
            decoder_version,
            hca_normalizer_version
        ),
    CONSTRAINT uq_meter_hca_telegram_snapshots_row_identity
        UNIQUE (id, meter_id, raw_telegram_id, raw_partition_month),
    CONSTRAINT uq_meter_hca_telegram_snapshots_identity
        UNIQUE (id, meter_id, raw_telegram_id, raw_partition_month, frame_hash),
    CONSTRAINT uq_meter_hca_telegram_snapshots_full_identity
        UNIQUE (
            id,
            meter_id,
            raw_telegram_id,
            raw_partition_month,
            frame_hash,
            base_date,
            decoder_version,
            hca_normalizer_version
        ),
    CONSTRAINT fk_meter_hca_telegram_snapshots_meter_id_meters
        FOREIGN KEY (meter_id) REFERENCES public.meters (id),
    CONSTRAINT fk_meter_hca_telegram_snapshots_source_stream_id_source_streams
        FOREIGN KEY (source_stream_id) REFERENCES public.source_streams (id),
    CONSTRAINT fk_meter_hca_telegram_snapshots_ingest_source_id_ingest_sources
        FOREIGN KEY (ingest_source_id) REFERENCES public.ingest_sources (id),
    CONSTRAINT fk_meter_hca_telegram_snapshots_frame
        FOREIGN KEY (raw_telegram_id, raw_partition_month, meter_id, frame_hash)
        REFERENCES public.meter_hca_telegram_frames (
            raw_telegram_id, raw_partition_month, meter_id, frame_hash
        ),
    CONSTRAINT fk_meter_hca_telegram_snapshots_superseded_by
        FOREIGN KEY (
            superseded_by_snapshot_id, meter_id, raw_telegram_id, raw_partition_month
        )
        REFERENCES public.meter_hca_telegram_snapshots (
            id, meter_id, raw_telegram_id, raw_partition_month
        )
);

CREATE INDEX ix_meter_hca_telegram_snapshots_telegram
    ON public.meter_hca_telegram_snapshots (raw_telegram_id, raw_partition_month);

CREATE TABLE public.meter_hca_monthly_history (
    id bigint GENERATED BY DEFAULT AS IDENTITY,
    snapshot_id bigint NOT NULL,
    meter_id bigint NOT NULL,
    raw_telegram_id bigint NOT NULL,
    raw_partition_month date NOT NULL,
    frame_hash bytea NOT NULL,
    storage_nr smallint NOT NULL,
    month_offset smallint GENERATED ALWAYS AS (storage_nr - 66) STORED,
    base_date date NOT NULL,
    profile_date date GENERATED ALWAYS AS (
        (base_date + ((storage_nr - 48) * interval '1 month'))::date
    ) STORED,
    hca_value numeric(18, 6) NOT NULL,
    decoder_version text NOT NULL,
    hca_normalizer_version text NOT NULL,
    superseded_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_meter_hca_monthly_history PRIMARY KEY (id),
    CONSTRAINT ck_meter_hca_monthly_history_storage
        CHECK (storage_nr BETWEEN 48 AND 65),
    CONSTRAINT ck_meter_hca_monthly_history_base_month
        CHECK (base_date = date_trunc('month', base_date::timestamp)::date),
    CONSTRAINT ck_meter_hca_monthly_history_frame_hash
        CHECK (octet_length(frame_hash) = 32),
    CONSTRAINT uq_meter_hca_monthly_history_snapshot_storage
        UNIQUE (snapshot_id, storage_nr),
    CONSTRAINT fk_meter_hca_monthly_history_snapshot
        FOREIGN KEY (
            snapshot_id,
            meter_id,
            raw_telegram_id,
            raw_partition_month,
            frame_hash,
            base_date,
            decoder_version,
            hca_normalizer_version
        )
        REFERENCES public.meter_hca_telegram_snapshots (
            id,
            meter_id,
            raw_telegram_id,
            raw_partition_month,
            frame_hash,
            base_date,
            decoder_version,
            hca_normalizer_version
        )
);

DO $$
DECLARE
    radio_count integer;
    radio_kind text;
BEGIN
    SELECT count(*)
      INTO radio_count
      FROM public.source_streams
     WHERE code = 'radio';

    IF radio_count = 0 THEN
        INSERT INTO public.source_streams (code, kind, description)
        VALUES (
            'radio',
            'radio',
            'All Wireless M-Bus frames. ESP and concentrators share this stream.'
        );
    ELSIF radio_count = 1 THEN
        SELECT kind
          INTO radio_kind
          FROM public.source_streams
         WHERE code = 'radio';
        IF radio_kind IS DISTINCT FROM 'radio' THEN
            RAISE EXCEPTION
                '0036 preflight: source_streams code radio exists with kind %',
                radio_kind
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        RAISE EXCEPTION '0036 preflight: source_streams code radio is not unique'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO radio_count
      FROM public.source_streams
     WHERE code = 'radio'
       AND kind = 'radio';
    IF radio_count IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION
            '0036 preflight: expected exactly one source_streams row code=radio kind=radio'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

CREATE FUNCTION public.sjv_hca_telegram_lock_key(
    p_raw_telegram_id bigint,
    p_raw_partition_month date
)
RETURNS bigint
LANGUAGE plpgsql
IMMUTABLE
STRICT
SET search_path = public, pg_temp
AS $$
BEGIN
    IF p_raw_partition_month
       IS DISTINCT FROM date_trunc('month', p_raw_partition_month::timestamp)::date THEN
        RAISE EXCEPTION 'sjv_hca_telegram_lock_key: partition month must be the first day'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN pg_catalog.hashtextextended(
        'sjv.hca.telegram.v1'
            || chr(31)
            || p_raw_telegram_id::text
            || chr(31)
            || to_char(p_raw_partition_month, 'YYYY-MM-DD'),
        83422030
    );
END;
$$;

CREATE FUNCTION public.sjv_hca_lock_meter(p_meter_id bigint)
RETURNS TABLE (
    meter_id bigint,
    status text,
    medium text,
    driver text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    found_id bigint;
    found_status text;
    found_medium text;
    found_driver text;
BEGIN
    IF p_meter_id IS NULL OR p_meter_id <= 0 THEN
        RAISE EXCEPTION 'sjv_hca_lock_meter: meter id must be positive'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT m.id, m.status, m.medium, m.driver
      INTO found_id, found_status, found_medium, found_driver
      FROM public.meters AS m
     WHERE m.id = p_meter_id
     FOR UPDATE OF m;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'sjv_hca_lock_meter: meter % not found', p_meter_id
            USING ERRCODE = 'no_data_found';
    END IF;
    IF found_medium IS DISTINCT FROM 'heat_cost_allocator' THEN
        RAISE EXCEPTION 'sjv_hca_lock_meter: meter % is not heat_cost_allocator', p_meter_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF found_driver IS DISTINCT FROM 'sontex868' THEN
        RAISE EXCEPTION 'sjv_hca_lock_meter: meter % driver is not sontex868', p_meter_id
            USING ERRCODE = 'check_violation';
    END IF;

    meter_id := found_id;
    status := found_status;
    medium := found_medium;
    driver := found_driver;
    RETURN NEXT;
END;
$$;

CREATE FUNCTION public.sjv_hca_lock_telegram(
    p_raw_telegram_id bigint,
    p_raw_partition_month date
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF p_raw_telegram_id IS NULL OR p_raw_telegram_id <= 0 THEN
        RAISE EXCEPTION 'sjv_hca_lock_telegram: raw telegram id must be positive'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_raw_partition_month IS NULL THEN
        RAISE EXCEPTION 'sjv_hca_lock_telegram: partition month is required'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        public.sjv_hca_telegram_lock_key(p_raw_telegram_id, p_raw_partition_month)
    );
END;
$$;

CREATE FUNCTION public.sjv_hca_row_lock(
    p_meter_id bigint,
    p_raw_telegram_id bigint,
    p_raw_partition_month date
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    PERFORM public.sjv_hca_lock_meter(p_meter_id);
    PERFORM public.sjv_hca_lock_telegram(p_raw_telegram_id, p_raw_partition_month);
END;
$$;

CREATE FUNCTION public.sjv_hca_begin_telegram_write(
    p_raw_telegram_id bigint,
    p_raw_partition_month date
)
RETURNS TABLE (
    meter_id bigint,
    canonical_frame bytea,
    frame_hash bytea,
    frame_normalizer_version text,
    access_number smallint,
    telegram_anchor_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    peeked_meter_id bigint;
    locked_meter_id bigint;
    raw_meter_id bigint;
    raw_canonical bytea;
    raw_hash bytea;
    raw_normalizer text;
    raw_access smallint;
    raw_anchor timestamptz;
BEGIN
    IF p_raw_telegram_id IS NULL OR p_raw_telegram_id <= 0 THEN
        RAISE EXCEPTION 'sjv_hca_begin_telegram_write: raw telegram id must be positive'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_raw_partition_month IS NULL THEN
        RAISE EXCEPTION 'sjv_hca_begin_telegram_write: partition month is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_raw_partition_month
       IS DISTINCT FROM date_trunc('month', p_raw_partition_month::timestamp)::date THEN
        RAISE EXCEPTION 'sjv_hca_begin_telegram_write: partition month must be the first day'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT telegrams.meter_id
      INTO peeked_meter_id
      FROM public.raw_telegrams AS telegrams
     WHERE telegrams.id = p_raw_telegram_id
       AND telegrams.partition_month = p_raw_partition_month;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: raw telegram %, % not found',
            p_raw_telegram_id,
            p_raw_partition_month
            USING ERRCODE = 'no_data_found';
    END IF;
    IF peeked_meter_id IS NULL THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: raw telegram %, % has no meter_id',
            p_raw_telegram_id,
            p_raw_partition_month
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT locked.meter_id
      INTO locked_meter_id
      FROM public.sjv_hca_lock_meter(peeked_meter_id) AS locked;

    PERFORM public.sjv_hca_lock_telegram(p_raw_telegram_id, p_raw_partition_month);

    SELECT telegrams.meter_id,
           telegrams.canonical_frame,
           telegrams.frame_hash,
           telegrams.normalizer_version,
           telegrams.access_number,
           telegrams.anchor_at
      INTO raw_meter_id,
           raw_canonical,
           raw_hash,
           raw_normalizer,
           raw_access,
           raw_anchor
      FROM public.raw_telegrams AS telegrams
     WHERE telegrams.id = p_raw_telegram_id
       AND telegrams.partition_month = p_raw_partition_month
     FOR SHARE OF telegrams;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: raw telegram %, % not found',
            p_raw_telegram_id,
            p_raw_partition_month
            USING ERRCODE = 'no_data_found';
    END IF;
    IF raw_meter_id IS DISTINCT FROM locked_meter_id THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: raw telegram meter_id changed'
            USING ERRCODE = 'check_violation';
    END IF;
    IF raw_canonical IS NULL OR octet_length(raw_canonical) = 0 THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: canonical_frame is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF raw_hash IS NULL OR octet_length(raw_hash) <> 32 THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: frame_hash is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF raw_hash IS DISTINCT FROM pg_catalog.sha256(raw_canonical) THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: frame_hash does not match canonical_frame'
            USING ERRCODE = 'check_violation';
    END IF;
    IF raw_normalizer IS NULL OR btrim(raw_normalizer) = '' THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: normalizer_version is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF raw_anchor IS NULL THEN
        RAISE EXCEPTION
            'sjv_hca_begin_telegram_write: anchor_at is missing'
            USING ERRCODE = 'check_violation';
    END IF;

    meter_id := raw_meter_id;
    canonical_frame := raw_canonical;
    frame_hash := raw_hash;
    frame_normalizer_version := raw_normalizer;
    access_number := raw_access;
    telegram_anchor_at := raw_anchor;
    RETURN NEXT;
END;
$$;

CREATE FUNCTION public.sjv_hca_frames_protect()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    raw_meter_id bigint;
    raw_canonical bytea;
    raw_hash bytea;
    raw_normalizer text;
BEGIN
    IF TG_OP = 'DELETE' OR TG_OP = 'TRUNCATE' THEN
        RAISE EXCEPTION 'meter_hca_telegram_frames is append-only'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'meter_hca_telegram_frames cannot be updated'
            USING ERRCODE = 'check_violation';
    END IF;

    PERFORM public.sjv_hca_row_lock(
        NEW.meter_id,
        NEW.raw_telegram_id,
        NEW.raw_partition_month
    );

    IF NEW.canonical_frame IS NULL OR NEW.frame_hash IS NULL THEN
        RAISE EXCEPTION 'meter_hca_telegram_frames requires canonical_frame and frame_hash'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.frame_hash IS DISTINCT FROM pg_catalog.sha256(NEW.canonical_frame) THEN
        RAISE EXCEPTION 'meter_hca_telegram_frames frame_hash does not match canonical_frame'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT telegrams.meter_id,
           telegrams.canonical_frame,
           telegrams.frame_hash,
           telegrams.normalizer_version
      INTO raw_meter_id, raw_canonical, raw_hash, raw_normalizer
      FROM public.raw_telegrams AS telegrams
     WHERE telegrams.id = NEW.raw_telegram_id
       AND telegrams.partition_month = NEW.raw_partition_month
     FOR SHARE OF telegrams;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'meter_hca_telegram_frames insert requires the raw telegram to still exist'
            USING ERRCODE = 'check_violation';
    END IF;
    IF raw_meter_id IS DISTINCT FROM NEW.meter_id
       OR raw_canonical IS DISTINCT FROM NEW.canonical_frame
       OR raw_hash IS DISTINCT FROM NEW.frame_hash
       OR raw_normalizer IS DISTINCT FROM NEW.frame_normalizer_version THEN
        RAISE EXCEPTION
            'meter_hca_telegram_frames identity does not match the raw telegram'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION public.sjv_hca_snapshots_protect()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    archive_meter_id bigint;
    archive_hash bytea;
    archive_normalizer text;
    radio_id bigint;
    radio_count integer;
    receipt_count integer;
    receipt_source_id bigint;
    found_medium text;
    found_driver text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'meter_hca_telegram_snapshots cannot be deleted'
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        -- The target snapshot row is already locked. Reacquiring meter or
        -- telegram locks here would invert the INSERT lock order.
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.meter_id IS DISTINCT FROM OLD.meter_id
           OR NEW.source_stream_id IS DISTINCT FROM OLD.source_stream_id
           OR NEW.ingest_source_id IS DISTINCT FROM OLD.ingest_source_id
           OR NEW.raw_telegram_id IS DISTINCT FROM OLD.raw_telegram_id
           OR NEW.raw_partition_month IS DISTINCT FROM OLD.raw_partition_month
           OR NEW.frame_hash IS DISTINCT FROM OLD.frame_hash
           OR NEW.access_number IS DISTINCT FROM OLD.access_number
           OR NEW.telegram_anchor_at IS DISTINCT FROM OLD.telegram_anchor_at
           OR NEW.current_consumption_hca IS DISTINCT FROM OLD.current_consumption_hca
           OR NEW.consumption_at_set_date_hca IS DISTINCT FROM OLD.consumption_at_set_date_hca
           OR NEW.base_date IS DISTINCT FROM OLD.base_date
           OR NEW.set_date_text IS DISTINCT FROM OLD.set_date_text
           OR NEW.decoder_version IS DISTINCT FROM OLD.decoder_version
           OR NEW.hca_normalizer_version IS DISTINCT FROM OLD.hca_normalizer_version
           OR NEW.frame_normalizer_version IS DISTINCT FROM OLD.frame_normalizer_version
           OR NEW.driver IS DISTINCT FROM OLD.driver
           OR NEW.decoded_content_hash IS DISTINCT FROM OLD.decoded_content_hash
           OR NEW.decode_request_id IS DISTINCT FROM OLD.decode_request_id
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION
                'meter_hca_telegram_snapshots update is limited to active-to-superseded'
                USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.superseded_at IS NOT NULL
           OR OLD.superseded_by_snapshot_id IS NOT NULL
           OR NEW.superseded_at IS NULL
           OR NEW.superseded_by_snapshot_id IS NULL THEN
            RAISE EXCEPTION
                'meter_hca_telegram_snapshots may only change from active to superseded'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    PERFORM public.sjv_hca_row_lock(
        NEW.meter_id,
        NEW.raw_telegram_id,
        NEW.raw_partition_month
    );

    IF NEW.superseded_at IS NOT NULL OR NEW.superseded_by_snapshot_id IS NOT NULL THEN
        RAISE EXCEPTION 'meter_hca_telegram_snapshots insert must be active'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT m.medium, m.driver
      INTO found_medium, found_driver
      FROM public.meters AS m
     WHERE m.id = NEW.meter_id;
    IF found_medium IS DISTINCT FROM 'heat_cost_allocator'
       OR found_driver IS DISTINCT FROM 'sontex868' THEN
        RAISE EXCEPTION
            'meter_hca_telegram_snapshots require a sontex868 heat_cost_allocator meter'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT frames.meter_id, frames.frame_hash, frames.frame_normalizer_version
      INTO archive_meter_id, archive_hash, archive_normalizer
      FROM public.meter_hca_telegram_frames AS frames
     WHERE frames.raw_telegram_id = NEW.raw_telegram_id
       AND frames.raw_partition_month = NEW.raw_partition_month;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'meter_hca_telegram_snapshots require an archived frame'
            USING ERRCODE = 'check_violation';
    END IF;
    IF archive_meter_id IS DISTINCT FROM NEW.meter_id
       OR archive_hash IS DISTINCT FROM NEW.frame_hash
       OR archive_normalizer IS DISTINCT FROM NEW.frame_normalizer_version THEN
        RAISE EXCEPTION
            'meter_hca_telegram_snapshots identity does not match the archived frame'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO radio_count
      FROM public.source_streams AS streams
     WHERE streams.code = 'radio'
       AND streams.kind = 'radio';
    IF radio_count IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION
            'meter_hca_telegram_snapshots require exactly one radio source stream'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT streams.id
      INTO radio_id
      FROM public.source_streams AS streams
     WHERE streams.code = 'radio'
       AND streams.kind = 'radio';
    IF NEW.source_stream_id IS DISTINCT FROM radio_id THEN
        RAISE EXCEPTION
            'meter_hca_telegram_snapshots source_stream_id must be the radio stream'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Founding provenance is the trusted receipt that created the raw
    -- telegram. Current ingest writes that receipt as accepted. Later
    -- duplicate and duplicate_delivery rows attach to the same raw id and
    -- are not founding receipts. Schema has no unique founding-receipt
    -- constraint, so anything other than exactly one accepted row is
    -- ambiguous and rejected. Selection does not use MIN/MAX or row order.
    SELECT count(*)
      INTO receipt_count
      FROM public.ingest_receipts AS receipts
     WHERE receipts.raw_telegram_id = NEW.raw_telegram_id
       AND receipts.raw_partition_month = NEW.raw_partition_month
       AND receipts.status = 'accepted';
    IF receipt_count IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION
            'meter_hca_telegram_snapshots require exactly one founding accepted receipt'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT receipts.ingest_source_id
      INTO STRICT receipt_source_id
      FROM public.ingest_receipts AS receipts
     WHERE receipts.raw_telegram_id = NEW.raw_telegram_id
       AND receipts.raw_partition_month = NEW.raw_partition_month
       AND receipts.status = 'accepted';
    IF receipt_source_id IS DISTINCT FROM NEW.ingest_source_id THEN
        RAISE EXCEPTION
            'meter_hca_telegram_snapshots ingest_source_id must match the founding accepted receipt'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE FUNCTION public.sjv_hca_history_protect()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'meter_hca_monthly_history cannot be deleted'
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        -- The target history row is already locked. Reacquiring meter or
        -- telegram locks here would invert the INSERT lock order.
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.snapshot_id IS DISTINCT FROM OLD.snapshot_id
           OR NEW.meter_id IS DISTINCT FROM OLD.meter_id
           OR NEW.raw_telegram_id IS DISTINCT FROM OLD.raw_telegram_id
           OR NEW.raw_partition_month IS DISTINCT FROM OLD.raw_partition_month
           OR NEW.frame_hash IS DISTINCT FROM OLD.frame_hash
           OR NEW.storage_nr IS DISTINCT FROM OLD.storage_nr
           OR NEW.month_offset IS DISTINCT FROM OLD.month_offset
           OR NEW.base_date IS DISTINCT FROM OLD.base_date
           OR NEW.profile_date IS DISTINCT FROM OLD.profile_date
           OR NEW.hca_value IS DISTINCT FROM OLD.hca_value
           OR NEW.decoder_version IS DISTINCT FROM OLD.decoder_version
           OR NEW.hca_normalizer_version IS DISTINCT FROM OLD.hca_normalizer_version
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION
                'meter_hca_monthly_history update is limited to superseded_at'
                USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.superseded_at IS NOT NULL OR NEW.superseded_at IS NULL THEN
            RAISE EXCEPTION
                'meter_hca_monthly_history superseded_at may only change from null to a timestamp'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    PERFORM public.sjv_hca_row_lock(
        NEW.meter_id,
        NEW.raw_telegram_id,
        NEW.raw_partition_month
    );
    IF NEW.superseded_at IS NOT NULL THEN
        RAISE EXCEPTION 'meter_hca_monthly_history insert must be active'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION public.sjv_hca_protect_truncate()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
    RAISE EXCEPTION '% cannot be truncated', TG_TABLE_NAME
        USING ERRCODE = 'check_violation';
END;
$$;

CREATE FUNCTION public.sjv_hca_profile_complete()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    snap_id bigint;
    snap public.meter_hca_telegram_snapshots%ROWTYPE;
    hist_count integer;
    distinct_storage integer;
    min_storage smallint;
    max_storage smallint;
    missing integer;
    mismatch integer;
BEGIN
    IF TG_TABLE_NAME = 'meter_hca_telegram_snapshots' THEN
        snap_id := NEW.id;
    ELSE
        snap_id := NEW.snapshot_id;
    END IF;

    SELECT snapshots.*
      INTO snap
      FROM public.meter_hca_telegram_snapshots AS snapshots
     WHERE snapshots.id = snap_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'HCA snapshot % is missing at commit', snap_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*),
           count(DISTINCT history.storage_nr),
           min(history.storage_nr),
           max(history.storage_nr)
      INTO hist_count, distinct_storage, min_storage, max_storage
      FROM public.meter_hca_monthly_history AS history
     WHERE history.snapshot_id = snap_id;

    IF hist_count IS DISTINCT FROM 18
       OR distinct_storage IS DISTINCT FROM 18
       OR min_storage IS DISTINCT FROM 48
       OR max_storage IS DISTINCT FROM 65 THEN
        RAISE EXCEPTION
            'HCA snapshot % must have exactly registers 48 through 65',
            snap_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO missing
      FROM generate_series(48, 65) AS expected(storage_nr)
     WHERE NOT EXISTS (
        SELECT 1
          FROM public.meter_hca_monthly_history AS history
         WHERE history.snapshot_id = snap_id
           AND history.storage_nr = expected.storage_nr
     );
    IF missing IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION
            'HCA snapshot % is missing a required storage_nr',
            snap_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO mismatch
      FROM public.meter_hca_monthly_history AS history
     WHERE history.snapshot_id = snap_id
       AND (
            history.meter_id IS DISTINCT FROM snap.meter_id
            OR history.raw_telegram_id IS DISTINCT FROM snap.raw_telegram_id
            OR history.raw_partition_month IS DISTINCT FROM snap.raw_partition_month
            OR history.frame_hash IS DISTINCT FROM snap.frame_hash
            OR history.base_date IS DISTINCT FROM snap.base_date
            OR history.decoder_version IS DISTINCT FROM snap.decoder_version
            OR history.hca_normalizer_version IS DISTINCT FROM snap.hca_normalizer_version
            OR (history.superseded_at IS NULL) IS DISTINCT FROM (snap.superseded_at IS NULL)
       );
    IF mismatch IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION
            'HCA snapshot % history identity or superseded_at does not match the snapshot',
            snap_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NULL;
END;
$$;

CREATE FUNCTION public.sjv_hca_snapshot_activity()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    telegram_id bigint;
    telegram_month date;
    telegram_meter bigint;
    active_count integer;
    replaced public.meter_hca_telegram_snapshots%ROWTYPE;
    cursor_id bigint;
    next_id bigint;
    seen bigint[];
    active_id bigint;
    hops integer;
BEGIN
    telegram_id := NEW.raw_telegram_id;
    telegram_month := NEW.raw_partition_month;
    telegram_meter := NEW.meter_id;

    SELECT count(*)
      INTO active_count
      FROM public.meter_hca_telegram_snapshots AS snapshots
     WHERE snapshots.raw_telegram_id = telegram_id
       AND snapshots.raw_partition_month = telegram_month
       AND snapshots.superseded_at IS NULL;
    IF active_count IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION
            'HCA telegram %, % must have exactly one active snapshot',
            telegram_id,
            telegram_month
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT snapshots.id
      INTO active_id
      FROM public.meter_hca_telegram_snapshots AS snapshots
     WHERE snapshots.raw_telegram_id = telegram_id
       AND snapshots.raw_partition_month = telegram_month
       AND snapshots.superseded_at IS NULL;

    FOR replaced IN
        SELECT snapshots.*
          FROM public.meter_hca_telegram_snapshots AS snapshots
         WHERE snapshots.raw_telegram_id = telegram_id
           AND snapshots.raw_partition_month = telegram_month
           AND snapshots.superseded_at IS NOT NULL
    LOOP
        IF replaced.meter_id IS DISTINCT FROM telegram_meter THEN
            RAISE EXCEPTION
                'HCA superseded snapshot % belongs to another meter',
                replaced.id
                USING ERRCODE = 'check_violation';
        END IF;
        cursor_id := replaced.superseded_by_snapshot_id;
        seen := ARRAY[replaced.id];
        hops := 0;
        LOOP
            hops := hops + 1;
            IF hops > 1000 THEN
                RAISE EXCEPTION
                    'HCA superseded snapshot % chain is too long',
                    replaced.id
                    USING ERRCODE = 'check_violation';
            END IF;
            IF cursor_id IS NULL OR cursor_id = ANY (seen) THEN
                RAISE EXCEPTION
                    'HCA superseded snapshot % does not lead to the active snapshot',
                    replaced.id
                    USING ERRCODE = 'check_violation';
            END IF;
            SELECT snapshots.superseded_by_snapshot_id
              INTO next_id
              FROM public.meter_hca_telegram_snapshots AS snapshots
             WHERE snapshots.id = cursor_id
               AND snapshots.meter_id = telegram_meter
               AND snapshots.raw_telegram_id = telegram_id
               AND snapshots.raw_partition_month = telegram_month;
            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'HCA superseded_by_snapshot_id % is not on the same telegram',
                    cursor_id
                    USING ERRCODE = 'check_violation';
            END IF;
            IF next_id IS NULL THEN
                IF cursor_id IS DISTINCT FROM active_id THEN
                    RAISE EXCEPTION
                        'HCA superseded snapshot % does not end at the active snapshot',
                        replaced.id
                        USING ERRCODE = 'check_violation';
                END IF;
                EXIT;
            END IF;
            seen := seen || cursor_id;
            cursor_id := next_id;
        END LOOP;
    END LOOP;

    RETURN NULL;
END;
$$;

ALTER TABLE public.meter_hca_telegram_frames OWNER TO sjv_owner;
ALTER TABLE public.meter_hca_telegram_snapshots OWNER TO sjv_owner;
ALTER TABLE public.meter_hca_monthly_history OWNER TO sjv_owner;

ALTER FUNCTION public.sjv_hca_telegram_lock_key(bigint, date) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_lock_meter(bigint) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_lock_telegram(bigint, date) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_row_lock(bigint, bigint, date) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_begin_telegram_write(bigint, date) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_frames_protect() OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_snapshots_protect() OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_history_protect() OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_protect_truncate() OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_profile_complete() OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_hca_snapshot_activity() OWNER TO sjv_owner;

CREATE TRIGGER trg_meter_hca_frames_protect
BEFORE INSERT OR UPDATE OR DELETE ON public.meter_hca_telegram_frames
FOR EACH ROW
EXECUTE FUNCTION public.sjv_hca_frames_protect();

CREATE TRIGGER trg_meter_hca_frames_protect_truncate
BEFORE TRUNCATE ON public.meter_hca_telegram_frames
FOR EACH STATEMENT
EXECUTE FUNCTION public.sjv_hca_protect_truncate();

CREATE TRIGGER trg_meter_hca_snapshots_protect
BEFORE INSERT OR UPDATE OR DELETE ON public.meter_hca_telegram_snapshots
FOR EACH ROW
EXECUTE FUNCTION public.sjv_hca_snapshots_protect();

CREATE TRIGGER trg_meter_hca_snapshots_protect_truncate
BEFORE TRUNCATE ON public.meter_hca_telegram_snapshots
FOR EACH STATEMENT
EXECUTE FUNCTION public.sjv_hca_protect_truncate();

CREATE TRIGGER trg_meter_hca_history_protect
BEFORE INSERT OR UPDATE OR DELETE ON public.meter_hca_monthly_history
FOR EACH ROW
EXECUTE FUNCTION public.sjv_hca_history_protect();

CREATE TRIGGER trg_meter_hca_history_protect_truncate
BEFORE TRUNCATE ON public.meter_hca_monthly_history
FOR EACH STATEMENT
EXECUTE FUNCTION public.sjv_hca_protect_truncate();

CREATE CONSTRAINT TRIGGER trg_meter_hca_snapshots_complete
AFTER INSERT ON public.meter_hca_telegram_snapshots
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION public.sjv_hca_profile_complete();

CREATE CONSTRAINT TRIGGER trg_meter_hca_history_complete
AFTER INSERT OR UPDATE ON public.meter_hca_monthly_history
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION public.sjv_hca_profile_complete();

CREATE CONSTRAINT TRIGGER trg_meter_hca_snapshots_activity
AFTER INSERT OR UPDATE OF superseded_at, superseded_by_snapshot_id
ON public.meter_hca_telegram_snapshots
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION public.sjv_hca_snapshot_activity();

REVOKE ALL ON FUNCTION public.sjv_hca_telegram_lock_key(bigint, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_lock_meter(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_lock_telegram(bigint, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_row_lock(bigint, bigint, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_begin_telegram_write(bigint, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_frames_protect() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_snapshots_protect() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_history_protect() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_protect_truncate() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_profile_complete() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_hca_snapshot_activity() FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.sjv_hca_begin_telegram_write(bigint, date) TO sjv_worker;

-- Application roles keep no INSERT, UPDATE or DELETE on the HCA tables.
-- sjv_worker may SELECT and may take the telegram write locks through
-- sjv_hca_begin_telegram_write. A future SECURITY DEFINER writer must be
-- owned by sjv_owner, keep search_path pinned, revoke EXECUTE from PUBLIC,
-- and grant EXECUTE only to the decode role. Direct table DML must stay
-- unavailable to sjv_readonly, sjv_api, sjv_collector, sjv_worker,
-- sjv_maintenance, sjv_provision and pgbackrest.

REVOKE ALL ON TABLE public.meter_hca_telegram_frames FROM PUBLIC;
REVOKE ALL ON TABLE public.meter_hca_telegram_snapshots FROM PUBLIC;
REVOKE ALL ON TABLE public.meter_hca_monthly_history FROM PUBLIC;
REVOKE ALL ON TABLE public.meter_hca_telegram_frames
    FROM sjv_readonly, sjv_api, sjv_collector, sjv_worker, sjv_maintenance,
         sjv_provision, pgbackrest;
REVOKE ALL ON TABLE public.meter_hca_telegram_snapshots
    FROM sjv_readonly, sjv_api, sjv_collector, sjv_worker, sjv_maintenance,
         sjv_provision, pgbackrest;
REVOKE ALL ON TABLE public.meter_hca_monthly_history
    FROM sjv_readonly, sjv_api, sjv_collector, sjv_worker, sjv_maintenance,
         sjv_provision, pgbackrest;

GRANT SELECT ON TABLE public.meter_hca_telegram_frames TO sjv_worker;
GRANT SELECT ON TABLE public.meter_hca_telegram_snapshots TO sjv_worker;
GRANT SELECT ON TABLE public.meter_hca_monthly_history TO sjv_worker;

REVOKE ALL ON SEQUENCE public.meter_hca_telegram_snapshots_id_seq
    FROM PUBLIC, sjv_readonly, sjv_api, sjv_collector, sjv_worker,
         sjv_maintenance, sjv_provision, pgbackrest;
REVOKE ALL ON SEQUENCE public.meter_hca_monthly_history_id_seq
    FROM PUBLIC, sjv_readonly, sjv_api, sjv_collector, sjv_worker,
         sjv_maintenance, sjv_provision, pgbackrest;

RESET ROLE;
