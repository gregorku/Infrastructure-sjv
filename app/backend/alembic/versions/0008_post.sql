-- R39 M1: integrity trigger and privileges for meter_daily_values.
-- Table DDL comes from SQLAlchemy metadata via SchemaGenerator.

CREATE FUNCTION sjv_meter_daily_values_reading_ok()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM meter_readings AS r
         WHERE r.id = NEW.source_reading_id
           AND r.meter_id = NEW.meter_id
           AND r.quality = 'valid'
           AND r.reading_kind = 'cumulative'
           AND r.superseded_at IS NULL
    ) THEN
        RAISE EXCEPTION
            'meter_daily_values.source_reading_id must reference an eligible '
            'valid cumulative reading for the same meter_id'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_meter_daily_values_reading_ok
BEFORE INSERT OR UPDATE ON meter_daily_values
FOR EACH ROW
EXECUTE FUNCTION sjv_meter_daily_values_reading_ok();

ALTER TABLE meter_daily_values OWNER TO sjv_owner;
ALTER FUNCTION sjv_meter_daily_values_reading_ok() OWNER TO sjv_owner;

REVOKE ALL ON TABLE meter_daily_values FROM PUBLIC;
GRANT SELECT ON TABLE meter_daily_values TO sjv_readonly;
GRANT SELECT ON TABLE meter_daily_values TO sjv_api;

RESET ROLE;
