-- 0029 (R39 M3): the daily close fills every Prague day from p_from_day to
-- the last day that has a daily value or an eligible reading. Before this,
-- only days with an existing row or a reading were visited, so a gap between
-- them had no carried_forward row. The range does not extend to today: the
-- daily close procedure creates each new day as it closes.

CREATE OR REPLACE FUNCTION public.sjv_meter_daily_close_meter(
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
    last_day date;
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

    SELECT max(bounds.day)
      INTO last_day
      FROM (
            SELECT max(mdv.day) AS day
              FROM public.meter_daily_values AS mdv
             WHERE mdv.meter_id = p_meter_id
            UNION ALL
            SELECT max((r.measured_at AT TIME ZONE 'Europe/Prague')::date)
              FROM public.meter_readings AS r
             WHERE r.meter_id = p_meter_id
               AND r.quality = 'valid'
               AND r.reading_kind = 'cumulative'
               AND r.superseded_at IS NULL
               AND r.primary_value IS NOT NULL
               AND r.measured_at IS NOT NULL
               AND r.time_basis IN ('meter_clock', 'capture_estimate', 'manual')
      ) AS bounds;
    last_day := GREATEST(p_from_day, last_day);

    -- Every calendar day in the range, so a day without a reading between two
    -- closed days gets its carried_forward row (or loses a stale one).
    FOR d IN
        SELECT days.day::date
          FROM generate_series(
                   p_from_day::timestamp,
                   last_day::timestamp,
                   interval '1 day'
               ) AS days(day)
         ORDER BY days.day ASC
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

ALTER FUNCTION public.sjv_meter_daily_close_meter(bigint, date, text) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION public.sjv_meter_daily_close_meter(bigint, date, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_close_meter(bigint, date, text) TO sjv_maintenance;

-- Reading writers per the role table: the worker decodes radio telegrams and
-- the API stores manual readings and corrections. No UPDATE or DELETE.
-- SELECT (id) only: INSERT ... RETURNING id (to attach reading_provenance).
-- No table-level SELECT on meter_readings for these roles.
GRANT INSERT ON TABLE public.meter_readings TO sjv_worker, sjv_api;
GRANT SELECT (id) ON TABLE public.meter_readings TO sjv_worker, sjv_api;
GRANT INSERT ON TABLE public.reading_provenance TO sjv_worker, sjv_api;

RESET ROLE;
