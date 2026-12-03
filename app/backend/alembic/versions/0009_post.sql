-- R39 M1b: privileges + SECURITY DEFINER enqueue for recompute queue.
-- Table DDL comes from SQLAlchemy metadata via SchemaGenerator.

CREATE FUNCTION public.sjv_meter_daily_recompute_enqueue(
    p_meter_id bigint,
    p_from_day date,
    p_reason text
)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    request_id bigint;
    cleaned_reason text;
BEGIN
    IF p_meter_id IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_recompute_enqueue: meter_id is required'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_from_day IS NULL THEN
        RAISE EXCEPTION 'sjv_meter_daily_recompute_enqueue: from_day is required'
            USING ERRCODE = 'check_violation';
    END IF;
    cleaned_reason := btrim(p_reason);
    IF cleaned_reason IS NULL OR cleaned_reason = '' THEN
        RAISE EXCEPTION 'sjv_meter_daily_recompute_enqueue: reason is required'
            USING ERRCODE = 'check_violation';
    END IF;

    INSERT INTO public.meter_daily_recompute_requests AS req (
        meter_id,
        from_day,
        reason,
        reasons_seen,
        requested_at,
        status,
        attempts
    )
    VALUES (
        p_meter_id,
        p_from_day,
        cleaned_reason,
        ARRAY[cleaned_reason]::text[],
        now(),
        'pending',
        0
    )
    ON CONFLICT (meter_id)
    WHERE (status IN ('pending', 'in_progress', 'failed'))
    DO UPDATE SET
        from_day = LEAST(req.from_day, EXCLUDED.from_day),
        reason = EXCLUDED.reason,
        reasons_seen = (
            SELECT COALESCE(array_agg(DISTINCT item ORDER BY item), ARRAY[]::text[])
            FROM unnest(
                COALESCE(req.reasons_seen, ARRAY[]::text[]) || EXCLUDED.reasons_seen
            ) AS item
        ),
        requested_at = now(),
        status = CASE
            WHEN req.status = 'failed' THEN 'pending'
            ELSE req.status
        END
    RETURNING req.id INTO request_id;

    RETURN request_id;
END;
$fn$;

ALTER TABLE public.meter_daily_recompute_requests OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_meter_daily_recompute_enqueue(bigint, date, text)
    OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_daily_recompute_requests FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_meter_daily_recompute_enqueue(bigint, date, text)
    FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_daily_recompute_requests TO sjv_readonly;
GRANT SELECT ON TABLE public.meter_daily_recompute_requests TO sjv_api;
GRANT SELECT ON TABLE public.meter_daily_recompute_requests TO sjv_maintenance;
GRANT SELECT ON TABLE public.meter_daily_recompute_requests TO sjv_worker;

-- Intended reading writer (docs) and maintenance for manual enqueue.
-- No production writer calls this yet; M1b only prepares the DB path.
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_recompute_enqueue(bigint, date, text)
    TO sjv_worker;
GRANT EXECUTE ON FUNCTION public.sjv_meter_daily_recompute_enqueue(bigint, date, text)
    TO sjv_maintenance;

RESET ROLE;
