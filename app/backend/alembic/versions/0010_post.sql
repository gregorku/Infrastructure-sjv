-- R39 M2: privileges for raw_telegram_daily.
-- Table DDL comes from SQLAlchemy metadata via SchemaGenerator.

ALTER TABLE public.raw_telegram_daily OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.raw_telegram_daily FROM PUBLIC;

GRANT SELECT ON TABLE public.raw_telegram_daily TO sjv_readonly;
GRANT SELECT ON TABLE public.raw_telegram_daily TO sjv_api;

RESET ROLE;
