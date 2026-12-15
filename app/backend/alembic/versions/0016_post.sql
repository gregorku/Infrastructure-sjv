-- R31: privileges for meter_verifications. No DELETE for sjv_api.
-- meter_id is immutable after insert (trigger).

ALTER TABLE public.meter_verifications OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_verifications FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_verifications TO sjv_readonly;
GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_verifications TO sjv_api;

CREATE FUNCTION sjv_meter_verifications_meter_immutable()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NEW.meter_id IS DISTINCT FROM OLD.meter_id THEN
        RAISE EXCEPTION 'meter_verifications.meter_id is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

ALTER FUNCTION sjv_meter_verifications_meter_immutable() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_meter_verifications_meter_immutable() FROM PUBLIC;

CREATE TRIGGER trg_meter_verifications_meter_immutable
BEFORE UPDATE ON meter_verifications
FOR EACH ROW
EXECUTE FUNCTION sjv_meter_verifications_meter_immutable();

RESET ROLE;
