-- 0041: administrative display name and order of a meter installation.
-- location remains the physical place. Existing historical and open rows
-- keep NULL display values. Names are not derived from serial numbers and
-- unknown names are not invented. sjv_api table grants stay unchanged.

DO $$
DECLARE
    installation_count bigint;
    open_count bigint;
    closed_count bigint;
BEGIN
    IF to_regclass('public.meter_installations') IS NULL THEN
        RAISE EXCEPTION '0041 preflight: meter_installations is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'meter_installations'
           AND column_name IN ('display_name', 'display_order')
    ) THEN
        RAISE EXCEPTION
            '0041 preflight: display_name or display_order already exists'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*) INTO installation_count FROM public.meter_installations;
    SELECT count(*) INTO open_count
      FROM public.meter_installations
     WHERE removed_at IS NULL;
    SELECT count(*) INTO closed_count
      FROM public.meter_installations
     WHERE removed_at IS NOT NULL;
    IF installation_count <> open_count + closed_count THEN
        RAISE EXCEPTION
            '0041 preflight: meter_installations row counts are inconsistent'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;

ALTER TABLE public.meter_installations
    ADD COLUMN display_name text,
    ADD COLUMN display_order smallint;

ALTER TABLE public.meter_installations
    ADD CONSTRAINT ck_meter_installations_display_name
        CHECK (
            display_name IS NULL
            OR display_name ~ '[^[:space:]]'
        ),
    ADD CONSTRAINT ck_meter_installations_display_order
        CHECK (
            display_order IS NULL
            OR display_order > 0
        );

CREATE UNIQUE INDEX uq_meter_installations_open_apartment_display_order
    ON public.meter_installations (apartment_id, display_order)
    WHERE removed_at IS NULL
      AND display_order IS NOT NULL;

RESET ROLE;
