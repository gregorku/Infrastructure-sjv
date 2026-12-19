-- 0031: unique MQTT delivery hash on ingest_rejections.
-- Fresh installs already have the index from 0001 live metadata.
-- Fail-closed: any mismatch aborts the transaction. Existing rows are not
-- deleted or rewritten. Historical rows without delivery_sha256 stay in place.

DO $preflight$
DECLARE
    parent_oid oid;
    parent_kind "char";
    parent_schema text;
    part_strategy "char";
    part_key text;
    current_month date;
    child_count integer;
    current_count integer;
    bad_child text;
    invalid_hash_count integer;
    duplicate_count integer;
    historical_without_hash integer;
    mqtt_without_hash integer;
    existing_ok boolean;
    idx record;
    key2_norm text;
    pred_norm text;
BEGIN
    parent_oid := to_regclass('public.ingest_rejections');
    IF parent_oid IS NULL THEN
        RAISE EXCEPTION '0031 preflight: public.ingest_rejections is missing';
    END IF;

    SELECT c.relkind, n.nspname, p.partstrat, pg_get_partkeydef(c.oid)
      INTO parent_kind, parent_schema, part_strategy, part_key
      FROM pg_class AS c
      JOIN pg_namespace AS n ON n.oid = c.relnamespace
      LEFT JOIN pg_partitioned_table AS p ON p.partrelid = c.oid
     WHERE c.oid = parent_oid;

    IF parent_schema IS DISTINCT FROM 'public'
       OR parent_kind IS DISTINCT FROM 'p'
       OR part_strategy IS DISTINCT FROM 'r'
       OR part_key IS DISTINCT FROM 'RANGE (partition_month)' THEN
        RAISE EXCEPTION
            '0031 preflight: ingest_rejections parent is not public RANGE (partition_month); schema=% relkind=% partstrat=% partkey=%',
            parent_schema, parent_kind, part_strategy, part_key;
    END IF;

    current_month := date_trunc('month', (now() AT TIME ZONE 'UTC'))::date;

    SELECT count(*)
      INTO child_count
      FROM pg_inherits AS inheritance
     WHERE inheritance.inhparent = parent_oid;

    IF child_count = 0 THEN
        RAISE EXCEPTION '0031 preflight: ingest_rejections has no partitions';
    END IF;

    SELECT child.relname
      INTO bad_child
      FROM pg_inherits AS inheritance
      JOIN pg_class AS child ON child.oid = inheritance.inhrelid
     WHERE inheritance.inhparent = parent_oid
       AND (
            pg_get_expr(child.relpartbound, child.oid) = 'DEFAULT'
            OR child.relkind IS DISTINCT FROM 'r'
            OR inheritance.inhdetachpending
            OR child.relname !~ '^ingest_rejections_p[0-9]{6}$'
            OR substring(child.relname FROM '^ingest_rejections_p([0-9]{6})$')
                !~ '^[0-9]{4}(0[1-9]|1[0-2])$'
            OR (regexp_match(
                    pg_get_expr(child.relpartbound, child.oid),
                    '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
                ))[1]::date IS DISTINCT FROM to_date(
                    substring(child.relname FROM '^ingest_rejections_p([0-9]{6})$') || '01',
                    'YYYYMMDD'
                )
            OR (regexp_match(
                    pg_get_expr(child.relpartbound, child.oid),
                    '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
                ))[2]::date IS DISTINCT FROM (
                    to_date(
                        substring(child.relname FROM '^ingest_rejections_p([0-9]{6})$') || '01',
                        'YYYYMMDD'
                    ) + interval '1 month'
                )::date
       )
     LIMIT 1;

    IF bad_child IS NOT NULL THEN
        RAISE EXCEPTION '0031 preflight: invalid ingest_rejections partition %', bad_child;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM pg_inherits AS inheritance
          JOIN pg_class AS child ON child.oid = inheritance.inhrelid
         WHERE inheritance.inhparent = parent_oid
           AND pg_get_expr(child.relpartbound, child.oid) = 'DEFAULT'
    ) THEN
        RAISE EXCEPTION '0031 preflight: ingest_rejections has a DEFAULT partition';
    END IF;

    SELECT count(*)
      INTO current_count
      FROM pg_inherits AS inheritance
      JOIN pg_class AS child ON child.oid = inheritance.inhrelid
     WHERE inheritance.inhparent = parent_oid
       AND child.relname = 'ingest_rejections_p' || to_char(current_month, 'YYYYMM')
       AND (regexp_match(
                pg_get_expr(child.relpartbound, child.oid),
                '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
            ))[1]::date = current_month
       AND (regexp_match(
                pg_get_expr(child.relpartbound, child.oid),
                '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
            ))[2]::date = (current_month + interval '1 month')::date;

    IF current_count <> 1 THEN
        RAISE EXCEPTION
            '0031 preflight: current UTC month partition ingest_rejections_p% is missing or has the wrong bound',
            to_char(current_month, 'YYYYMM');
    END IF;

    SELECT count(*)
      INTO invalid_hash_count
      FROM public.ingest_rejections
     WHERE detail ? 'delivery_sha256'
       AND (
            jsonb_typeof(detail -> 'delivery_sha256') IS DISTINCT FROM 'string'
            OR detail ->> 'delivery_sha256' !~ '^[0-9a-f]{64}$'
       );

    IF invalid_hash_count > 0 THEN
        RAISE EXCEPTION
            '0031 preflight: % ingest_rejections rows have an invalid detail.delivery_sha256',
            invalid_hash_count;
    END IF;

    SELECT count(*)
      INTO duplicate_count
      FROM (
            SELECT partition_month, detail ->> 'delivery_sha256' AS delivery_sha256
              FROM public.ingest_rejections
             WHERE transport = 'mqtt'
               AND detail ? 'delivery_sha256'
             GROUP BY partition_month, detail ->> 'delivery_sha256'
            HAVING count(*) > 1
      ) AS duplicates;

    IF duplicate_count > 0 THEN
        RAISE EXCEPTION
            '0031 preflight: % duplicate MQTT delivery_sha256 groups exist in the same partition_month',
            duplicate_count;
    END IF;

    -- Historical rows without the key, including MQTT rows written before the
    -- E2.3 writer, stay unchanged. The partial unique index does not cover
    -- them. 0031 does not introduce a writer-contract marker, so a missing
    -- hash cannot be classified as a new-writer row. Those rows are preserved
    -- and are not rewritten. A present but invalid hash still aborts above.
    SELECT count(*)
      INTO historical_without_hash
      FROM public.ingest_rejections
     WHERE detail IS NULL OR NOT (detail ? 'delivery_sha256');

    SELECT count(*)
      INTO mqtt_without_hash
      FROM public.ingest_rejections
     WHERE transport = 'mqtt'
       AND (detail IS NULL OR NOT (detail ? 'delivery_sha256'));

    RAISE NOTICE
        '0031 preflight: preserving % historical rows without delivery_sha256, including % MQTT rows',
        historical_without_hash, mqtt_without_hash;

    SELECT
        idx.relkind,
        i.indrelid,
        i.indisunique,
        i.indisvalid,
        i.indisready,
        i.indislive,
        i.indnkeyatts,
        i.indnatts,
        i.indpred,
        am.amname,
        pg_get_indexdef(i.indexrelid, 1, true) AS key1,
        lower(regexp_replace(regexp_replace(coalesce(pg_get_indexdef(i.indexrelid, 2, true), ''), '::[a-zA-Z_][a-zA-Z0-9_]*', '', 'g'), '[[:space:]()]', '', 'g')) AS key2_norm,
        lower(regexp_replace(regexp_replace(coalesce(pg_get_expr(i.indpred, i.indrelid, true), ''), '::[a-zA-Z_][a-zA-Z0-9_]*', '', 'g'), '[[:space:]()]', '', 'g')) AS pred_norm
      INTO idx
      FROM pg_class AS idx
      JOIN pg_namespace AS nsp ON nsp.oid = idx.relnamespace
      LEFT JOIN pg_index AS i ON i.indexrelid = idx.oid
      LEFT JOIN pg_am AS am ON am.oid = idx.relam
     WHERE nsp.nspname = 'public'
       AND idx.relname = 'uq_ingest_rejections_mqtt_delivery_sha256';

    IF FOUND THEN
        key2_norm := idx.key2_norm;
        pred_norm := idx.pred_norm;
        existing_ok :=
            idx.relkind = 'I'
            AND idx.indrelid = parent_oid
            AND idx.indisunique
            AND idx.indisvalid
            AND idx.indisready
            AND idx.indislive
            AND idx.amname = 'btree'
            AND idx.indnkeyatts = 2
            AND idx.indnatts = 2
            AND idx.indpred IS NOT NULL
            AND idx.key1 = 'partition_month'
            AND key2_norm = 'detail->>''delivery_sha256'''
            AND pred_norm IN (
                'transport=''mqtt''anddetail?''delivery_sha256''',
                'detail?''delivery_sha256''andtransport=''mqtt''',
                'transport=''mqtt''andjsonb_existsdetail,''delivery_sha256''',
                'jsonb_existsdetail,''delivery_sha256''andtransport=''mqtt'''
            );
        IF NOT existing_ok THEN
            RAISE EXCEPTION
                '0031 preflight: existing index uq_ingest_rejections_mqtt_delivery_sha256 does not match the approved definition';
        END IF;
    END IF;
END
$preflight$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ingest_rejections_mqtt_delivery_sha256
ON public.ingest_rejections (
    partition_month,
    (detail->>'delivery_sha256')
)
WHERE transport = 'mqtt'
  AND detail ? 'delivery_sha256';

DO $verify$
DECLARE
    parent_oid oid;
    parent_index_oid oid;
    child_count integer;
    attached_count integer;
    bad_link text;
    idx record;
    key2_norm text;
    pred_norm text;
BEGIN
    parent_oid := to_regclass('public.ingest_rejections');
    parent_index_oid := to_regclass('public.uq_ingest_rejections_mqtt_delivery_sha256');

    IF parent_oid IS NULL THEN
        RAISE EXCEPTION '0031 verify: public.ingest_rejections is missing';
    END IF;
    IF parent_index_oid IS NULL THEN
        RAISE EXCEPTION '0031 verify: parent index uq_ingest_rejections_mqtt_delivery_sha256 is missing';
    END IF;

    SELECT
        idx.relkind,
        i.indrelid,
        i.indisunique,
        i.indisvalid,
        i.indisready,
        i.indislive,
        i.indnkeyatts,
        i.indnatts,
        i.indpred,
        am.amname,
        pg_get_indexdef(i.indexrelid, 1, true) AS key1,
        lower(regexp_replace(regexp_replace(coalesce(pg_get_indexdef(i.indexrelid, 2, true), ''), '::[a-zA-Z_][a-zA-Z0-9_]*', '', 'g'), '[[:space:]()]', '', 'g')) AS key2_norm,
        lower(regexp_replace(regexp_replace(coalesce(pg_get_expr(i.indpred, i.indrelid, true), ''), '::[a-zA-Z_][a-zA-Z0-9_]*', '', 'g'), '[[:space:]()]', '', 'g')) AS pred_norm
      INTO idx
      FROM pg_class AS idx
      JOIN pg_index AS i ON i.indexrelid = idx.oid
      JOIN pg_am AS am ON am.oid = idx.relam
     WHERE idx.oid = parent_index_oid;

    IF NOT FOUND THEN
        RAISE EXCEPTION '0031 verify: parent index catalog row is missing';
    END IF;

    key2_norm := idx.key2_norm;
    pred_norm := idx.pred_norm;

    IF idx.relkind IS DISTINCT FROM 'I'
       OR idx.indrelid IS DISTINCT FROM parent_oid
       OR NOT idx.indisunique
       OR NOT idx.indisvalid
       OR NOT idx.indisready
       OR NOT idx.indislive
       OR idx.amname IS DISTINCT FROM 'btree'
       OR idx.indnkeyatts IS DISTINCT FROM 2
       OR idx.indnatts IS DISTINCT FROM 2
       OR idx.indpred IS NULL
       OR idx.key1 IS DISTINCT FROM 'partition_month'
       OR key2_norm IS DISTINCT FROM 'detail->>''delivery_sha256'''
       OR pred_norm NOT IN (
            'transport=''mqtt''anddetail?''delivery_sha256''',
            'detail?''delivery_sha256''andtransport=''mqtt''',
            'transport=''mqtt''andjsonb_existsdetail,''delivery_sha256''',
            'jsonb_existsdetail,''delivery_sha256''andtransport=''mqtt'''
       ) THEN
        RAISE EXCEPTION
            '0031 verify: parent index definition, uniqueness, indisvalid or indisready does not match the approved index';
    END IF;

    SELECT count(*)
      INTO child_count
      FROM pg_inherits AS inheritance
     WHERE inheritance.inhparent = parent_oid;

    SELECT count(*)
      INTO attached_count
      FROM pg_inherits AS index_inheritance
     WHERE index_inheritance.inhparent = parent_index_oid;

    IF attached_count IS DISTINCT FROM child_count THEN
        RAISE EXCEPTION
            '0031 verify: attached child indexes (%) do not match child partitions (%)',
            attached_count, child_count;
    END IF;

    SELECT child_tbl.relname
      INTO bad_link
      FROM pg_inherits AS table_inheritance
      JOIN pg_class AS child_tbl ON child_tbl.oid = table_inheritance.inhrelid
      LEFT JOIN LATERAL (
            SELECT
                ci.indexrelid,
                ci.indrelid,
                ci.indisunique,
                ci.indisvalid,
                ci.indisready,
                ci.indislive
              FROM pg_index AS ci
              JOIN pg_inherits AS index_inheritance
                ON index_inheritance.inhrelid = ci.indexrelid
             WHERE ci.indrelid = child_tbl.oid
               AND index_inheritance.inhparent = parent_index_oid
      ) AS child_meta ON true
     WHERE table_inheritance.inhparent = parent_oid
       AND (
            child_meta.indexrelid IS NULL
            OR child_meta.indrelid IS DISTINCT FROM child_tbl.oid
            OR child_meta.indisunique IS DISTINCT FROM true
            OR NOT child_meta.indisvalid
            OR NOT child_meta.indisready
            OR NOT child_meta.indislive
       )
     LIMIT 1;

    IF bad_link IS NOT NULL THEN
        RAISE EXCEPTION
            '0031 verify: child partition % is missing a valid attached unique index',
            bad_link;
    END IF;
END
$verify$;

RESET ROLE;
