-- R31 B2: privileges for meter_installations. No DELETE for sjv_api.

ALTER TABLE public.meter_installations OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_installations FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_installations TO sjv_readonly;
GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_installations TO sjv_api;

RESET ROLE;
