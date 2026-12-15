-- R31 B1: privileges for buildings and apartments.

ALTER TABLE public.buildings OWNER TO sjv_owner;
ALTER TABLE public.apartments OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.buildings FROM PUBLIC;
REVOKE ALL ON TABLE public.apartments FROM PUBLIC;

GRANT SELECT ON TABLE public.buildings TO sjv_readonly;
GRANT SELECT ON TABLE public.apartments TO sjv_readonly;

GRANT SELECT, INSERT, UPDATE ON TABLE public.buildings TO sjv_api;
GRANT SELECT, INSERT, UPDATE ON TABLE public.apartments TO sjv_api;

RESET ROLE;
