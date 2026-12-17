-- 0025 (R3): privileges for meter_source_assignments. Assignment history is
-- closed with valid_to, never deleted, so sjv_api has no DELETE.

ALTER TABLE public.meter_source_assignments OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_source_assignments FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_source_assignments TO sjv_readonly;
GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_source_assignments TO sjv_api;

RESET ROLE;
