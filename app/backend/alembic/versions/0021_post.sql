-- 0021: retention tiers (R27, R36, R39).
--   24 months: ingest_dedup_candidates, ingest_rejections, decoded_observations,
--              ingest_fragments, ingest_fragment_sets, raw_telegrams.
--   36 months: ingest_payloads, ingest_payload_items, ingest_receipts,
--              device_telemetry (0022), raw_telegram_daily.
--   12 months: device_events.
--   60 days by age: ingest_message_keys, telegram_dedup_keys, device_boots.
-- One sjv_retain_ingest_month call runs the 24-month steps for a month older
-- than 24 months and adds the 36-month steps once the month is older than 36.
-- The month-scoped message_keys and telegram_dedup_keys steps stay: they clear
-- foreign keys to receipts and raw_telegrams right before those partitions go.

CREATE FUNCTION sjv_retention_month_older(month_start date, p_months integer)
RETURNS date
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    month date;
    cutoff date;
BEGIN
    IF month_start IS NULL THEN
        RAISE EXCEPTION 'retention month is required';
    END IF;
    IF p_months IS NULL OR p_months < 1 THEN
        RAISE EXCEPTION 'retention age must be positive';
    END IF;
    month := date_trunc('month', month_start::timestamp)::date;
    IF month IS DISTINCT FROM month_start THEN
        RAISE EXCEPTION 'retention month must be the first day of a month';
    END IF;
    cutoff := (
        date_trunc('month', (now() AT TIME ZONE 'UTC')) - make_interval(months => p_months)
    )::date;
    IF month >= cutoff THEN
        RAISE EXCEPTION 'retention month is not older than % months', p_months;
    END IF;
    RETURN month;
END;
$$;

CREATE OR REPLACE FUNCTION sjv_retention_month_ok(month_start date)
RETURNS date
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    RETURN sjv_retention_month_older(month_start, 24);
END;
$$;

-- raw_daily_missing: a raw telegram of a known meter whose Prague day has no
-- keeper in raw_telegram_daily. Dropping the month would lose the only copy of
-- that day. Rows without meter_id cannot have a keeper and do not block.
CREATE OR REPLACE FUNCTION sjv_retention_defer_reason(month_start date)
RETURNS text
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    month date := month_start;
    start_at timestamptz;
    end_at timestamptz;
    cutoff date;
    remaining bigint;
BEGIN
    IF EXISTS (
        SELECT 1 FROM decode_queue WHERE raw_partition_month = month
    ) THEN
        RETURN 'decode_queue';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM raw_telegrams AS telegrams
        WHERE telegrams.partition_month = month
          AND telegrams.decode_status = 'decoded'
          AND NOT EXISTS (
              SELECT 1 FROM meter_readings AS readings
              WHERE readings.source_key = 'raw:' || telegrams.id::text
          )
    ) THEN
        RETURN 'decoded_without_reading';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM raw_telegrams AS telegrams
        WHERE telegrams.partition_month = month
          AND telegrams.meter_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM raw_telegram_daily AS keepers
              WHERE keepers.meter_id = telegrams.meter_id
                AND keepers.day = (telegrams.anchor_at AT TIME ZONE 'Europe/Prague')::date
          )
    ) THEN
        RETURN 'raw_daily_missing';
    END IF;

    start_at := month::timestamp AT TIME ZONE 'UTC';
    end_at := (month + interval '1 month')::timestamp AT TIME ZONE 'UTC';
    cutoff := (date_trunc('month', (now() AT TIME ZONE 'UTC')) - interval '24 months')::date;
    SELECT count(*) INTO remaining
    FROM (
        SELECT 1
        FROM ingest_receipts
        WHERE payload_partition_month = month AND partition_month <> month
        UNION ALL
        SELECT 1
        FROM ingest_payload_items
        WHERE payload_partition_month = month AND partition_month <> month
        UNION ALL
        SELECT 1
        FROM decoded_observations
        WHERE payload_partition_month = month AND partition_month <> month
        UNION ALL
        SELECT 1
        FROM ingest_rejections
        WHERE payload_partition_month = month AND partition_month <> month
        UNION ALL
        SELECT 1
        FROM ingest_fragments
        WHERE payload_partition_month = month
          AND (
              received_at IS NULL
              OR received_at < start_at
              OR received_at >= end_at
          )
        UNION ALL
        SELECT 1
        FROM ingest_fragment_sets AS sets
        WHERE sets.assembled_payload_partition_month = month
          AND NOT (
              sets.first_received_at IS NOT NULL
              AND date_trunc('month', sets.first_received_at AT TIME ZONE 'UTC')::date < cutoff
              AND NOT EXISTS (
                  SELECT 1 FROM ingest_fragments AS fragments
                  WHERE fragments.fragment_set_id = sets.id
                    AND (
                        fragments.received_at IS NULL
                        OR fragments.received_at < start_at
                        OR fragments.received_at >= end_at
                    )
              )
              AND NOT EXISTS (
                  SELECT 1 FROM ingest_receipts AS receipts
                  WHERE receipts.payload_id = sets.assembled_payload_id
                    AND receipts.payload_partition_month = month
                    AND receipts.partition_month <> month
              )
              AND NOT EXISTS (
                  SELECT 1 FROM ingest_payload_items AS items
                  WHERE items.payload_id = sets.assembled_payload_id
                    AND items.payload_partition_month = month
                    AND items.partition_month <> month
              )
              AND NOT EXISTS (
                  SELECT 1 FROM decoded_observations AS observations
                  WHERE observations.payload_id = sets.assembled_payload_id
                    AND observations.payload_partition_month = month
                    AND observations.partition_month <> month
              )
              AND NOT EXISTS (
                  SELECT 1 FROM ingest_rejections AS rejections
                  WHERE rejections.payload_id = sets.assembled_payload_id
                    AND rejections.payload_partition_month = month
                    AND rejections.partition_month <> month
              )
              AND NOT EXISTS (
                  SELECT 1 FROM ingest_fragments AS fragments
                  WHERE fragments.payload_id = sets.assembled_payload_id
                    AND fragments.payload_partition_month = month
                    AND (
                        fragments.received_at IS NULL
                        OR fragments.received_at < start_at
                        OR fragments.received_at >= end_at
                    )
              )
              AND NOT EXISTS (
                  SELECT 1 FROM ingest_fragment_sets AS other
                  WHERE other.id <> sets.id
                    AND other.assembled_payload_id = sets.assembled_payload_id
                    AND other.assembled_payload_partition_month = month
              )
          )
    ) AS refs;
    IF remaining <> 0 THEN
        RETURN 'payload_references';
    END IF;
    RETURN NULL;
END;
$$;

-- The allowlist compares names: device_telemetry does not exist until 0022,
-- and a regclass literal for it would fail every call.
CREATE OR REPLACE FUNCTION sjv_retention_detach(parent regclass, month_start date)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    parent_schema text;
    parent_name text;
    child text;
    found text;
    bound text;
    expected_from text;
    expected_to text;
    deleted bigint;
BEGIN
    SELECT namespaces.nspname, relations.relname
    INTO parent_schema, parent_name
    FROM pg_class AS relations
    JOIN pg_namespace AS namespaces ON namespaces.oid = relations.relnamespace
    WHERE relations.oid = parent;
    IF NOT coalesce(
        parent_schema = 'public'
        AND parent_name = ANY (ARRAY[
            'ingest_dedup_candidates',
            'ingest_receipts',
            'ingest_rejections',
            'decoded_observations',
            'ingest_payload_items',
            'ingest_payloads',
            'raw_telegrams',
            'device_telemetry',
            'device_events'
        ]::text[]),
        false
    ) THEN
        RAISE EXCEPTION 'retention parent is not a month table';
    END IF;
    child := parent_name || '_p' || to_char(month_start, 'YYYYMM');
    expected_from := to_char(month_start, 'YYYY-MM-DD');
    expected_to := to_char((month_start + interval '1 month')::date, 'YYYY-MM-DD');
    SELECT relations.relname, pg_get_expr(relations.relpartbound, relations.oid)
    INTO found, bound
    FROM pg_class AS relations
    JOIN pg_inherits AS inheritance ON inheritance.inhrelid = relations.oid
    WHERE inheritance.inhparent = parent
      AND relations.relname = child;
    IF found IS NULL THEN
        RETURN -1;
    END IF;
    IF bound NOT LIKE '%' || expected_from || '%'
       OR bound NOT LIKE '%' || expected_to || '%' THEN
        RAISE EXCEPTION 'partition bound % does not match %', bound, month_start;
    END IF;
    EXECUTE format('SELECT count(*) FROM %I', child) INTO deleted;
    EXECUTE format('ALTER TABLE %I DETACH PARTITION %I', parent_name, child);
    EXECUTE format('DROP TABLE %I', child);
    RETURN deleted;
END;
$$;

CREATE OR REPLACE FUNCTION sjv_retention_apply_step(month_start date, step text)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    deleted bigint;
    start_at timestamptz;
    end_at timestamptz;
    cutoff date;
    parent regclass;
    blocked text;
BEGIN
    IF NOT sjv_retention_lock_held() THEN
        RAISE EXCEPTION 'retention lock is not held';
    END IF;
    PERFORM sjv_retention_month_ok(month_start);
    IF step IN (
        'message_keys',
        'receipts',
        'payload_items',
        'payload_references',
        'payloads',
        'device_telemetry'
    ) THEN
        PERFORM sjv_retention_month_older(month_start, 36);
    END IF;
    blocked := sjv_retention_defer_reason(month_start);
    IF blocked IS NOT NULL THEN
        RAISE EXCEPTION 'retention month is deferred: %', blocked;
    END IF;
    IF step = 'message_keys' THEN
        DELETE FROM ingest_message_keys WHERE receipt_partition_month = month_start;
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSIF step = 'fragments' THEN
        start_at := month_start::timestamp AT TIME ZONE 'UTC';
        end_at := (month_start + interval '1 month')::timestamp AT TIME ZONE 'UTC';
        DELETE FROM ingest_fragments
        WHERE received_at >= start_at AND received_at < end_at;
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSIF step = 'fragment_sets' THEN
        cutoff := (date_trunc('month', (now() AT TIME ZONE 'UTC')) - interval '24 months')::date;
        DELETE FROM ingest_fragment_sets AS sets
        WHERE sets.first_received_at IS NOT NULL
          AND date_trunc('month', sets.first_received_at AT TIME ZONE 'UTC')::date < cutoff
          AND NOT EXISTS (
              SELECT 1 FROM ingest_fragments AS fragments
              WHERE fragments.fragment_set_id = sets.id
          )
          AND (
              (
                  sets.assembled_payload_id IS NULL
                  AND date_trunc('month', sets.first_received_at AT TIME ZONE 'UTC')::date = month_start
              )
              OR (
                  sets.assembled_payload_partition_month = month_start
                  AND NOT EXISTS (
                      SELECT 1 FROM ingest_receipts AS receipts
                      WHERE receipts.payload_id = sets.assembled_payload_id
                        AND receipts.payload_partition_month = month_start
                        AND receipts.partition_month <> month_start
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM ingest_payload_items AS items
                      WHERE items.payload_id = sets.assembled_payload_id
                        AND items.payload_partition_month = month_start
                        AND items.partition_month <> month_start
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM decoded_observations AS observations
                      WHERE observations.payload_id = sets.assembled_payload_id
                        AND observations.payload_partition_month = month_start
                        AND observations.partition_month <> month_start
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM ingest_rejections AS rejections
                      WHERE rejections.payload_id = sets.assembled_payload_id
                        AND rejections.payload_partition_month = month_start
                        AND rejections.partition_month <> month_start
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM ingest_fragments AS fragments
                      WHERE fragments.payload_id = sets.assembled_payload_id
                        AND fragments.payload_partition_month = month_start
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM ingest_fragment_sets AS other
                      WHERE other.id <> sets.id
                        AND other.assembled_payload_id = sets.assembled_payload_id
                        AND other.assembled_payload_partition_month = month_start
                  )
              )
          );
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSIF step = 'telegram_dedup_keys' THEN
        DELETE FROM telegram_dedup_keys WHERE raw_partition_month = month_start;
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSIF step = 'payload_references' THEN
        deleted := sjv_retention_actual_payload_refs(month_start);
        IF deleted <> 0 THEN
            RAISE EXCEPTION 'payload references remain';
        END IF;
        deleted := 0;
    ELSIF step = 'dedup_candidates' THEN
        parent := 'public.ingest_dedup_candidates'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSIF step = 'receipts' THEN
        parent := 'public.ingest_receipts'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSIF step = 'rejections' THEN
        parent := 'public.ingest_rejections'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSIF step = 'observations' THEN
        parent := 'public.decoded_observations'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSIF step = 'payload_items' THEN
        parent := 'public.ingest_payload_items'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSIF step = 'payloads' THEN
        parent := 'public.ingest_payloads'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSIF step = 'device_telemetry' THEN
        parent := to_regclass('public.device_telemetry');
        IF parent IS NULL THEN
            deleted := -1;
        ELSE
            deleted := sjv_retention_detach(parent, month_start);
        END IF;
    ELSIF step = 'raw_telegrams' THEN
        parent := 'public.raw_telegrams'::regclass;
        deleted := sjv_retention_detach(parent, month_start);
    ELSE
        RAISE EXCEPTION 'unknown retention step %', step;
    END IF;

    IF deleted < 0 THEN
        INSERT INTO retention_log (partition_month, step, result, reason, row_count)
        VALUES (month_start, step, 'completed', 'absent', 0);
    ELSE
        INSERT INTO retention_log (partition_month, step, result, row_count)
        VALUES (month_start, step, 'completed', deleted);
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION sjv_retention_log_failed(month_start date, step text, reason text)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF step = 'device_events' THEN
        PERFORM sjv_retention_month_older(month_start, 12);
    ELSIF step IN (
        'message_keys_age',
        'telegram_dedup_keys_age',
        'device_boots_age',
        'raw_telegram_daily'
    ) THEN
        IF month_start IS NULL
           OR date_trunc('month', month_start::timestamp)::date IS DISTINCT FROM month_start THEN
            RAISE EXCEPTION 'retention month must be the first day of a month';
        END IF;
    ELSE
        PERFORM sjv_retention_month_ok(month_start);
    END IF;
    IF step IS NULL OR step <> ALL (ARRAY[
        'message_keys',
        'dedup_candidates',
        'receipts',
        'rejections',
        'observations',
        'fragments',
        'fragment_sets',
        'payload_items',
        'payload_references',
        'payloads',
        'device_telemetry',
        'telegram_dedup_keys',
        'raw_telegrams',
        'device_events',
        'raw_telegram_daily',
        'message_keys_age',
        'telegram_dedup_keys_age',
        'device_boots_age'
    ]::text[]) THEN
        RAISE EXCEPTION 'retention failure step is not allowed';
    END IF;
    IF reason IS NULL OR btrim(reason) = '' THEN
        RAISE EXCEPTION 'retention failure reason is empty';
    END IF;
    INSERT INTO retention_log (partition_month, step, result, reason)
    VALUES (month_start, step, 'failed', reason);
END;
$$;

CREATE OR REPLACE PROCEDURE sjv_retain_ingest_month(month_start date)
LANGUAGE plpgsql
AS $$
DECLARE
    month date;
    reason text;
    step text;
    long_tier boolean;
    steps text[] := ARRAY[
        'message_keys',
        'dedup_candidates',
        'receipts',
        'rejections',
        'observations',
        'fragments',
        'fragment_sets',
        'payload_items',
        'payload_references',
        'payloads',
        'device_telemetry',
        'telegram_dedup_keys',
        'raw_telegrams'
    ];
    long_steps text[] := ARRAY[
        'message_keys',
        'receipts',
        'payload_items',
        'payload_references',
        'payloads',
        'device_telemetry'
    ];
BEGIN
    -- An enclosing transaction cannot be committed from here. Fail before the
    -- session lock exists. A later COMMIT still cannot be caught in this
    -- procedure: an EXCEPTION block would forbid COMMIT.
    COMMIT;
    CALL public.sjv_retention_capture_gate(month_start, month, reason);
    IF reason IS NOT NULL THEN
        COMMIT;
        PERFORM pg_catalog.pg_advisory_unlock(83422027);
        RETURN;
    END IF;

    long_tier := month < (
        date_trunc('month', (pg_catalog.now() AT TIME ZONE 'UTC')) - interval '36 months'
    )::date;
    FOREACH step IN ARRAY steps LOOP
        IF long_tier OR step <> ALL (long_steps) THEN
            CALL public.sjv_retention_apply_one(month, step);
            COMMIT;
        END IF;
    END LOOP;
    PERFORM pg_catalog.pg_advisory_unlock(83422027);
END;
$$;

-- 60-day keys and boot epochs. The cutoff is fixed here, not a parameter, so
-- the caller cannot shorten it. Rows without any timestamp are never removed.
CREATE FUNCTION sjv_retention_delete_aged(step text, batch_size integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    cutoff timestamptz;
    deleted bigint;
BEGIN
    IF batch_size IS NULL OR batch_size < 1 OR batch_size > 100000 THEN
        RAISE EXCEPTION 'retention batch size must be between 1 and 100000';
    END IF;
    cutoff := now() - interval '60 days';
    IF step = 'message_keys_age' THEN
        DELETE FROM ingest_message_keys AS keys
        WHERE (keys.ingest_source_id, keys.msg_key_namespace, keys.msg_key, keys.item_index) IN (
            SELECT aged.ingest_source_id, aged.msg_key_namespace, aged.msg_key, aged.item_index
            FROM ingest_message_keys AS aged
            WHERE coalesce(aged.last_received_at, aged.first_received_at) < cutoff
            LIMIT batch_size
        );
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSIF step = 'telegram_dedup_keys_age' THEN
        DELETE FROM telegram_dedup_keys AS keys
        WHERE keys.id IN (
            SELECT aged.id
            FROM telegram_dedup_keys AS aged
            WHERE aged.created_at < cutoff
            LIMIT batch_size
        );
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSIF step = 'device_boots_age' THEN
        DELETE FROM device_boots AS boots
        WHERE (boots.device_id, boots.instance_id, boots.boot_counter) IN (
            SELECT aged.device_id, aged.instance_id, aged.boot_counter
            FROM device_boots AS aged
            WHERE coalesce(aged.last_seen_at, aged.first_seen_at) < cutoff
            LIMIT batch_size
        );
        GET DIAGNOSTICS deleted = ROW_COUNT;
    ELSE
        RAISE EXCEPTION 'unknown aged retention step %', step;
    END IF;
    INSERT INTO retention_log (partition_month, step, result, row_count)
    VALUES (
        date_trunc('month', cutoff AT TIME ZONE 'UTC')::date,
        step,
        'completed',
        deleted
    );
    RETURN deleted;
END;
$$;

CREATE PROCEDURE sjv_retain_aged_keys(batch_size integer DEFAULT 10000)
LANGUAGE plpgsql
AS $$
DECLARE
    step text;
    deleted bigint;
BEGIN
    COMMIT;
    FOREACH step IN ARRAY ARRAY[
        'message_keys_age',
        'telegram_dedup_keys_age',
        'device_boots_age'
    ]::text[] LOOP
        LOOP
            deleted := public.sjv_retention_delete_aged(step, batch_size);
            COMMIT;
            EXIT WHEN deleted < batch_size;
        END LOOP;
    END LOOP;
END;
$$;

-- R39: keepers live 36 months from their Prague day.
CREATE FUNCTION sjv_retain_raw_telegram_daily(p_cutoff date)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    newest_allowed date;
    deleted bigint;
BEGIN
    IF p_cutoff IS NULL THEN
        RAISE EXCEPTION 'raw_telegram_daily cutoff is required';
    END IF;
    newest_allowed := ((now() AT TIME ZONE 'Europe/Prague')::date - interval '36 months')::date;
    IF p_cutoff > newest_allowed THEN
        RAISE EXCEPTION 'raw_telegram_daily cutoff % is not older than 36 months (newest allowed %)',
            p_cutoff, newest_allowed;
    END IF;
    DELETE FROM raw_telegram_daily WHERE day < p_cutoff;
    GET DIAGNOSTICS deleted = ROW_COUNT;
    INSERT INTO retention_log (partition_month, step, result, row_count)
    VALUES (
        date_trunc('month', p_cutoff::timestamp)::date,
        'raw_telegram_daily',
        'completed',
        deleted
    );
    RETURN deleted;
END;
$$;

CREATE FUNCTION sjv_retain_device_events_month(p_month_start date)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    month date;
    deleted bigint;
BEGIN
    month := sjv_retention_month_older(p_month_start, 12);
    deleted := sjv_retention_detach('public.device_events'::regclass, month);
    IF deleted < 0 THEN
        INSERT INTO retention_log (partition_month, step, result, reason, row_count)
        VALUES (month, 'device_events', 'completed', 'absent', 0);
        RETURN 0;
    END IF;
    INSERT INTO retention_log (partition_month, step, result, row_count)
    VALUES (month, 'device_events', 'completed', deleted);
    RETURN deleted;
END;
$$;

REVOKE ALL ON FUNCTION sjv_retention_month_older(date, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retention_month_ok(date) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retention_defer_reason(date) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retention_detach(regclass, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retention_apply_step(date, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retention_log_failed(date, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retention_delete_aged(text, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retain_raw_telegram_daily(date) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retain_device_events_month(date) FROM PUBLIC;
REVOKE ALL ON PROCEDURE sjv_retain_ingest_month(date) FROM PUBLIC;
REVOKE ALL ON PROCEDURE sjv_retain_aged_keys(integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION sjv_retention_log_failed(date, text, text) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE sjv_retention_apply_one(date, text) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE sjv_retention_capture_gate(date, date, text) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE sjv_retain_ingest_month(date) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE sjv_retention_record_failure(date, text, text) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE sjv_retention_release_lock() TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION sjv_retention_delete_aged(text, integer) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE sjv_retain_aged_keys(integer) TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION sjv_retain_raw_telegram_daily(date) TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION sjv_retain_device_events_month(date) TO sjv_maintenance;

RESET ROLE;
