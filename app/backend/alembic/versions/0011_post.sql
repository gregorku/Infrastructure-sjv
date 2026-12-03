-- R39 M3: daily close + recompute queue consumer (Q11 A = COMMIT per meter).
-- No DML grants on meter_daily_values / queue beyond existing SELECT + enqueue.

CREATE FUNCTION public.sjv_meter_daily_mdv_lock(p_meter_id bigint)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
BEGIN
    IF p_meter_id IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_mdv_lock: meter_id is required'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        ('x' || substr(md5('sjv_mdv_meter:' || p_meter_id::text), 1, 16))::bit(64)::bigint
    );
END;
$fn$;

CREATE FUNCTION public.sjv_meter_daily_close_meter(
    p_meter_id bigint,
    p_from_day date,
    p_reason text DEFAULT 'daily_close'
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    cleaned_reason text;
    d date;
    obs_id bigint;
    obs_value numeric(18, 6);
    obs_measured timestamptz;
    obs_unit text;
    obs_quantity text;
    prior_day date;
    prior_value numeric(18, 6);
    prior_reading_id bigint;
    prior_measured timestamptz;
    prior_unit text;
    prior_quantity text;
    root_id bigint;
    root_value numeric(18, 6);
    root_day date;
    root_measured timestamptz;
    root_unit text;
    root_quantity text;
    new_origin text;
    new_value numeric(18, 6);
    new_reading_id bigint;
    new_carried date;
    new_measured timestamptz;
    new_unit text;
    new_quantity text;
    cur_value numeric(18, 6);
    cur_origin text;
    cur_reading_id bigint;
    cur_carried date;
    cur_measured timestamptz;
    cur_unit text;
    cur_quantity text;
    cur_reason text;
    cur_version integer;
    changed boolean;
BEGIN
    IF p_meter_id IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_close_meter: meter_id is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_from_day IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_close_meter: from_day is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.meters WHERE id = p_meter_id) THEN
        RAISE EXCEPTION 'sjv_meter_daily_close_meter: meter_id % not found', p_meter_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    cleaned_reason := nullif(btrim(p_reason), '');
    IF cleaned_reason IS NULL THEN
        cleaned_reason := 'daily_close';
    END IF;

    PERFORM public.sjv_meter_daily_mdv_lock(p_meter_id);

    PERFORM 1
    FROM public.meter_daily_values AS mdv
    WHERE mdv.meter_id = p_meter_id
      AND mdv.day >= p_from_day
    ORDER BY mdv.day ASC
    FOR UPDATE;

    FOR d IN
        SELECT day
        FROM (
            SELECT p_from_day AS day
            UNION
            SELECT mdv.day
            FROM public.meter_daily_values AS mdv
            WHERE mdv.meter_id = p_meter_id
              AND mdv.day > p_from_day
            UNION
            SELECT (r.measured_at AT TIME ZONE 'Europe/Prague')::date
            FROM public.meter_readings AS r
            WHERE r.meter_id = p_meter_id
              AND r.quality = 'valid'
              AND r.reading_kind = 'cumulative'
              AND r.superseded_at IS NULL
              AND r.primary_value IS NOT NULL
              AND r.measured_at IS NOT NULL
              AND r.time_basis IN ('meter_clock', 'capture_estimate', 'manual')
              AND (r.measured_at AT TIME ZONE 'Europe/Prague')::date >= p_from_day
        ) AS days
        ORDER BY day ASC
    LOOP
        SELECT r.id, r.primary_value, r.measured_at, r.unit, r.quantity
          INTO obs_id, obs_value, obs_measured, obs_unit, obs_quantity
          FROM public.meter_readings AS r
         WHERE r.meter_id = p_meter_id
           AND r.quality = 'valid'
           AND r.reading_kind = 'cumulative'
           AND r.superseded_at IS NULL
           AND r.primary_value IS NOT NULL
           AND r.measured_at IS NOT NULL
           AND r.time_basis IN ('meter_clock', 'capture_estimate', 'manual')
           AND (r.measured_at AT TIME ZONE 'Europe/Prague')::date = d
         ORDER BY r.measured_at DESC, r.id DESC
         LIMIT 1;

        IF FOUND THEN
            new_origin := 'observed';
            new_value := obs_value;
            new_reading_id := obs_id;
            new_carried := NULL;
            new_measured := obs_measured;
            new_unit := obs_unit;
            new_quantity := obs_quantity;
        ELSE
            new_origin := NULL;
            SELECT mdv.day, mdv.value, mdv.source_reading_id, mdv.measured_at, mdv.unit, mdv.quantity
              INTO prior_day, prior_value, prior_reading_id, prior_measured, prior_unit, prior_quantity
              FROM public.meter_daily_values AS mdv
             WHERE mdv.meter_id = p_meter_id
               AND mdv.day < d
             ORDER BY mdv.day DESC
             LIMIT 1;

            IF FOUND AND EXISTS (
                SELECT 1
                  FROM public.meter_readings AS r
                 WHERE r.id = prior_reading_id
                   AND r.meter_id = p_meter_id
                   AND r.quality = 'valid'
                   AND r.reading_kind = 'cumulative'
                   AND r.superseded_at IS NULL
                   AND r.primary_value IS NOT NULL
                   AND r.measured_at IS NOT NULL
                   AND r.time_basis IN ('meter_clock', 'capture_estimate', 'manual')
            ) THEN
                new_origin := 'carried_forward';
                new_value := prior_value;
                new_reading_id := prior_reading_id;
                new_carried := prior_day;
                new_measured := prior_measured;
                new_unit := prior_unit;
                new_quantity := prior_quantity;
            ELSE
                SELECT r.id,
                       r.primary_value,
                       (r.measured_at AT TIME ZONE 'Europe/Prague')::date,
                       r.measured_at,
                       r.unit,
                       r.quantity
                  INTO root_id, root_value, root_day, root_measured, root_unit, root_quantity
                  FROM public.meter_readings AS r
                 WHERE r.meter_id = p_meter_id
                   AND r.quality = 'valid'
                   AND r.reading_kind = 'cumulative'
                   AND r.superseded_at IS NULL
                   AND r.primary_value IS NOT NULL
                   AND r.measured_at IS NOT NULL
                   AND r.time_basis IN ('meter_clock', 'capture_estimate', 'manual')
                   AND (r.measured_at AT TIME ZONE 'Europe/Prague')::date < d
                 ORDER BY r.measured_at DESC, r.id DESC
                 LIMIT 1;

                IF FOUND THEN
                    new_origin := 'carried_forward';
                    new_value := root_value;
                    new_reading_id := root_id;
                    new_carried := root_day;
                    new_measured := root_measured;
                    new_unit := root_unit;
                    new_quantity := root_quantity;
                END IF;
            END IF;

            IF new_origin IS NULL THEN
                DELETE FROM public.meter_daily_values
                 WHERE meter_id = p_meter_id
                   AND day = d;
                CONTINUE;
            END IF;
        END IF;

        SELECT mdv.value,
               mdv.value_origin,
               mdv.source_reading_id,
               mdv.carried_from_day,
               mdv.measured_at,
               mdv.unit,
               mdv.quantity,
               mdv.computation_reason,
               mdv.row_version
          INTO cur_value,
               cur_origin,
               cur_reading_id,
               cur_carried,
               cur_measured,
               cur_unit,
               cur_quantity,
               cur_reason,
               cur_version
          FROM public.meter_daily_values AS mdv
         WHERE mdv.meter_id = p_meter_id
           AND mdv.day = d;

        IF FOUND THEN
            changed :=
                cur_value IS DISTINCT FROM new_value
                OR cur_origin IS DISTINCT FROM new_origin
                OR cur_reading_id IS DISTINCT FROM new_reading_id
                OR cur_carried IS DISTINCT FROM new_carried
                OR cur_measured IS DISTINCT FROM new_measured
                OR cur_unit IS DISTINCT FROM new_unit
                OR cur_quantity IS DISTINCT FROM new_quantity
                OR cur_reason IS DISTINCT FROM cleaned_reason;
            IF changed THEN
                UPDATE public.meter_daily_values
                   SET value = new_value,
                       value_origin = new_origin,
                       quality = 'valid',
                       source_reading_id = new_reading_id,
                       carried_from_day = new_carried,
                       measured_at = new_measured,
                       unit = new_unit,
                       quantity = new_quantity,
                       computed_at = now(),
                       computation_reason = cleaned_reason,
                       row_version = cur_version + 1
                 WHERE meter_id = p_meter_id
                   AND day = d;
            END IF;
        ELSE
            INSERT INTO public.meter_daily_values (
                meter_id,
                day,
                value,
                value_origin,
                quality,
                source_reading_id,
                carried_from_day,
                measured_at,
                unit,
                quantity,
                computed_at,
                computation_reason,
                row_version
            ) VALUES (
                p_meter_id,
                d,
                new_value,
                new_origin,
                'valid',
                new_reading_id,
                new_carried,
                new_measured,
                new_unit,
                new_quantity,
                now(),
                cleaned_reason,
                1
            );
        END IF;
    END LOOP;
END;
$fn$;

CREATE FUNCTION public.sjv_meter_daily_recompute_claim(
    p_locked_by text,
    p_request_id bigint DEFAULT NULL
)
RETURNS TABLE (
    id bigint,
    meter_id bigint,
    from_day date,
    reason text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    cleaned_by text;
BEGIN
    cleaned_by := nullif(btrim(p_locked_by), '');
    IF cleaned_by IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_recompute_claim: locked_by is required'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN QUERY
    WITH picked AS (
        SELECT req.id
          FROM public.meter_daily_recompute_requests AS req
         WHERE req.status IN ('pending', 'failed')
           AND (p_request_id IS NULL OR req.id = p_request_id)
         ORDER BY req.requested_at ASC, req.id ASC
         FOR UPDATE SKIP LOCKED
         LIMIT 1
    )
    UPDATE public.meter_daily_recompute_requests AS r
       SET status = 'in_progress',
           locked_by = cleaned_by,
           locked_at = now(),
           attempts = r.attempts + 1,
           last_error = NULL,
           completed_at = NULL
      FROM picked
     WHERE r.id = picked.id
    RETURNING r.id, r.meter_id, r.from_day, r.reason;
END;
$fn$;

CREATE FUNCTION public.sjv_meter_daily_recompute_complete(p_request_id bigint)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    updated integer;
BEGIN
    IF p_request_id IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_recompute_complete: request_id is required'
            USING ERRCODE = 'check_violation';
    END IF;

    UPDATE public.meter_daily_recompute_requests
       SET status = 'completed',
           completed_at = now(),
           locked_by = NULL,
           locked_at = NULL,
           last_error = NULL
     WHERE id = p_request_id
       AND status = 'in_progress';

    GET DIAGNOSTICS updated = ROW_COUNT;
    IF updated <> 1 THEN
        RAISE EXCEPTION
            'sjv_meter_daily_recompute_complete: request % is not in_progress',
            p_request_id
            USING ERRCODE = 'check_violation';
    END IF;
END;
$fn$;

CREATE FUNCTION public.sjv_meter_daily_recompute_fail(
    p_request_id bigint,
    p_error text
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    cleaned_error text;
    updated integer;
BEGIN
    IF p_request_id IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_recompute_fail: request_id is required'
            USING ERRCODE = 'check_violation';
    END IF;
    cleaned_error := nullif(btrim(p_error), '');
    IF cleaned_error IS NULL THEN
        cleaned_error := 'failed';
    END IF;

    UPDATE public.meter_daily_recompute_requests
       SET status = 'failed',
           last_error = cleaned_error,
           locked_by = NULL,
           locked_at = NULL,
           completed_at = NULL
     WHERE id = p_request_id
       AND status IN ('in_progress', 'pending', 'failed');

    GET DIAGNOSTICS updated = ROW_COUNT;
    IF updated <> 1 THEN
        RAISE EXCEPTION
            'sjv_meter_daily_recompute_fail: request % cannot be failed',
            p_request_id
            USING ERRCODE = 'check_violation';
    END IF;
END;
$fn$;

CREATE PROCEDURE public.sjv_process_meter_daily_recompute(
    p_locked_by text,
    p_max_meters integer DEFAULT NULL
)
LANGUAGE plpgsql
AS $proc$
DECLARE
    cleaned_by text;
    rec record;
    processed integer := 0;
BEGIN
    cleaned_by := nullif(btrim(p_locked_by), '');
    IF cleaned_by IS NULL THEN
        RAISE EXCEPTION 'sjv_process_meter_daily_recompute: locked_by is required'
            USING ERRCODE = 'check_violation';
    END IF;

    -- End any enclosing transaction (Q11 A / retention pattern). An EXCEPTION
    -- handler around COMMIT is forbidden in PostgreSQL.
    COMMIT;

    LOOP
        IF p_max_meters IS NOT NULL AND processed >= p_max_meters THEN
            EXIT;
        END IF;

        SELECT c.id, c.meter_id, c.from_day, c.reason
          INTO rec
          FROM public.sjv_meter_daily_recompute_claim(cleaned_by) AS c;

        IF rec.id IS NULL THEN
            EXIT;
        END IF;

        PERFORM public.sjv_meter_daily_close_meter(rec.meter_id, rec.from_day, rec.reason);
        PERFORM public.sjv_meter_daily_recompute_complete(rec.id);
        COMMIT;
        processed := processed + 1;
    END LOOP;
END;
$proc$;

CREATE PROCEDURE public.sjv_close_meter_day(p_target_day date)
LANGUAGE plpgsql
AS $proc$
DECLARE
    mid bigint;
BEGIN
    IF p_target_day IS NULL THEN
        RAISE EXCEPTION 'sjv_close_meter_day: target_day is required'
            USING ERRCODE = 'check_violation';
    END IF;

    COMMIT;

    FOR mid IN
        SELECT DISTINCT meter_id
        FROM (
            SELECT r.meter_id
              FROM public.meter_readings AS r
             WHERE r.quality = 'valid'
               AND r.reading_kind = 'cumulative'
               AND r.superseded_at IS NULL
               AND r.primary_value IS NOT NULL
               AND r.measured_at IS NOT NULL
               AND r.time_basis IN ('meter_clock', 'capture_estimate', 'manual')
               AND (r.measured_at AT TIME ZONE 'Europe/Prague')::date <= p_target_day
            UNION
            SELECT mdv.meter_id
              FROM public.meter_daily_values AS mdv
             WHERE mdv.day <= p_target_day
        ) AS meters
        ORDER BY meter_id
    LOOP
        PERFORM public.sjv_meter_daily_close_meter(mid, p_target_day, 'daily_close');
        COMMIT;
    END LOOP;
END;
$proc$;

ALTER FUNCTION public.sjv_meter_daily_mdv_lock(bigint) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_meter_daily_close_meter(bigint, date, text) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_meter_daily_recompute_claim(text, bigint) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_meter_daily_recompute_complete(bigint) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_meter_daily_recompute_fail(bigint, text) OWNER TO sjv_owner;
ALTER PROCEDURE public.sjv_process_meter_daily_recompute(text, integer) OWNER TO sjv_owner;
ALTER PROCEDURE public.sjv_close_meter_day(date) OWNER TO sjv_owner;

REVOKE ALL ON FUNCTION public.sjv_meter_daily_mdv_lock(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_meter_daily_close_meter(bigint, date, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_meter_daily_recompute_claim(text, bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_meter_daily_recompute_complete(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_meter_daily_recompute_fail(bigint, text) FROM PUBLIC;
REVOKE ALL ON PROCEDURE public.sjv_process_meter_daily_recompute(text, integer) FROM PUBLIC;
REVOKE ALL ON PROCEDURE public.sjv_close_meter_day(date) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_mdv_lock(bigint) TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_close_meter(bigint, date, text) TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_recompute_claim(text, bigint) TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_recompute_complete(bigint) TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_recompute_fail(bigint, text) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE public.sjv_process_meter_daily_recompute(text, integer) TO sjv_maintenance;
GRANT EXECUTE ON PROCEDURE public.sjv_close_meter_day(date) TO sjv_maintenance;

RESET ROLE;
