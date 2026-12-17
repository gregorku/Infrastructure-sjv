-- 0027 (D3, R41/N1): coverage expectations keep their history through
-- valid_from / valid_to; sjv_api has no DELETE. The worker reads them for
-- coverage alerts.

ALTER TABLE public.meter_coverage_expectations OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_coverage_expectations FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_coverage_expectations TO sjv_readonly, sjv_worker;
GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_coverage_expectations TO sjv_api;

RESET ROLE;
