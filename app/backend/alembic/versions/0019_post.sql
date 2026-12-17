-- 0019: collector, worker and readonly grants (R7/M5, security.md).
-- Column-level grants below list columns explicitly. A later column on these
-- tables is not visible to the role until a migration adds it here.

-- ---------------------------------------------------------------------------
-- sjv_collector
-- ---------------------------------------------------------------------------
-- R7/M5: radio ingress does not record unknown meters.
REVOKE INSERT, UPDATE ON TABLE public.unknown_meter_sightings FROM sjv_collector;

-- Ingress allowlist re-check reads the open installation.
GRANT SELECT ON TABLE public.meter_installations TO sjv_collector;

-- SELECT ... FOR SHARE needs UPDATE on a column of the locked table. The
-- collector gets no UPDATE on meters or meter_installations; the locks are
-- taken here and held until the caller's transaction ends.
CREATE FUNCTION sjv_meter_ingress_lock(p_manufacturer_code text, p_wmbus_id text)
RETURNS TABLE (meter_id bigint, status text, has_open_installation boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    found_id bigint;
    found_status text;
BEGIN
    IF p_manufacturer_code IS NULL OR p_wmbus_id IS NULL THEN
        RETURN;
    END IF;
    SELECT m.id, m.status
    INTO found_id, found_status
    FROM meters AS m
    WHERE m.manufacturer_code = p_manufacturer_code::bpchar
      AND m.wmbus_id = p_wmbus_id::bpchar
    FOR SHARE OF m;
    IF found_id IS NULL THEN
        RETURN;
    END IF;
    PERFORM 1
    FROM meter_installations AS i
    WHERE i.meter_id = found_id
      AND i.removed_at IS NULL
    FOR SHARE OF i;
    meter_id := found_id;
    status := found_status;
    has_open_installation := FOUND;
    RETURN NEXT;
END;
$$;

ALTER FUNCTION sjv_meter_ingress_lock(text, text) OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_meter_ingress_lock(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_meter_ingress_lock(text, text) TO sjv_collector;

-- ---------------------------------------------------------------------------
-- sjv_worker: decoder reads the encrypted AES key and decrypts in memory only.
-- ---------------------------------------------------------------------------
GRANT SELECT ON TABLE public.meters TO sjv_worker;

-- ---------------------------------------------------------------------------
-- sjv_readonly: default privileges grant table SELECT; remove secret columns
-- the same way as endpoint_credentials in 0001.
-- ---------------------------------------------------------------------------
REVOKE SELECT ON TABLE public.meters FROM sjv_readonly;
GRANT SELECT (
    id, manufacturer_code, wmbus_id, wmbus_version, wmbus_type, meter_key,
    driver, model, medium, primary_register, unit, dedup_window,
    max_flow_per_hour, status, note
) ON TABLE public.meters TO sjv_readonly;

REVOKE SELECT ON TABLE public.users FROM sjv_readonly;
GRANT SELECT (
    id, email, display_name, status, mfa_enabled, failed_login_count,
    locked_until, last_login_at, created_at
) ON TABLE public.users TO sjv_readonly;

REVOKE SELECT ON TABLE public.device_credentials FROM sjv_readonly;
GRANT SELECT (
    id, device_id, kind, created_at, revoked_at
) ON TABLE public.device_credentials TO sjv_readonly;

RESET ROLE;
