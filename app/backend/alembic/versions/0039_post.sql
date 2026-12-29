-- 0039: every INSERT/UPDATE of meter_installations.initial_value or meter_id
-- locks the meters row FOR UPDATE before inspecting NEW.initial_value.
-- A numeric first installation therefore serializes with a concurrent NULL
-- first installation of the same meter. NULL remains allowed only on the
-- first historical installation. Zero remains a valid documented value.
-- Lock order stays apartments FOR UPDATE, then meters FOR UPDATE, matching
-- trg_meter_installations_apartment_lock, install_meter() and replace_meter().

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
            '0039 preflight: meter_installations.initial_value is not nullable'
            USING ERRCODE = 'check_violation';
    END IF;

    IF to_regprocedure('public.sjv_meter_installation_initial_value_guard()') IS NULL THEN
        RAISE EXCEPTION
            '0039 preflight: sjv_meter_installation_initial_value_guard() is missing'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_trigger
         WHERE tgname = 'trg_meter_installations_initial_value_guard'
           AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION
            '0039 preflight: trg_meter_installations_initial_value_guard is missing'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION public.sjv_meter_installation_initial_value_guard()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    locked_id bigint;
BEGIN
    SELECT m.id
      INTO locked_id
      FROM public.meters AS m
     WHERE m.id = NEW.meter_id
     FOR UPDATE OF m;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'meter_installations.meter_id does not exist'
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF NEW.initial_value IS NOT NULL THEN
        RETURN NEW;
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

RESET ROLE;
