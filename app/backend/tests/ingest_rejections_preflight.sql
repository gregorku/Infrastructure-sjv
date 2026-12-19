-- E2.2.4/E2.2.5 read-only preflight for future migration 0031.
-- SELECT only. Not a production migration. Do not CREATE, INSERT, UPDATE,
-- DELETE, ALTER, DROP, GRANT or REVOKE from this file.

-- 01 parent table
SELECT
    '01_parent_table' AS check_id,
    CASE
        WHEN c.oid IS NULL THEN 'BLOCKER'
        WHEN n.nspname IS DISTINCT FROM 'public' THEN 'BLOCKER'
        WHEN c.relkind IS DISTINCT FROM 'p' THEN 'BLOCKER'
        WHEN p.partstrat IS DISTINCT FROM 'r' THEN 'BLOCKER'
        WHEN pg_get_partkeydef(c.oid) IS DISTINCT FROM 'RANGE (partition_month)' THEN 'BLOCKER'
        ELSE 'PASS'
    END AS severity,
    CASE
        WHEN c.oid IS NULL THEN 'public.ingest_rejections is missing'
        ELSE format(
            'schema=%s relkind=%s partstrat=%s partkey=%s',
            n.nspname,
            c.relkind,
            p.partstrat,
            pg_get_partkeydef(c.oid)
        )
    END AS detail
FROM (SELECT to_regclass('public.ingest_rejections') AS oid) AS target
LEFT JOIN pg_class AS c ON c.oid = target.oid
LEFT JOIN pg_namespace AS n ON n.oid = c.relnamespace
LEFT JOIN pg_partitioned_table AS p ON p.partrelid = c.oid;

-- 02 partitions: name, bounds, current UTC month
WITH current_month AS (
    SELECT date_trunc('month', (now() AT TIME ZONE 'UTC'))::date AS month_start
),
children AS (
    SELECT
        child.oid,
        child.relname,
        child.relkind,
        inheritance.inhdetachpending,
        pg_get_expr(child.relpartbound, child.oid) AS bound,
        substring(child.relname FROM '^ingest_rejections_p([0-9]{6})$') AS yyyymm
    FROM pg_inherits AS inheritance
    JOIN pg_class AS child ON child.oid = inheritance.inhrelid
    WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
),
parsed AS (
    SELECT
        children.*,
        CASE
            WHEN children.yyyymm ~ '^[0-9]{4}(0[1-9]|1[0-2])$'
                THEN to_date(children.yyyymm || '01', 'YYYYMMDD')
        END AS name_month,
        (regexp_match(
            children.bound,
            '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
        ))[1]::date AS bound_from,
        (regexp_match(
            children.bound,
            '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
        ))[2]::date AS bound_to
    FROM children
)
SELECT
    '02_partitions' AS check_id,
    CASE
        WHEN to_regclass('public.ingest_rejections') IS NULL THEN 'BLOCKER'
        WHEN count(*) = 0 THEN 'BLOCKER'
        WHEN count(*) FILTER (
            WHERE parsed.bound = 'DEFAULT'
               OR parsed.relkind IS DISTINCT FROM 'r'
               OR parsed.inhdetachpending
               OR parsed.yyyymm IS NULL
               OR parsed.name_month IS NULL
               OR parsed.bound_from IS NULL
               OR parsed.bound_to IS NULL
               OR parsed.bound_from IS DISTINCT FROM parsed.name_month
               OR parsed.bound_to IS DISTINCT FROM (parsed.name_month + interval '1 month')::date
        ) > 0 THEN 'BLOCKER'
        WHEN count(*) FILTER (
            WHERE parsed.name_month = current_month.month_start
              AND parsed.relname = 'ingest_rejections_p' || to_char(current_month.month_start, 'YYYYMM')
              AND parsed.bound_from = current_month.month_start
              AND parsed.bound_to = (current_month.month_start + interval '1 month')::date
        ) <> 1 THEN 'BLOCKER'
        WHEN count(*) FILTER (
            WHERE parsed.name_month = (current_month.month_start - interval '1 month')::date
        ) = 0 THEN 'WARNING'
        WHEN count(*) FILTER (
            WHERE parsed.name_month < (current_month.month_start - interval '24 months')::date
        ) > 0 THEN 'WARNING'
        ELSE 'PASS'
    END AS severity,
    format(
        'children=%s current_utc=%s names=%s',
        count(*),
        to_char(current_month.month_start, 'YYYY-MM'),
        coalesce(string_agg(parsed.relname, ', ' ORDER BY parsed.relname), '')
    ) AS detail
FROM current_month
LEFT JOIN parsed ON true
GROUP BY current_month.month_start;

-- 02b each child
WITH current_month AS (
    SELECT date_trunc('month', (now() AT TIME ZONE 'UTC'))::date AS month_start
),
children AS (
    SELECT
        child.relname,
        child.relkind,
        inheritance.inhdetachpending,
        pg_get_expr(child.relpartbound, child.oid) AS bound,
        substring(child.relname FROM '^ingest_rejections_p([0-9]{6})$') AS yyyymm
    FROM pg_inherits AS inheritance
    JOIN pg_class AS child ON child.oid = inheritance.inhrelid
    WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
),
parsed AS (
    SELECT
        children.*,
        CASE
            WHEN children.yyyymm ~ '^[0-9]{4}(0[1-9]|1[0-2])$'
                THEN to_date(children.yyyymm || '01', 'YYYYMMDD')
        END AS name_month,
        (regexp_match(
            children.bound,
            '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
        ))[1]::date AS bound_from,
        (regexp_match(
            children.bound,
            '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
        ))[2]::date AS bound_to
    FROM children
)
SELECT
    '02b_child_detail' AS check_id,
    CASE
        WHEN parsed.bound = 'DEFAULT' THEN 'BLOCKER'
        WHEN parsed.relkind IS DISTINCT FROM 'r' THEN 'BLOCKER'
        WHEN parsed.inhdetachpending THEN 'BLOCKER'
        WHEN parsed.yyyymm IS NULL OR parsed.name_month IS NULL THEN 'BLOCKER'
        WHEN parsed.bound_from IS NULL OR parsed.bound_to IS NULL THEN 'BLOCKER'
        WHEN parsed.bound_from IS DISTINCT FROM parsed.name_month THEN 'BLOCKER'
        WHEN parsed.bound_to IS DISTINCT FROM (parsed.name_month + interval '1 month')::date THEN 'BLOCKER'
        WHEN parsed.name_month = current_month.month_start THEN 'PASS'
        WHEN parsed.name_month < (current_month.month_start - interval '24 months')::date THEN 'WARNING'
        ELSE 'PASS'
    END AS severity,
    format(
        'name=%s relkind=%s detach_pending=%s bound=%s name_month=%s bound_from=%s bound_to=%s',
        parsed.relname,
        parsed.relkind,
        parsed.inhdetachpending,
        parsed.bound,
        parsed.name_month,
        parsed.bound_from,
        parsed.bound_to
    ) AS detail
FROM parsed
CROSS JOIN current_month
ORDER BY parsed.relname;

-- 03 default partition
SELECT
    '03_default_partition' AS check_id,
    CASE
        WHEN to_regclass('public.ingest_rejections') IS NULL THEN 'BLOCKER'
        WHEN count(*) FILTER (
            WHERE pg_get_expr(child.relpartbound, child.oid) = 'DEFAULT'
        ) = 0 THEN 'PASS'
        ELSE 'BLOCKER'
    END AS severity,
    CASE
        WHEN count(*) FILTER (
            WHERE pg_get_expr(child.relpartbound, child.oid) = 'DEFAULT'
        ) = 0 THEN 'no default partition'
        ELSE 'default partition exists'
    END AS detail
FROM pg_inherits AS inheritance
JOIN pg_class AS child ON child.oid = inheritance.inhrelid
WHERE inheritance.inhparent = to_regclass('public.ingest_rejections');

-- 04 target index definition before 0031
WITH target AS (
    SELECT
        idx.oid,
        idx.relname,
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
        pg_get_indexdef(i.indexrelid, 2, true) AS key2,
        pg_get_expr(i.indpred, i.indrelid, true) AS predicate,
        lower(regexp_replace(regexp_replace(coalesce(pg_get_indexdef(i.indexrelid, 2, true), ''), '::[a-zA-Z_][a-zA-Z0-9_]*', '', 'g'), '[[:space:]()]', '', 'g')) AS key2_norm,
        lower(regexp_replace(regexp_replace(coalesce(pg_get_expr(i.indpred, i.indrelid, true), ''), '::[a-zA-Z_][a-zA-Z0-9_]*', '', 'g'), '[[:space:]()]', '', 'g')) AS pred_norm
    FROM pg_class AS idx
    JOIN pg_namespace AS nsp ON nsp.oid = idx.relnamespace
    LEFT JOIN pg_index AS i ON i.indexrelid = idx.oid
    LEFT JOIN pg_am AS am ON am.oid = idx.relam
    WHERE nsp.nspname = 'public'
      AND idx.relname = 'uq_ingest_rejections_mqtt_delivery_sha256'
)
SELECT
    '04_target_index' AS check_id,
    CASE
        WHEN to_regclass('public.ingest_rejections') IS NULL THEN 'BLOCKER'
        WHEN NOT EXISTS (SELECT 1 FROM target) THEN 'PASS'
        WHEN EXISTS (
            SELECT 1
            FROM target
            WHERE target.relkind = 'I'
              AND target.indrelid = to_regclass('public.ingest_rejections')
              AND target.indisunique
              AND target.indisvalid
              AND target.indisready
              AND target.indislive
              AND target.amname = 'btree'
              AND target.indnkeyatts = 2
              AND target.indnatts = 2
              AND target.indpred IS NOT NULL
              AND target.key1 = 'partition_month'
              AND target.key2_norm = 'detail->>''delivery_sha256'''
              AND target.pred_norm IN (
                    'transport=''mqtt''anddetail?''delivery_sha256''',
                    'detail?''delivery_sha256''andtransport=''mqtt''',
                    'transport=''mqtt''andjsonb_existsdetail,''delivery_sha256''',
                    'jsonb_existsdetail,''delivery_sha256''andtransport=''mqtt'''
              )
        ) THEN 'WARNING'
        ELSE 'BLOCKER'
    END AS severity,
    CASE
        WHEN NOT EXISTS (SELECT 1 FROM target) THEN 'target index is absent, expected before 0031'
        ELSE (
            SELECT format(
                'relkind=%s unique=%s valid=%s ready=%s live=%s am=%s keys=%s/%s key1=%s key2=%s pred=%s',
                target.relkind,
                target.indisunique,
                target.indisvalid,
                target.indisready,
                target.indislive,
                target.amname,
                target.indnkeyatts,
                target.indnatts,
                target.key1,
                target.key2,
                target.predicate
            )
            FROM target
        )
    END AS detail;

-- 04b all indexes on parent and children
SELECT
    '04b_index_definitions' AS check_id,
    CASE
        WHEN NOT i.indisvalid OR NOT i.indisready OR NOT i.indislive THEN 'BLOCKER'
        ELSE 'PASS'
    END AS severity,
    format(
        'table=%s index=%s relkind=%s unique=%s valid=%s ready=%s live=%s def=%s',
        tbl.relname,
        idx.relname,
        idx.relkind,
        i.indisunique,
        i.indisvalid,
        i.indisready,
        i.indislive,
        pg_get_indexdef(i.indexrelid)
    ) AS detail
FROM pg_class AS tbl
JOIN pg_index AS i ON i.indrelid = tbl.oid
JOIN pg_class AS idx ON idx.oid = i.indexrelid
WHERE tbl.oid = to_regclass('public.ingest_rejections')
   OR tbl.oid IN (
        SELECT inheritance.inhrelid
        FROM pg_inherits AS inheritance
        WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
   )
ORDER BY tbl.relname, idx.relname;

-- 05 existing detail.delivery_sha256
SELECT
    '05_existing_delivery_sha256' AS check_id,
    CASE
        WHEN count(*) FILTER (WHERE detail ? 'delivery_sha256') = 0 THEN 'PASS'
        WHEN count(*) FILTER (
            WHERE detail ? 'delivery_sha256'
              AND (
                    jsonb_typeof(detail -> 'delivery_sha256') IS DISTINCT FROM 'string'
                    OR detail ->> 'delivery_sha256' !~ '^[0-9a-f]{64}$'
                  )
        ) > 0 THEN 'BLOCKER'
        ELSE 'WARNING'
    END AS severity,
    format(
        'rows_with_key=%s mqtt_with_key=%s non_mqtt_with_key=%s',
        count(*) FILTER (WHERE detail ? 'delivery_sha256'),
        count(*) FILTER (WHERE transport = 'mqtt' AND detail ? 'delivery_sha256'),
        count(*) FILTER (
            WHERE transport IS DISTINCT FROM 'mqtt' AND detail ? 'delivery_sha256'
        )
    ) AS detail
FROM public.ingest_rejections;

-- 05b stored hash values
SELECT
    '05b_delivery_sha256_values' AS check_id,
    CASE
        WHEN jsonb_typeof(detail -> 'delivery_sha256') = 'string'
         AND detail ->> 'delivery_sha256' ~ '^[0-9a-f]{64}$'
            THEN 'WARNING'
        ELSE 'BLOCKER'
    END AS severity,
    format(
        'id=%s partition_month=%s transport=%s reason=%s typeof=%s value=%s',
        id,
        partition_month,
        transport,
        reason,
        jsonb_typeof(detail -> 'delivery_sha256'),
        detail ->> 'delivery_sha256'
    ) AS detail
FROM public.ingest_rejections
WHERE detail ? 'delivery_sha256'
ORDER BY partition_month, id;

-- 06 invalid hashes
SELECT
    '06_invalid_delivery_sha256' AS check_id,
    CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'BLOCKER' END AS severity,
    format('invalid_rows=%s', count(*)) AS detail
FROM public.ingest_rejections
WHERE detail ? 'delivery_sha256'
  AND (
        jsonb_typeof(detail -> 'delivery_sha256') IS DISTINCT FROM 'string'
        OR detail ->> 'delivery_sha256' !~ '^[0-9a-f]{64}$'
      );

-- 07 duplicate hashes in the same partition
SELECT
    '07_duplicate_delivery_sha256' AS check_id,
    CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'BLOCKER' END AS severity,
    format('duplicate_groups=%s', count(*)) AS detail
FROM (
    SELECT partition_month, detail ->> 'delivery_sha256' AS delivery_sha256
    FROM public.ingest_rejections
    WHERE transport = 'mqtt'
      AND detail ? 'delivery_sha256'
    GROUP BY partition_month, detail ->> 'delivery_sha256'
    HAVING count(*) > 1
) AS duplicates;

-- 07b duplicate groups
SELECT
    '07b_duplicate_groups' AS check_id,
    'BLOCKER' AS severity,
    format(
        'partition_month=%s delivery_sha256=%s row_count=%s ids=%s',
        partition_month,
        detail ->> 'delivery_sha256',
        count(*),
        string_agg(id::text, ',' ORDER BY id)
    ) AS detail
FROM public.ingest_rejections
WHERE transport = 'mqtt'
  AND detail ? 'delivery_sha256'
GROUP BY partition_month, detail ->> 'delivery_sha256'
HAVING count(*) > 1
ORDER BY partition_month, detail ->> 'delivery_sha256';

-- 08 mqtt rows without hash
SELECT
    '08_mqtt_without_delivery_sha256' AS check_id,
    CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'WARNING' END AS severity,
    format('mqtt_rows_without_hash=%s', count(*)) AS detail
FROM public.ingest_rejections
WHERE transport = 'mqtt'
  AND (detail IS NULL OR NOT (detail ? 'delivery_sha256'));

-- 09 parent index -> child index on the matching child table
WITH parent_indexes AS (
    SELECT
        i.indexrelid,
        idx.relname AS parent_index,
        i.indisunique,
        i.indisvalid,
        i.indisready,
        i.indislive
    FROM pg_index AS i
    JOIN pg_class AS idx ON idx.oid = i.indexrelid
    WHERE i.indrelid = to_regclass('public.ingest_rejections')
),
children AS (
    SELECT child.oid, child.relname
    FROM pg_inherits AS inheritance
    JOIN pg_class AS child ON child.oid = inheritance.inhrelid
    WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
),
expected AS (
    SELECT
        parent_indexes.indexrelid AS parent_index_oid,
        parent_indexes.parent_index,
        parent_indexes.indisunique AS parent_unique,
        children.oid AS child_table_oid,
        children.relname AS child_table
    FROM parent_indexes
    CROSS JOIN children
),
matched AS (
    SELECT
        expected.*,
        child_idx.oid AS child_index_oid,
        child_idx.relname AS child_index,
        child_meta.indrelid AS child_index_table_oid,
        child_meta.indisunique AS child_unique,
        child_meta.indisvalid AS child_valid,
        child_meta.indisready AS child_ready,
        child_meta.indislive AS child_live
    FROM expected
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
        WHERE ci.indrelid = expected.child_table_oid
          AND index_inheritance.inhparent = expected.parent_index_oid
    ) AS child_meta ON true
    LEFT JOIN pg_class AS child_idx ON child_idx.oid = child_meta.indexrelid
)
SELECT
    '09_parent_child_index_links' AS check_id,
    CASE
        WHEN to_regclass('public.ingest_rejections') IS NULL THEN 'BLOCKER'
        WHEN NOT EXISTS (SELECT 1 FROM parent_indexes) THEN 'BLOCKER'
        WHEN NOT EXISTS (SELECT 1 FROM children) THEN 'BLOCKER'
        WHEN count(*) FILTER (
            WHERE matched.child_index_oid IS NULL
               OR matched.child_index_table_oid IS DISTINCT FROM matched.child_table_oid
               OR matched.child_unique IS DISTINCT FROM matched.parent_unique
               OR NOT matched.child_valid
               OR NOT matched.child_ready
               OR NOT matched.child_live
        ) > 0 THEN 'BLOCKER'
        WHEN EXISTS (
            SELECT 1
            FROM parent_indexes
            WHERE (
                SELECT count(*)
                FROM pg_inherits AS index_inheritance
                WHERE index_inheritance.inhparent = parent_indexes.indexrelid
            ) IS DISTINCT FROM (SELECT count(*) FROM children)
        ) THEN 'BLOCKER'
        ELSE 'PASS'
    END AS severity,
    format(
        'expected_links=%s missing_or_invalid=%s',
        count(*),
        count(*) FILTER (
            WHERE matched.child_index_oid IS NULL
               OR matched.child_index_table_oid IS DISTINCT FROM matched.child_table_oid
               OR matched.child_unique IS DISTINCT FROM matched.parent_unique
               OR NOT matched.child_valid
               OR NOT matched.child_ready
               OR NOT matched.child_live
        )
    ) AS detail
FROM matched;

-- 09b each expected link
WITH parent_indexes AS (
    SELECT i.indexrelid, idx.relname AS parent_index, i.indisunique
    FROM pg_index AS i
    JOIN pg_class AS idx ON idx.oid = i.indexrelid
    WHERE i.indrelid = to_regclass('public.ingest_rejections')
),
children AS (
    SELECT child.oid, child.relname
    FROM pg_inherits AS inheritance
    JOIN pg_class AS child ON child.oid = inheritance.inhrelid
    WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
)
SELECT
    '09b_index_link_detail' AS check_id,
    CASE
        WHEN child_meta.indexrelid IS NULL THEN 'BLOCKER'
        WHEN child_meta.indrelid IS DISTINCT FROM children.oid THEN 'BLOCKER'
        WHEN child_meta.indisunique IS DISTINCT FROM parent_indexes.indisunique THEN 'BLOCKER'
        WHEN NOT child_meta.indisvalid OR NOT child_meta.indisready OR NOT child_meta.indislive THEN 'BLOCKER'
        ELSE 'PASS'
    END AS severity,
    format(
        'parent_index=%s child_table=%s child_index=%s child_index_table=%s unique=%s valid=%s ready=%s live=%s',
        parent_indexes.parent_index,
        children.relname,
        coalesce(child_idx.relname, 'MISSING'),
        child_meta.indrelid::regclass,
        child_meta.indisunique,
        child_meta.indisvalid,
        child_meta.indisready,
        child_meta.indislive
    ) AS detail
FROM parent_indexes
CROSS JOIN children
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
    WHERE ci.indrelid = children.oid
      AND index_inheritance.inhparent = parent_indexes.indexrelid
) AS child_meta ON true
LEFT JOIN pg_class AS child_idx ON child_idx.oid = child_meta.indexrelid
ORDER BY parent_indexes.parent_index, children.relname;

-- 10 indisvalid / indisready / indislive
SELECT
    '10_index_validity' AS check_id,
    CASE
        WHEN count(*) FILTER (
            WHERE NOT i.indisvalid OR NOT i.indisready OR NOT i.indislive
        ) > 0 THEN 'BLOCKER'
        WHEN count(*) = 0 THEN 'BLOCKER'
        ELSE 'PASS'
    END AS severity,
    format(
        'indexes=%s invalid_or_not_ready_or_not_live=%s',
        count(*),
        count(*) FILTER (
            WHERE NOT i.indisvalid OR NOT i.indisready OR NOT i.indislive
        )
    ) AS detail
FROM pg_class AS tbl
JOIN pg_index AS i ON i.indrelid = tbl.oid
WHERE tbl.oid = to_regclass('public.ingest_rejections')
   OR tbl.oid IN (
        SELECT inheritance.inhrelid
        FROM pg_inherits AS inheritance
        WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
   );

-- 99 summary: BLOCKER if any blocker condition holds; otherwise WARNING or PASS
WITH current_month AS (
    SELECT date_trunc('month', (now() AT TIME ZONE 'UTC'))::date AS month_start
),
parent AS (
    SELECT
        c.oid,
        c.relkind,
        n.nspname,
        p.partstrat,
        pg_get_partkeydef(c.oid) AS partkey
    FROM pg_class AS c
    JOIN pg_namespace AS n ON n.oid = c.relnamespace
    LEFT JOIN pg_partitioned_table AS p ON p.partrelid = c.oid
    WHERE c.oid = to_regclass('public.ingest_rejections')
),
children AS (
    SELECT
        child.oid,
        child.relname,
        child.relkind,
        inheritance.inhdetachpending,
        pg_get_expr(child.relpartbound, child.oid) AS bound,
        substring(child.relname FROM '^ingest_rejections_p([0-9]{6})$') AS yyyymm
    FROM pg_inherits AS inheritance
    JOIN pg_class AS child ON child.oid = inheritance.inhrelid
    WHERE inheritance.inhparent = to_regclass('public.ingest_rejections')
),
parsed_children AS (
    SELECT
        children.*,
        CASE
            WHEN children.yyyymm ~ '^[0-9]{4}(0[1-9]|1[0-2])$'
                THEN to_date(children.yyyymm || '01', 'YYYYMMDD')
        END AS name_month,
        (regexp_match(
            children.bound,
            '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
        ))[1]::date AS bound_from,
        (regexp_match(
            children.bound,
            '^FOR VALUES FROM \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\) TO \(''([0-9]{4}-[0-9]{2}-[0-9]{2})''\)$'
        ))[2]::date AS bound_to
    FROM children
),
target_index AS (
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
    FROM pg_class AS idx
    JOIN pg_namespace AS nsp ON nsp.oid = idx.relnamespace
    LEFT JOIN pg_index AS i ON i.indexrelid = idx.oid
    LEFT JOIN pg_am AS am ON am.oid = idx.relam
    WHERE nsp.nspname = 'public'
      AND idx.relname = 'uq_ingest_rejections_mqtt_delivery_sha256'
),
parent_indexes AS (
    SELECT i.indexrelid, i.indisunique
    FROM pg_index AS i
    WHERE i.indrelid = to_regclass('public.ingest_rejections')
),
expected_links AS (
    SELECT
        parent_indexes.indexrelid AS parent_index_oid,
        parent_indexes.indisunique AS parent_unique,
        children.oid AS child_table_oid
    FROM parent_indexes
    CROSS JOIN children
),
matched_links AS (
    SELECT
        expected_links.*,
        child_meta.indexrelid AS child_index_oid,
        child_meta.indrelid AS child_index_table_oid,
        child_meta.indisunique AS child_unique,
        child_meta.indisvalid AS child_valid,
        child_meta.indisready AS child_ready,
        child_meta.indislive AS child_live
    FROM expected_links
    LEFT JOIN LATERAL (
        SELECT ci.indexrelid, ci.indrelid, ci.indisunique, ci.indisvalid, ci.indisready, ci.indislive
        FROM pg_index AS ci
        JOIN pg_inherits AS index_inheritance
          ON index_inheritance.inhrelid = ci.indexrelid
        WHERE ci.indrelid = expected_links.child_table_oid
          AND index_inheritance.inhparent = expected_links.parent_index_oid
    ) AS child_meta ON true
),
flags AS (
    SELECT
        (SELECT count(*) FROM parent) = 0
            OR EXISTS (
                SELECT 1 FROM parent
                WHERE nspname IS DISTINCT FROM 'public'
                   OR relkind IS DISTINCT FROM 'p'
                   OR partstrat IS DISTINCT FROM 'r'
                   OR partkey IS DISTINCT FROM 'RANGE (partition_month)'
            ) AS blocker_parent,
        (SELECT count(*) FROM parsed_children) = 0
            OR EXISTS (
                SELECT 1
                FROM parsed_children
                WHERE bound = 'DEFAULT'
                   OR relkind IS DISTINCT FROM 'r'
                   OR inhdetachpending
                   OR yyyymm IS NULL
                   OR name_month IS NULL
                   OR bound_from IS NULL
                   OR bound_to IS NULL
                   OR bound_from IS DISTINCT FROM name_month
                   OR bound_to IS DISTINCT FROM (name_month + interval '1 month')::date
            )
            OR (
                SELECT count(*)
                FROM parsed_children, current_month
                WHERE parsed_children.name_month = current_month.month_start
                  AND parsed_children.relname = 'ingest_rejections_p' || to_char(current_month.month_start, 'YYYYMM')
                  AND parsed_children.bound_from = current_month.month_start
                  AND parsed_children.bound_to = (current_month.month_start + interval '1 month')::date
            ) <> 1 AS blocker_partitions,
        EXISTS (
            SELECT 1 FROM parsed_children WHERE bound = 'DEFAULT'
        ) AS blocker_default,
        EXISTS (
            SELECT 1
            FROM public.ingest_rejections
            WHERE detail ? 'delivery_sha256'
              AND (
                    jsonb_typeof(detail -> 'delivery_sha256') IS DISTINCT FROM 'string'
                    OR detail ->> 'delivery_sha256' !~ '^[0-9a-f]{64}$'
                  )
        ) AS blocker_invalid_hash,
        EXISTS (
            SELECT 1
            FROM public.ingest_rejections
            WHERE transport = 'mqtt'
              AND detail ? 'delivery_sha256'
            GROUP BY partition_month, detail ->> 'delivery_sha256'
            HAVING count(*) > 1
        ) AS blocker_duplicate_hash,
        EXISTS (SELECT 1 FROM target_index)
            AND NOT EXISTS (
                SELECT 1
                FROM target_index
                WHERE relkind = 'I'
                  AND indrelid = to_regclass('public.ingest_rejections')
                  AND indisunique
                  AND indisvalid
                  AND indisready
                  AND indislive
                  AND amname = 'btree'
                  AND indnkeyatts = 2
                  AND indnatts = 2
                  AND indpred IS NOT NULL
                  AND key1 = 'partition_month'
                  AND key2_norm = 'detail->>''delivery_sha256'''
                  AND pred_norm IN (
                        'transport=''mqtt''anddetail?''delivery_sha256''',
                        'detail?''delivery_sha256''andtransport=''mqtt''',
                        'transport=''mqtt''andjsonb_existsdetail,''delivery_sha256''',
                        'jsonb_existsdetail,''delivery_sha256''andtransport=''mqtt'''
                  )
            ) AS blocker_target_index,
        (SELECT count(*) FROM parent_indexes) = 0
            OR EXISTS (
                SELECT 1
                FROM matched_links
                WHERE child_index_oid IS NULL
                   OR child_index_table_oid IS DISTINCT FROM child_table_oid
                   OR child_unique IS DISTINCT FROM parent_unique
                   OR NOT child_valid
                   OR NOT child_ready
                   OR NOT child_live
            )
            OR EXISTS (
                SELECT 1
                FROM parent_indexes
                WHERE (
                    SELECT count(*)
                    FROM pg_inherits AS index_inheritance
                    WHERE index_inheritance.inhparent = parent_indexes.indexrelid
                ) IS DISTINCT FROM (SELECT count(*) FROM children)
            ) AS blocker_child_indexes,
        EXISTS (
            SELECT 1
            FROM pg_class AS tbl
            JOIN pg_index AS i ON i.indrelid = tbl.oid
            WHERE (
                    tbl.oid = to_regclass('public.ingest_rejections')
                    OR tbl.oid IN (SELECT oid FROM children)
                  )
              AND (NOT i.indisvalid OR NOT i.indisready OR NOT i.indislive)
        )
            OR NOT EXISTS (
                SELECT 1
                FROM pg_class AS tbl
                JOIN pg_index AS i ON i.indrelid = tbl.oid
                WHERE tbl.oid = to_regclass('public.ingest_rejections')
            ) AS blocker_index_validity,
        EXISTS (
            SELECT 1
            FROM public.ingest_rejections
            WHERE detail ? 'delivery_sha256'
        ) AS warning_existing_hash,
        EXISTS (
            SELECT 1
            FROM public.ingest_rejections
            WHERE transport = 'mqtt'
              AND (detail IS NULL OR NOT (detail ? 'delivery_sha256'))
        ) AS warning_mqtt_without_hash,
        EXISTS (SELECT 1 FROM target_index) AS warning_target_index_present,
        (
            SELECT count(*)
            FROM parsed_children, current_month
            WHERE parsed_children.name_month = (current_month.month_start - interval '1 month')::date
        ) = 0 AS warning_missing_previous_month,
        EXISTS (
            SELECT 1
            FROM parsed_children, current_month
            WHERE parsed_children.name_month < (current_month.month_start - interval '24 months')::date
        ) AS warning_old_partitions
)
SELECT
    '99_preflight_summary' AS check_id,
    CASE
        WHEN blocker_parent
          OR blocker_partitions
          OR blocker_default
          OR blocker_invalid_hash
          OR blocker_duplicate_hash
          OR blocker_target_index
          OR blocker_child_indexes
          OR blocker_index_validity
            THEN 'BLOCKER'
        WHEN warning_existing_hash
          OR warning_mqtt_without_hash
          OR warning_target_index_present
          OR warning_missing_previous_month
          OR warning_old_partitions
            THEN 'WARNING'
        ELSE 'PASS'
    END AS severity,
    format(
        'parent=%s partitions=%s default=%s invalid_hash=%s duplicate_hash=%s target_index=%s child_indexes=%s validity=%s warn_hash=%s warn_mqtt=%s warn_index_present=%s warn_prev=%s warn_old=%s',
        blocker_parent,
        blocker_partitions,
        blocker_default,
        blocker_invalid_hash,
        blocker_duplicate_hash,
        blocker_target_index,
        blocker_child_indexes,
        blocker_index_validity,
        warning_existing_hash,
        warning_mqtt_without_hash,
        warning_target_index_present,
        warning_missing_previous_month,
        warning_old_partitions
    ) AS detail
FROM flags;
