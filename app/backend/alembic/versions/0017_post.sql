-- R31 B4: registry attributes on meters + nameplate source stream.
-- Safe on fresh installs where 0001 already created model/index from metadata.

ALTER TABLE public.meters ADD COLUMN IF NOT EXISTS model text;

CREATE UNIQUE INDEX IF NOT EXISTS uq_meters_wmbus_id
    ON public.meters (wmbus_id)
    WHERE wmbus_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM source_streams WHERE code = 'nameplate'
    ) THEN
        INSERT INTO source_streams (code, kind, description)
        VALUES (
            'nameplate',
            'manual',
            'Physical nameplate / manufacturer serial (not Wireless M-Bus ID)'
        );
    END IF;
END $$;

RESET ROLE;
