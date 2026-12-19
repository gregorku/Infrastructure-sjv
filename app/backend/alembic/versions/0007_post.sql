-- 0007: age_ms / tx_boot / tx_uptime_ms match Python uint32/uint64.
-- SET ROLE sjv_owner is applied by Alembic upgrade() before this script.

-- ---------------------------------------------------------------------------
-- Ensure helper (same dual-path idea as 0006: fresh metadata vs upgrade)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION pg_temp.sjv_ensure_check(
    p_table regclass,
    p_name text,
    p_check_body text
)
RETURNS void
LANGUAGE plpgsql
AS $ensure$
DECLARE
    existing_def text;
    have text;
    want text;
BEGIN
    want := regexp_replace(lower(p_check_body), '\s+', '', 'g');
    want := regexp_replace(want, '::[a-z_][a-z0-9_]*', '', 'g');
    want := regexp_replace(want, '[()]', '', 'g');

    SELECT pg_get_constraintdef(c.oid)
    INTO existing_def
    FROM pg_constraint AS c
    WHERE c.conrelid = p_table
      AND c.conname = p_name
      AND c.contype = 'c';

    IF existing_def IS NOT NULL THEN
        have := regexp_replace(lower(existing_def), '\s+', '', 'g');
        have := regexp_replace(have, '^check', '');
        have := regexp_replace(have, '::[a-z_][a-z0-9_]*', '', 'g');
        have := regexp_replace(have, '[()]', '', 'g');
        IF have = want THEN
            RETURN;
        END IF;
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', p_table, p_name);
    END IF;

    EXECUTE format(
        'ALTER TABLE %s ADD CONSTRAINT %I CHECK (%s)',
        p_table,
        p_name,
        p_check_body
    );
END;
$ensure$;

-- ---------------------------------------------------------------------------
-- ingest_payload_items
-- ---------------------------------------------------------------------------
ALTER TABLE ingest_payload_items
    ALTER COLUMN age_ms TYPE numeric(20, 0)
    USING age_ms::numeric(20, 0);

ALTER TABLE ingest_payload_items
    ALTER COLUMN tx_boot TYPE bigint
    USING tx_boot::bigint;

ALTER TABLE ingest_payload_items
    ALTER COLUMN tx_uptime_ms TYPE numeric(20, 0)
    USING tx_uptime_ms::numeric(20, 0);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_payload_items'::regclass,
    'ck_ingest_payload_items_age_ms',
    'age_ms IS NULL OR (age_ms >= 0 AND age_ms <= 18446744073709551615)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_payload_items'::regclass,
    'ck_ingest_payload_items_tx_boot',
    'tx_boot IS NULL OR (tx_boot >= 0 AND tx_boot <= 4294967295)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_payload_items'::regclass,
    'ck_ingest_payload_items_tx_uptime_ms',
    'tx_uptime_ms IS NULL OR (tx_uptime_ms >= 0 AND tx_uptime_ms <= 18446744073709551615)'
);

-- ---------------------------------------------------------------------------
-- ingest_receipts (no tx_boot column)
-- ---------------------------------------------------------------------------
ALTER TABLE ingest_receipts
    ALTER COLUMN age_ms TYPE numeric(20, 0)
    USING age_ms::numeric(20, 0);

ALTER TABLE ingest_receipts
    ALTER COLUMN tx_uptime_ms TYPE numeric(20, 0)
    USING tx_uptime_ms::numeric(20, 0);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_receipts'::regclass,
    'ck_ingest_receipts_age_ms',
    'age_ms IS NULL OR (age_ms >= 0 AND age_ms <= 18446744073709551615)'
);

SELECT pg_temp.sjv_ensure_check(
    'public.ingest_receipts'::regclass,
    'ck_ingest_receipts_tx_uptime_ms',
    'tx_uptime_ms IS NULL OR (tx_uptime_ms >= 0 AND tx_uptime_ms <= 18446744073709551615)'
);

RESET ROLE;
