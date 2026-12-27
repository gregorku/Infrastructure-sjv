-- 0034: grants for manual receiver registration.
-- sjv_provision may insert and read devices and ingest_sources, and may read
-- ingest_endpoints so the shared esp-mqtt row can be checked. It does not
-- create ingest_endpoints, device_credentials, or meter registry rows.
-- Other roles are not granted or revoked here.

DO $$
BEGIN
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO sjv_provision',
        current_database()
    );
END
$$;
GRANT USAGE ON SCHEMA public TO sjv_provision;

GRANT SELECT, INSERT ON TABLE public.devices TO sjv_provision;
GRANT SELECT, INSERT ON TABLE public.ingest_sources TO sjv_provision;
GRANT SELECT ON TABLE public.ingest_endpoints TO sjv_provision;

RESET ROLE;
