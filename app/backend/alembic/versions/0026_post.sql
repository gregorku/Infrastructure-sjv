-- 0026 (R41/M17, M18, N3): meter diagnostics. The worker maintains the current
-- state row and appends history. History is kept 36 months by recorded_at;
-- the state row is never removed by retention.

ALTER TABLE public.meter_diagnostic_state OWNER TO sjv_owner;
ALTER TABLE public.meter_diagnostic_history OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_diagnostic_state FROM PUBLIC;
REVOKE ALL ON TABLE public.meter_diagnostic_history FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_diagnostic_state TO sjv_readonly, sjv_api;
GRANT SELECT ON TABLE public.meter_diagnostic_history TO sjv_readonly, sjv_api;

GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_diagnostic_state TO sjv_worker;
GRANT SELECT, INSERT ON TABLE public.meter_diagnostic_history TO sjv_worker;

CREATE FUNCTION sjv_retain_meter_diagnostic_history()
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    cutoff timestamptz;
    deleted bigint;
BEGIN
    cutoff := now() - interval '36 months';
    DELETE FROM meter_diagnostic_history WHERE recorded_at < cutoff;
    GET DIAGNOSTICS deleted = ROW_COUNT;
    INSERT INTO retention_log (partition_month, step, result, row_count)
    VALUES (
        date_trunc('month', cutoff AT TIME ZONE 'UTC')::date,
        'meter_diagnostic_history',
        'completed',
        deleted
    );
    RETURN deleted;
END;
$$;

ALTER FUNCTION sjv_retain_meter_diagnostic_history() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_retain_meter_diagnostic_history() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_retain_meter_diagnostic_history() TO sjv_maintenance;

RESET ROLE;
