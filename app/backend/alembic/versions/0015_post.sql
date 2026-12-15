-- R31 B3: privileges and deferred integrity trigger for replacements.

ALTER TABLE public.meter_replacement_events OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.meter_replacement_events FROM PUBLIC;

GRANT SELECT ON TABLE public.meter_replacement_events TO sjv_readonly;
GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_replacement_events TO sjv_api;

CREATE FUNCTION sjv_meter_replacement_integrity()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    old_inst meter_installations%ROWTYPE;
    new_inst meter_installations%ROWTYPE;
    ev meter_replacement_events%ROWTYPE;
BEGIN
    IF TG_TABLE_NAME = 'meter_replacement_events' THEN
        ev := NEW;
    ELSIF TG_TABLE_NAME = 'meter_installations' THEN
        SELECT *
          INTO ev
          FROM meter_replacement_events
         WHERE old_installation_id = NEW.id
            OR new_installation_id = NEW.id
         LIMIT 1;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
    ELSE
        RAISE EXCEPTION 'sjv_meter_replacement_integrity: unexpected table %', TG_TABLE_NAME;
    END IF;

    SELECT * INTO old_inst FROM meter_installations WHERE id = ev.old_installation_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'meter_replacement_events old_installation_id does not exist'
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT * INTO new_inst FROM meter_installations WHERE id = ev.new_installation_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'meter_replacement_events new_installation_id does not exist'
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF old_inst.id = new_inst.id THEN
        RAISE EXCEPTION 'replacement installations must be distinct'
            USING ERRCODE = 'check_violation';
    END IF;
    IF old_inst.apartment_id IS DISTINCT FROM new_inst.apartment_id THEN
        RAISE EXCEPTION 'replacement installations must share apartment_id'
            USING ERRCODE = 'check_violation';
    END IF;
    IF old_inst.meter_id = new_inst.meter_id THEN
        RAISE EXCEPTION 'replacement installations must use different meter_id'
            USING ERRCODE = 'check_violation';
    END IF;
    IF old_inst.removed_at IS DISTINCT FROM ev.performed_at THEN
        RAISE EXCEPTION 'old installation removed_at must equal performed_at'
            USING ERRCODE = 'check_violation';
    END IF;
    IF new_inst.installed_at IS DISTINCT FROM ev.performed_at THEN
        RAISE EXCEPTION 'new installation installed_at must equal performed_at'
            USING ERRCODE = 'check_violation';
    END IF;
    IF old_inst.removed_at IS NULL OR old_inst.removed_at <= old_inst.installed_at THEN
        RAISE EXCEPTION 'old installation removed_at must be after installed_at'
            USING ERRCODE = 'check_violation';
    END IF;
    IF old_inst.final_value IS NULL THEN
        RAISE EXCEPTION 'old installation final_value must not be NULL'
            USING ERRCODE = 'check_violation';
    END IF;
    IF new_inst.initial_value IS NULL THEN
        RAISE EXCEPTION 'new installation initial_value must not be NULL'
            USING ERRCODE = 'check_violation';
    END IF;
    IF new_inst.reason IS DISTINCT FROM ev.reason THEN
        RAISE EXCEPTION 'new installation reason must equal replacement reason'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NULL;
END;
$$;

ALTER FUNCTION sjv_meter_replacement_integrity() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_meter_replacement_integrity() FROM PUBLIC;

CREATE CONSTRAINT TRIGGER trg_meter_replacement_events_integrity
AFTER INSERT OR UPDATE ON meter_replacement_events
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION sjv_meter_replacement_integrity();

CREATE CONSTRAINT TRIGGER trg_meter_installations_replacement_integrity
AFTER UPDATE ON meter_installations
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION sjv_meter_replacement_integrity();

RESET ROLE;
