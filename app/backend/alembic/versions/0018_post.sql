-- sjv_close_meter_day is SECURITY INVOKER (must COMMIT per meter).
-- Its meter-id scan reads meter_readings / meter_daily_values as the caller.
-- sjv_maintenance already has EXECUTE on the procedure; grant the SELECT it needs.

GRANT SELECT ON TABLE public.meter_readings TO sjv_maintenance;
GRANT SELECT ON TABLE public.meter_daily_values TO sjv_maintenance;

-- Early 0017 drafts used uq_meters_wmbus_id_verified; rename without a verified-state column.
-- Registration + input filter establish W-MBus binding; DB only enforces non-NULL uniqueness.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM pg_class AS c
          JOIN pg_namespace AS n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname = 'uq_meters_wmbus_id_verified'
           AND c.relkind = 'i'
    ) AND NOT EXISTS (
        SELECT 1
          FROM pg_class AS c
          JOIN pg_namespace AS n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname = 'uq_meters_wmbus_id'
           AND c.relkind = 'i'
    ) THEN
        ALTER INDEX public.uq_meters_wmbus_id_verified RENAME TO uq_meters_wmbus_id;
    END IF;
END $$;

RESET ROLE;
