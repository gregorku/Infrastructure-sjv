-- 0038: NULL initial_value is allowed only on the first historical
-- installation of a meter. Any later installation must store a numeric
-- initial_value. Zero remains a valid documented counter state.
-- The check locks the meters row FOR UPDATE, the same meter lock used by
-- sjv_registry_lock_meters, so concurrent first installations cannot both
-- observe an empty history. Replacement integrity still rejects NULL
-- final_value and NULL initial_value.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'meter_installations'
           AND column_name = 'initial_value'
           AND is_nullable = 'YES'
    ) THEN
        RAISE EXCEPTION
            '0038 preflight: meter_installations.initial_value is not nullable'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

CREATE FUNCTION public.sjv_meter_installation_initial_value_guard()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    locked_id bigint;
BEGIN
    IF NEW.initial_value IS NOT NULL THEN
        RETURN NEW;
    END IF;

    SELECT m.id
      INTO locked_id
      FROM public.meters AS m
     WHERE m.id = NEW.meter_id
     FOR UPDATE OF m;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'meter_installations.meter_id does not exist'
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF EXISTS (
            SELECT 1
              FROM public.meter_installations
             WHERE meter_id = NEW.meter_id
        ) THEN
            RAISE EXCEPTION
                'NULL initial_value is allowed only on the first installation of a meter'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF TG_OP = 'UPDATE' THEN
        IF EXISTS (
            SELECT 1
              FROM public.meter_installations
             WHERE meter_id = NEW.meter_id
               AND id IS DISTINCT FROM NEW.id
        ) THEN
            RAISE EXCEPTION
                'NULL initial_value is allowed only on the first installation of a meter'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        RAISE EXCEPTION
            'sjv_meter_installation_initial_value_guard: unexpected operation %',
            TG_OP;
    END IF;

    RETURN NEW;
END;
$$;

ALTER FUNCTION public.sjv_meter_installation_initial_value_guard() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION public.sjv_meter_installation_initial_value_guard() FROM PUBLIC;

CREATE TRIGGER trg_meter_installations_initial_value_guard
BEFORE INSERT OR UPDATE OF initial_value, meter_id
ON public.meter_installations
FOR EACH ROW
EXECUTE FUNCTION public.sjv_meter_installation_initial_value_guard();

RESET ROLE;
