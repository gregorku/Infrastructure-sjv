-- 0035: apartment unit uniqueness follows the entrance once assigned.
-- Unmapped apartments stay unique per building. Soft-deleted rows keep their
-- unit_number. Text comparison stays exact: '01' and '1' remain distinct.
-- The previous building-wide unique index is dropped only after the replacement
-- index and mixed-state trigger already protect concurrent writers.

DO $$
BEGIN
    IF to_regclass('public.uq_apartments_building_unit') IS NULL THEN
        RAISE EXCEPTION
            '0035 preflight: uq_apartments_building_unit is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF to_regclass('public.uq_apartments_entrance_unit_partial') IS NULL THEN
        RAISE EXCEPTION
            '0035 preflight: uq_apartments_entrance_unit_partial is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF to_regclass('public.uq_apartments_building_unit_unmapped') IS NOT NULL THEN
        RAISE EXCEPTION
            '0035 preflight: uq_apartments_building_unit_unmapped already exists'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM public.apartments AS unmapped
          JOIN public.apartments AS other
            ON other.building_id = unmapped.building_id
           AND other.unit_number = unmapped.unit_number
           AND other.id <> unmapped.id
         WHERE unmapped.entrance_id IS NULL
    ) THEN
        RAISE EXCEPTION
            '0035 preflight: unmapped apartment unit_number conflicts in a building'
            USING ERRCODE = 'unique_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM public.apartments AS a
          LEFT JOIN public.apartment_entrance_map AS m
            ON m.apartment_id = a.id
          LEFT JOIN public.building_entrances AS e
            ON e.id = a.entrance_id
         WHERE a.entrance_id IS NOT NULL
           AND (
                m.apartment_id IS NULL
                OR e.entrance_number IS NULL
                OR m.entrance_number IS DISTINCT FROM e.entrance_number
           )
    ) THEN
        RAISE EXCEPTION
            '0035 preflight: assigned apartment is missing a matching entrance map'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM public.apartments AS a
          JOIN public.apartment_entrance_map AS m
            ON m.apartment_id = a.id
         WHERE a.entrance_id IS NULL
    ) THEN
        RAISE EXCEPTION
            '0035 preflight: unmapped apartment has an entrance map'
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

CREATE UNIQUE INDEX uq_apartments_building_unit_unmapped
    ON public.apartments (building_id, unit_number)
    WHERE entrance_id IS NULL;

CREATE FUNCTION public.sjv_apartments_unit_lock_key(
    p_building_id bigint,
    p_unit_number text
)
RETURNS bigint
LANGUAGE sql
IMMUTABLE
STRICT
SET search_path = public, pg_temp
AS $$
    SELECT pg_catalog.hashtextextended(
        p_building_id::text || chr(31) || p_unit_number,
        8350035
    );
$$;

CREATE FUNCTION public.sjv_apartments_unit_uniqueness()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    lock_keys bigint[];
    lock_key bigint;
BEGIN
    -- Serialize writers of the same building and unit_number before any
    -- uniqueness read. UPDATE locks both the old and new keys in ascending
    -- order so two opposite renames cannot deadlock.
    lock_keys := ARRAY[
        public.sjv_apartments_unit_lock_key(NEW.building_id, NEW.unit_number)
    ];
    IF TG_OP = 'UPDATE' THEN
        lock_keys := lock_keys || ARRAY[
            public.sjv_apartments_unit_lock_key(OLD.building_id, OLD.unit_number)
        ];
    END IF;

    FOR lock_key IN
        SELECT DISTINCT candidate
          FROM unnest(lock_keys) AS candidate
         ORDER BY candidate
    LOOP
        PERFORM pg_catalog.pg_advisory_xact_lock(lock_key);
    END LOOP;

    -- Soft-deleted apartments keep their unit_number. Comparison is exact text.
    -- An unmapped apartment conflicts with every other apartment of the same
    -- building and unit_number. A mapped apartment conflicts with an unmapped
    -- apartment of that building and unit_number. Two mapped apartments may
    -- share a unit_number only in different entrances; the unchanged partial
    -- unique index uq_apartments_entrance_unit_partial still rejects the same
    -- entrance.
    IF EXISTS (
        SELECT 1
          FROM public.apartments AS a
         WHERE a.building_id = NEW.building_id
           AND a.unit_number = NEW.unit_number
           AND a.id IS DISTINCT FROM NEW.id
           AND (
                NEW.entrance_id IS NULL
                OR a.entrance_id IS NULL
           )
    ) THEN
        RAISE EXCEPTION
            'apartment unit_number conflicts in building %',
            NEW.building_id
            USING ERRCODE = 'unique_violation';
    END IF;

    RETURN NEW;
END;
$$;

ALTER FUNCTION public.sjv_apartments_unit_lock_key(bigint, text) OWNER TO sjv_owner;
ALTER FUNCTION public.sjv_apartments_unit_uniqueness() OWNER TO sjv_owner;

REVOKE ALL ON FUNCTION public.sjv_apartments_unit_lock_key(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.sjv_apartments_unit_uniqueness() FROM PUBLIC;

CREATE TRIGGER trg_apartments_unit_uniqueness
BEFORE INSERT OR UPDATE OF building_id, unit_number, entrance_id
ON public.apartments
FOR EACH ROW
EXECUTE FUNCTION public.sjv_apartments_unit_uniqueness();

DROP INDEX public.uq_apartments_building_unit;

-- Every assigned apartment must have a matching audit map at commit.
-- The check is deferred so an apartment and its map can be written in one
-- transaction. Mapping function sjv_map_apartment_entrance stays unchanged.
CREATE FUNCTION public.sjv_apartments_map_required()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    apt_id bigint;
    current_entrance_id bigint;
    assigned_number text;
    map_number text;
BEGIN
    IF TG_TABLE_NAME = 'apartments' THEN
        apt_id := NEW.id;
    ELSE
        apt_id := NEW.apartment_id;
    END IF;

    -- Deferred evaluation must use the apartment row as it exists now.
    SELECT a.entrance_id
      INTO current_entrance_id
      FROM public.apartments AS a
     WHERE a.id = apt_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT m.entrance_number
      INTO map_number
      FROM public.apartment_entrance_map AS m
     WHERE m.apartment_id = apt_id;

    IF current_entrance_id IS NULL THEN
        IF map_number IS NOT NULL THEN
            RAISE EXCEPTION
                'unmapped apartment % must not have apartment_entrance_map',
                apt_id
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NULL;
    END IF;

    IF map_number IS NULL THEN
        RAISE EXCEPTION
            'apartment % with entrance_id requires apartment_entrance_map',
            apt_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT e.entrance_number
      INTO assigned_number
      FROM public.building_entrances AS e
     WHERE e.id = current_entrance_id;
    IF assigned_number IS NULL THEN
        RAISE EXCEPTION
            'apartment % entrance_id does not exist',
            apt_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF map_number IS DISTINCT FROM assigned_number THEN
        RAISE EXCEPTION
            'apartment_entrance_map does not match apartments.entrance_id'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NULL;
END;
$$;

ALTER FUNCTION public.sjv_apartments_map_required() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION public.sjv_apartments_map_required() FROM PUBLIC;

CREATE CONSTRAINT TRIGGER trg_apartments_map_required
AFTER INSERT OR UPDATE OF entrance_id
ON public.apartments
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION public.sjv_apartments_map_required();

CREATE CONSTRAINT TRIGGER trg_apartment_entrance_map_required
AFTER INSERT
ON public.apartment_entrance_map
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION public.sjv_apartments_map_required();

RESET ROLE;
