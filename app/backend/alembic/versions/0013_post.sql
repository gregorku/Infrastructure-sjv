-- R31: privileges for minimal users (created_by FKs).

ALTER TABLE public.users OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.users FROM PUBLIC;

GRANT SELECT ON TABLE public.users TO sjv_readonly;
GRANT SELECT, INSERT, UPDATE ON TABLE public.users TO sjv_api;

RESET ROLE;
