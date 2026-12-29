-- One-shot seed of building
--   Společenství vlastníků Hornická 1275 a 1276 Jirkov
-- and 19 assigned apartments from evidence_meridel_SJV(4).xlsx, sheet Měřidla.
-- Apartment 1275/04 is included on purpose.
--
-- Requires Alembic head 0035_apartment_unit_by_entrance.
-- Run only with psql -v ON_ERROR_STOP=1 as a login that can SET ROLE sjv_owner.
-- This file does not change schema, grants, meters, installations, members or readings.

\set ON_ERROR_STOP on

BEGIN;

-- alembic_version is readable by the login role sjv_bootstrap, not by sjv_owner.
DO $$
DECLARE
    schema_version text;
BEGIN
    SELECT version_num
      INTO schema_version
      FROM public.alembic_version;
    IF schema_version IS DISTINCT FROM '0035_apartment_unit_by_entrance' THEN
        RAISE EXCEPTION
            'seed requires alembic head 0035_apartment_unit_by_entrance, got %',
            schema_version
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

SET LOCAL ROLE sjv_owner;

DO $$
DECLARE
    expected_building_name constant text :=
        'Společenství vlastníků Hornická 1275 a 1276 Jirkov';
    mapped_by_value constant text := 'seed_sjv_building_apartments';
    building_count integer;
    entrance_count integer;
    apartment_count integer;
    map_count integer;
    unexpected_count integer;
    v_building_id bigint;
    v_building_deleted timestamptz;
    v_entrance_1275_id bigint;
    v_entrance_1276_id bigint;
    v_entrance_id bigint;
    v_apartment_id bigint;
    v_apartment_deleted timestamptz;
    v_map_number text;
    rec record;
BEGIN
    IF current_user IS DISTINCT FROM 'sjv_owner' THEN
        RAISE EXCEPTION
            'seed requires current_user sjv_owner, got %',
            current_user
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    IF to_regclass('public.uq_apartments_building_unit_unmapped') IS NULL
       OR to_regclass('public.apartments') IS NULL
       OR to_regclass('public.apartment_entrance_map') IS NULL
       OR NOT EXISTS (
            SELECT 1
              FROM pg_trigger
             WHERE tgname = 'trg_apartments_map_required'
               AND tgrelid = 'public.apartments'::regclass
               AND NOT tgisinternal
               AND tgenabled IN ('O', 'A')
               AND tgdeferrable
               AND tginitdeferred
       )
       OR NOT EXISTS (
            SELECT 1
              FROM pg_trigger
             WHERE tgname = 'trg_apartment_entrance_map_required'
               AND tgrelid = 'public.apartment_entrance_map'::regclass
               AND NOT tgisinternal
               AND tgenabled IN ('O', 'A')
               AND tgdeferrable
               AND tginitdeferred
       ) THEN
        RAISE EXCEPTION
            'seed requires enabled deferred user triggers trg_apartments_map_required on public.apartments and trg_apartment_entrance_map_required on public.apartment_entrance_map'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Serialize concurrent seed runs for this building name until COMMIT/ROLLBACK.
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended(expected_building_name, 83512751276)
    );

    SELECT count(*)
      INTO building_count
      FROM public.buildings
     WHERE name = expected_building_name;
    IF building_count > 1 THEN
        RAISE EXCEPTION
            'building name % matches % rows',
            expected_building_name,
            building_count
            USING ERRCODE = 'unique_violation';
    ELSIF building_count = 0 THEN
        INSERT INTO public.buildings (name)
        VALUES (expected_building_name)
        RETURNING id, deleted_at
          INTO v_building_id, v_building_deleted;
    ELSE
        SELECT id, deleted_at
          INTO v_building_id, v_building_deleted
          FROM public.buildings
         WHERE name = expected_building_name
         FOR UPDATE;
    END IF;

    IF v_building_deleted IS NOT NULL THEN
        RAISE EXCEPTION
            'building % is soft-deleted',
            v_building_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO entrance_count
      FROM public.building_entrances
     WHERE entrance_number = '1275';
    IF entrance_count <> 1 THEN
        RAISE EXCEPTION
            'entrance_number 1275 must exist exactly once, found %',
            entrance_count
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT id
      INTO v_entrance_1275_id
      FROM public.building_entrances
     WHERE entrance_number = '1275'
       AND deleted_at IS NULL;
    IF v_entrance_1275_id IS NULL THEN
        RAISE EXCEPTION
            'entrance_number 1275 is missing or soft-deleted'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO entrance_count
      FROM public.building_entrances
     WHERE entrance_number = '1276';
    IF entrance_count <> 1 THEN
        RAISE EXCEPTION
            'entrance_number 1276 must exist exactly once, found %',
            entrance_count
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT id
      INTO v_entrance_1276_id
      FROM public.building_entrances
     WHERE entrance_number = '1276'
       AND deleted_at IS NULL;
    IF v_entrance_1276_id IS NULL THEN
        RAISE EXCEPTION
            'entrance_number 1276 is missing or soft-deleted'
            USING ERRCODE = 'check_violation';
    END IF;

    FOR rec IN
        SELECT *
          FROM (
                VALUES
                    ('1275', '01'),
                    ('1275', '02'),
                    ('1275', '03'),
                    ('1275', '04'),
                    ('1275', '05'),
                    ('1275', '06'),
                    ('1275', '07'),
                    ('1275', '08'),
                    ('1275', '09'),
                    ('1275', '10'),
                    ('1275', '11'),
                    ('1276', '01'),
                    ('1276', '02'),
                    ('1276', '03'),
                    ('1276', '04'),
                    ('1276', '05'),
                    ('1276', '06'),
                    ('1276', '07'),
                    ('1276', '08')
               ) AS expected(entrance_number, unit_number)
         ORDER BY entrance_number, unit_number
    LOOP
        IF rec.entrance_number = '1275' THEN
            v_entrance_id := v_entrance_1275_id;
        ELSE
            v_entrance_id := v_entrance_1276_id;
        END IF;

        SELECT count(*)
          INTO apartment_count
          FROM public.apartments
         WHERE building_id = v_building_id
           AND unit_number = rec.unit_number
           AND entrance_id IS NULL;
        IF apartment_count > 0 THEN
            RAISE EXCEPTION
                'building % has an unmapped apartment with unit_number %',
                v_building_id,
                rec.unit_number
                USING ERRCODE = 'unique_violation';
        END IF;

        SELECT count(*)
          INTO apartment_count
          FROM public.apartments
         WHERE building_id = v_building_id
           AND entrance_id = v_entrance_id
           AND unit_number = rec.unit_number;
        IF apartment_count > 1 THEN
            RAISE EXCEPTION
                'building % entrance % unit_number % matches % apartments',
                v_building_id,
                rec.entrance_number,
                rec.unit_number,
                apartment_count
                USING ERRCODE = 'unique_violation';
        END IF;

        IF apartment_count = 1 THEN
            SELECT id, deleted_at
              INTO v_apartment_id, v_apartment_deleted
              FROM public.apartments
             WHERE building_id = v_building_id
               AND entrance_id = v_entrance_id
               AND unit_number = rec.unit_number
             FOR UPDATE;
            IF v_apartment_deleted IS NOT NULL THEN
                RAISE EXCEPTION
                    'apartment % entrance % unit_number % is soft-deleted',
                    v_apartment_id,
                    rec.entrance_number,
                    rec.unit_number
                    USING ERRCODE = 'check_violation';
            END IF;
        ELSE
            SELECT count(*)
              INTO apartment_count
              FROM public.apartments
             WHERE entrance_id = v_entrance_id
               AND unit_number = rec.unit_number;
            IF apartment_count > 0 THEN
                RAISE EXCEPTION
                    'entrance % unit_number % is already used by another building',
                    rec.entrance_number,
                    rec.unit_number
                    USING ERRCODE = 'unique_violation';
            END IF;

            INSERT INTO public.apartments (
                building_id, entrance_id, unit_number
            ) VALUES (
                v_building_id, v_entrance_id, rec.unit_number
            )
            RETURNING id
              INTO v_apartment_id;
        END IF;

        SELECT count(*)
          INTO map_count
          FROM public.apartment_entrance_map
         WHERE apartment_id = v_apartment_id;
        IF map_count > 1 THEN
            RAISE EXCEPTION
                'apartment % has % map rows',
                v_apartment_id,
                map_count
                USING ERRCODE = 'unique_violation';
        ELSIF map_count = 1 THEN
            SELECT entrance_number
              INTO v_map_number
              FROM public.apartment_entrance_map
             WHERE apartment_id = v_apartment_id;
            IF v_map_number IS DISTINCT FROM rec.entrance_number THEN
                RAISE EXCEPTION
                    'apartment % map entrance_number % does not match %',
                    v_apartment_id,
                    v_map_number,
                    rec.entrance_number
                    USING ERRCODE = 'check_violation';
            END IF;
        ELSE
            INSERT INTO public.apartment_entrance_map (
                apartment_id, entrance_number, mapped_by, note
            ) VALUES (
                v_apartment_id,
                rec.entrance_number,
                mapped_by_value,
                'evidence_meridel_SJV(4).xlsx / Měřidla'
            );
        END IF;
    END LOOP;

    SELECT count(*)
      INTO apartment_count
      FROM (
            VALUES
                (v_entrance_1275_id, '1275', '01'),
                (v_entrance_1275_id, '1275', '02'),
                (v_entrance_1275_id, '1275', '03'),
                (v_entrance_1275_id, '1275', '04'),
                (v_entrance_1275_id, '1275', '05'),
                (v_entrance_1275_id, '1275', '06'),
                (v_entrance_1275_id, '1275', '07'),
                (v_entrance_1275_id, '1275', '08'),
                (v_entrance_1275_id, '1275', '09'),
                (v_entrance_1275_id, '1275', '10'),
                (v_entrance_1275_id, '1275', '11'),
                (v_entrance_1276_id, '1276', '01'),
                (v_entrance_1276_id, '1276', '02'),
                (v_entrance_1276_id, '1276', '03'),
                (v_entrance_1276_id, '1276', '04'),
                (v_entrance_1276_id, '1276', '05'),
                (v_entrance_1276_id, '1276', '06'),
                (v_entrance_1276_id, '1276', '07'),
                (v_entrance_1276_id, '1276', '08')
           ) AS expected(entrance_id, entrance_number, unit_number)
      JOIN public.apartments AS a
        ON a.building_id = v_building_id
       AND a.entrance_id = expected.entrance_id
       AND a.unit_number = expected.unit_number
       AND a.deleted_at IS NULL
      JOIN public.apartment_entrance_map AS m
        ON m.apartment_id = a.id
       AND m.entrance_number = expected.entrance_number
     WHERE (
            SELECT count(*)
              FROM public.apartment_entrance_map AS maps
             WHERE maps.apartment_id = a.id
           ) = 1;
    IF apartment_count <> 19 THEN
        RAISE EXCEPTION
            'seed verification found % complete expected apartments, expected 19',
            apartment_count
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO unexpected_count
      FROM public.apartments AS a
     WHERE a.building_id = v_building_id
       AND a.deleted_at IS NULL
       AND a.entrance_id IN (v_entrance_1275_id, v_entrance_1276_id)
       AND NOT EXISTS (
            SELECT 1
              FROM (
                    VALUES
                        (v_entrance_1275_id, '01'),
                        (v_entrance_1275_id, '02'),
                        (v_entrance_1275_id, '03'),
                        (v_entrance_1275_id, '04'),
                        (v_entrance_1275_id, '05'),
                        (v_entrance_1275_id, '06'),
                        (v_entrance_1275_id, '07'),
                        (v_entrance_1275_id, '08'),
                        (v_entrance_1275_id, '09'),
                        (v_entrance_1275_id, '10'),
                        (v_entrance_1275_id, '11'),
                        (v_entrance_1276_id, '01'),
                        (v_entrance_1276_id, '02'),
                        (v_entrance_1276_id, '03'),
                        (v_entrance_1276_id, '04'),
                        (v_entrance_1276_id, '05'),
                        (v_entrance_1276_id, '06'),
                        (v_entrance_1276_id, '07'),
                        (v_entrance_1276_id, '08')
                   ) AS expected(entrance_id, unit_number)
             WHERE expected.entrance_id = a.entrance_id
               AND expected.unit_number = a.unit_number
       );
    IF unexpected_count > 0 THEN
        RAISE EXCEPTION
            'building % has % unexpected active apartments assigned to entrances 1275 or 1276',
            v_building_id,
            unexpected_count
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*)
      INTO unexpected_count
      FROM public.apartments AS a
     WHERE a.building_id = v_building_id
       AND a.entrance_id IS NULL;
    IF unexpected_count > 0 THEN
        RAISE EXCEPTION
            'building % has % unexpected apartments with entrance_id IS NULL',
            v_building_id,
            unexpected_count
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

SELECT
    b.name AS building_name,
    b.id AS building_id,
    e.entrance_number,
    e.id AS entrance_id,
    a.unit_number,
    a.id AS apartment_id,
    m.entrance_number AS map_entrance_number
FROM public.buildings AS b
JOIN public.apartments AS a
  ON a.building_id = b.id
JOIN public.building_entrances AS e
  ON e.id = a.entrance_id
JOIN public.apartment_entrance_map AS m
  ON m.apartment_id = a.id
WHERE b.name = 'Společenství vlastníků Hornická 1275 a 1276 Jirkov'
  AND e.entrance_number IN ('1275', '1276')
  AND (
        (e.entrance_number = '1275' AND a.unit_number IN (
            '01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11'
        ))
        OR
        (e.entrance_number = '1276' AND a.unit_number IN (
            '01', '02', '03', '04', '05', '06', '07', '08'
        ))
  )
ORDER BY e.entrance_number, a.unit_number, a.id;

COMMIT;
