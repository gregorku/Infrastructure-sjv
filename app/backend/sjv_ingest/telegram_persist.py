"""Persist one CRC-valid telegram and enqueue decode work inside TX2.

Unknown meters never reach this writer: R7 rejects them before TX1, and TX2
re-checks the allowlist. Original frame bytes stay on ``ingest_receipts``;
``raw_telegrams`` stores the canonical frame. Daily keepers keep both.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import psycopg

from sjv_ingest.capture_time import (
    MAX_MESSAGE_AGE,
    TRUSTED_SOURCES,
    estimate_capture_time,
    window_covers_uncertainty,
)
from sjv_ingest.meter_ingress_filter import (
    INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2,
    IngressFailClosedError,
    gate_frame_before_ingest,
)
from sjv_ingest.wmbus_crc import verify_wmbus_crc
from sjv_ingest.wmbus_dll import extract_wmbus_dll_identity
from sjv_ingest.wmbus_frame import NORMALIZER_VERSION, canonicalize_crc_valid_frame

DEFAULT_DEDUP_WINDOW = timedelta(minutes=10)


@dataclass(frozen=True)
class TelegramPersistResult:
    receipt_status: str
    raw_telegram_id: int | None = None
    raw_partition_month: object | None = None
    captured_at_est: object | None = None
    time_source: str | None = None
    time_uncertainty_ms: int | None = None
    time_flags: tuple[str, ...] = ()
    dedup_candidates: tuple[tuple[int, object], ...] = field(default_factory=tuple)


def persist_evaluated_telegram(
    conn, envelope, item, *, persist: bool = True
) -> TelegramPersistResult | None:
    """Run R7/CRC/raw/queue for one structurally valid ``raw_wmbus`` item.

    Returns ``None`` when the item is not a radio telegram with a readable
    DLL identity. Production ESP frames always carry that identity; short
    library fixtures without it keep the previous structural receipt status
    and never create raw rows.

    ``persist=False`` only classifies R7/CRC/time and does not write raw rows.
    """

    if item.message_kind != "raw_wmbus":
        return None
    frame = None if item.frame is None else item.frame.original
    identity = extract_wmbus_dll_identity(frame)
    if identity is None:
        return None

    verdict = gate_frame_before_ingest(conn, frame, locked=True)
    if not verdict.allowed or verdict.meter_id is None:
        return TelegramPersistResult(receipt_status="unknown_meter")

    crc = verify_wmbus_crc(
        frame,
        frame_format=None if item.frame is None else item.frame.frame_format,
        crc_included=None if item.frame is None else item.frame.crc_included,
    )
    if not crc.ok_for_raw_telegram:
        return TelegramPersistResult(receipt_status="crc_error")

    meter = _load_meter(conn, verdict.meter_id)
    canonical = canonicalize_crc_valid_frame(
        frame,
        frame_format=item.frame.frame_format,
        crc_included=item.frame.crc_included,
        meter_key=meter["meter_key"],
    )
    if canonical is None:
        return TelegramPersistResult(receipt_status="crc_error")

    capture = estimate_capture_time(conn, envelope, item)
    received = envelope.server_received_at
    if capture.captured_at_est - received > timedelta(minutes=5):
        return TelegramPersistResult(
            receipt_status="invalid",
            captured_at_est=capture.captured_at_est,
            time_source=capture.time_source,
            time_uncertainty_ms=capture.time_uncertainty_ms,
            time_flags=capture.time_flags,
        )
    if received - capture.captured_at_est > MAX_MESSAGE_AGE:
        return TelegramPersistResult(
            receipt_status="too_old",
            captured_at_est=capture.captured_at_est,
            time_source=capture.time_source,
            time_uncertainty_ms=capture.time_uncertainty_ms,
            time_flags=capture.time_flags,
        )

    if not persist:
        return TelegramPersistResult(
            receipt_status="accepted",
            captured_at_est=capture.captured_at_est,
            time_source=capture.time_source,
            time_uncertainty_ms=capture.time_uncertainty_ms,
            time_flags=capture.time_flags,
        )

    window = meter["dedup_window"] or DEFAULT_DEDUP_WINDOW
    trusted = (
        capture.trusted_for_dedup
        and capture.time_source in TRUSTED_SOURCES
        and window_covers_uncertainty(window, capture.time_uncertainty_ms)
    )
    if not trusted:
        stored = _store_untrusted(
            conn,
            envelope,
            item,
            meter,
            canonical,
            capture,
        )
        return stored

    return _store_trusted(
        conn,
        envelope,
        item,
        meter,
        canonical,
        capture,
        window,
    )


def attach_duplicate_delivery_raw(conn, original_receipt_id, original_receipt_month):
    row = conn.execute(
        """
        SELECT raw_telegram_id, raw_partition_month, captured_at_est,
               time_source, time_uncertainty_ms, time_flags
        FROM ingest_receipts
        WHERE id = %s AND partition_month = %s
        """,
        (original_receipt_id, original_receipt_month),
    ).fetchone()
    if row is None:
        raise LookupError("original receipt for duplicate delivery was not found")
    return row


def apply_receipt_telegram_fields(
    conn,
    receipt_id,
    receipt_month,
    result: TelegramPersistResult,
):
    updated = conn.execute(
        """
        UPDATE ingest_receipts
        SET status = %(status)s,
            raw_telegram_id = %(raw_telegram_id)s,
            raw_partition_month = %(raw_partition_month)s,
            captured_at_est = %(captured_at_est)s,
            time_source = %(time_source)s,
            time_uncertainty_ms = %(time_uncertainty_ms)s,
            time_flags = %(time_flags)s
        WHERE id = %(receipt_id)s
          AND partition_month = %(receipt_month)s
        """,
        {
            "status": result.receipt_status,
            "raw_telegram_id": result.raw_telegram_id,
            "raw_partition_month": result.raw_partition_month,
            "captured_at_est": result.captured_at_est,
            "time_source": result.time_source,
            "time_uncertainty_ms": result.time_uncertainty_ms,
            "time_flags": list(result.time_flags) if result.time_flags else None,
            "receipt_id": receipt_id,
            "receipt_month": receipt_month,
        },
    )
    if updated.rowcount != 1:
        raise RuntimeError("ingest_receipts telegram update affected unexpected row count")


def _load_meter(conn, meter_id: int) -> dict:
    row = conn.execute(
        """
        SELECT id, meter_key, dedup_window
        FROM meters
        WHERE id = %s
        """,
        (meter_id,),
    ).fetchone()
    if row is None:
        raise IngressFailClosedError(
            "meter row disappeared during TX2",
            reason_code=INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2,
        )
    return {"id": row[0], "meter_key": row[1], "dedup_window": row[2]}


def _store_trusted(conn, envelope, item, meter, canonical, capture, window):
    half = window / 2
    matches = conn.execute(
        """
        SELECT
            raw_telegram_id,
            raw_partition_month,
            anchor_at,
            dedup_window && tstzrange(
                %s::timestamptz - %s::interval,
                %s::timestamptz + %s::interval,
                '[]'
            ) AS overlaps
        FROM telegram_dedup_keys
        WHERE meter_key = %s
          AND access_number = %s
          AND frame_hash = %s
          AND created_at >= (%s::timestamptz - interval '60 days')
        """,
        (
            capture.captured_at_est,
            half,
            capture.captured_at_est,
            half,
            canonical.meter_key,
            canonical.access_number,
            canonical.frame_hash,
            envelope.server_received_at,
        ),
    ).fetchall()
    overlapping = [row for row in matches if row[3]]
    if matches and not overlapping:
        raw_id, raw_month = _insert_raw_telegram(
            conn,
            meter,
            canonical,
            capture,
            decode_status="suspect_replay",
            partition_from="anchor",
            envelope=envelope,
            device_id=envelope.device_id,
        )
        return TelegramPersistResult(
            receipt_status="suspect_replay",
            raw_telegram_id=raw_id,
            raw_partition_month=raw_month,
            captured_at_est=capture.captured_at_est,
            time_source=capture.time_source,
            time_uncertainty_ms=capture.time_uncertainty_ms,
            time_flags=capture.time_flags,
        )

    window_range_sql = "tstzrange(%s::timestamptz - %s::interval, %s::timestamptz + %s::interval, '[]')"
    try:
        with conn.transaction():
            raw_id, raw_month = _insert_raw_telegram(
                conn,
                meter,
                canonical,
                capture,
                decode_status="pending",
                partition_from="anchor",
                envelope=envelope,
                device_id=envelope.device_id,
            )
            conn.execute(
                f"""
                INSERT INTO telegram_dedup_keys (
                    meter_key, access_number, frame_hash, anchor_at, dedup_window,
                    raw_telegram_id, raw_partition_month
                ) VALUES (
                    %s, %s, %s, %s, {window_range_sql}, %s, %s
                )
                """,
                (
                    canonical.meter_key,
                    canonical.access_number,
                    canonical.frame_hash,
                    capture.captured_at_est,
                    capture.captured_at_est,
                    half,
                    capture.captured_at_est,
                    half,
                    raw_id,
                    raw_month,
                ),
            )
    except psycopg.Error as exc:
        if exc.sqlstate != "23P01":
            raise
        return _attach_window_duplicate(
            conn, envelope, canonical, capture, window
        )

    conn.execute(
        "INSERT INTO decode_queue (raw_telegram_id, raw_partition_month) VALUES (%s, %s)",
        (raw_id, raw_month),
    )
    _upsert_daily_keeper(conn, meter["id"], canonical, capture, raw_id, raw_month, envelope)
    return TelegramPersistResult(
        receipt_status="accepted",
        raw_telegram_id=raw_id,
        raw_partition_month=raw_month,
        captured_at_est=capture.captured_at_est,
        time_source=capture.time_source,
        time_uncertainty_ms=capture.time_uncertainty_ms,
        time_flags=capture.time_flags,
    )


def _attach_window_duplicate(conn, envelope, canonical, capture, window):
    half = window / 2
    rows = conn.execute(
        """
        SELECT raw_telegram_id, raw_partition_month, anchor_at
        FROM telegram_dedup_keys
        WHERE meter_key = %s
          AND access_number = %s
          AND frame_hash = %s
          AND dedup_window && tstzrange(
                %s::timestamptz - %s::interval,
                %s::timestamptz + %s::interval,
                '[]'
              )
        """,
        (
            canonical.meter_key,
            canonical.access_number,
            canonical.frame_hash,
            capture.captured_at_est,
            half,
            capture.captured_at_est,
            half,
        ),
    ).fetchall()
    if not rows:
        raise RuntimeError("dedup exclusion conflict without overlapping key")
    chosen = min(
        rows,
        key=lambda row: abs((row[2] - capture.captured_at_est).total_seconds()),
    )
    raw_id, raw_month, _anchor = chosen
    locked = conn.execute(
        """
        SELECT id, partition_month, receipt_count, capture_device_ids, decode_status
        FROM raw_telegrams
        WHERE id = %s AND partition_month = %s
        FOR UPDATE
        """,
        (raw_id, raw_month),
    ).fetchone()
    if locked is None:
        raise LookupError("dedup target telegram was not found")
    device_ids = list(locked[3] or [])
    if envelope.device_id is not None and envelope.device_id not in device_ids:
        device_ids.append(envelope.device_id)
    conn.execute(
        """
        UPDATE raw_telegrams
        SET receipt_count = COALESCE(receipt_count, 1) + 1,
            capture_device_ids = %s
        WHERE id = %s AND partition_month = %s
        """,
        (device_ids, raw_id, raw_month),
    )
    if locked[4] == "pending":
        _enqueue_pending(conn, raw_id, raw_month)
    telegram = conn.execute(
        """
        SELECT meter_id, capture_device_ids, partition_month
        FROM raw_telegrams
        WHERE id = %s AND partition_month = %s
        """,
        (raw_id, raw_month),
    ).fetchone()
    _upsert_daily_keeper(
        conn,
        telegram[0],
        canonical,
        capture,
        raw_id,
        raw_month,
        envelope,
        capture_device_ids=telegram[1],
    )
    return TelegramPersistResult(
        receipt_status="duplicate",
        raw_telegram_id=raw_id,
        raw_partition_month=raw_month,
        captured_at_est=capture.captured_at_est,
        time_source=capture.time_source,
        time_uncertainty_ms=capture.time_uncertainty_ms,
        time_flags=capture.time_flags,
    )


def _store_untrusted(conn, envelope, item, meter, canonical, capture):
    candidates = conn.execute(
        """
        SELECT raw_telegram_id, raw_partition_month
        FROM telegram_dedup_keys
        WHERE meter_key = %s
          AND access_number = %s
          AND frame_hash = %s
          AND created_at >= (%s::timestamptz - interval '60 days')
        """,
        (
            canonical.meter_key,
            canonical.access_number,
            canonical.frame_hash,
            envelope.server_received_at,
        ),
    ).fetchall()
    decode_status = "ambiguous" if candidates else "needs_review"
    receipt_status = "probable_duplicate" if candidates else "needs_review"
    raw_id, raw_month = _insert_raw_telegram(
        conn,
        meter,
        canonical,
        capture,
        decode_status=decode_status,
        partition_from="received",
        envelope=envelope,
        device_id=envelope.device_id,
    )
    return TelegramPersistResult(
        receipt_status=receipt_status,
        raw_telegram_id=raw_id,
        raw_partition_month=raw_month,
        captured_at_est=capture.captured_at_est,
        time_source=capture.time_source,
        time_uncertainty_ms=capture.time_uncertainty_ms,
        time_flags=capture.time_flags,
        dedup_candidates=tuple((row[0], row[1]) for row in candidates),
    )


def _insert_raw_telegram(
    conn,
    meter,
    canonical,
    capture,
    *,
    decode_status,
    partition_from,
    envelope,
    device_id,
):
    anchor = (
        capture.captured_at_est
        if partition_from == "anchor" and capture.time_source != "server_only"
        else envelope.server_received_at
    )
    month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (anchor,),
    ).fetchone()[0]
    conn.execute(
        "SELECT sjv_ensure_raw_telegram_partition(%s)",
        (month,),
    )
    device_ids = [device_id] if device_id is not None else None
    row = conn.execute(
        """
        INSERT INTO raw_telegrams (
            partition_month, meter_key, meter_id, access_number, ci_field,
            canonical_frame, frame_hash, normalizer_version, anchor_at,
            time_source, first_server_received_at, receipt_count,
            capture_device_ids, decode_status
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, 1,
            %s, %s
        )
        RETURNING id, partition_month
        """,
        (
            month,
            canonical.meter_key,
            meter["id"],
            canonical.access_number,
            canonical.ci_field,
            canonical.canonical_frame,
            canonical.frame_hash,
            NORMALIZER_VERSION,
            anchor,
            capture.time_source,
            envelope.server_received_at,
            device_ids,
            decode_status,
        ),
    ).fetchone()
    return row[0], row[1]


def _upsert_daily_keeper(
    conn,
    meter_id,
    canonical,
    capture,
    raw_id,
    raw_month,
    envelope,
    capture_device_ids=None,
):
    if capture.time_source not in TRUSTED_SOURCES:
        return
    capture_month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (capture.captured_at_est,),
    ).fetchone()[0]
    if capture_month != raw_month:
        return
    if capture_device_ids is None:
        device_ids = [envelope.device_id] if envelope.device_id is not None else None
    else:
        device_ids = list(capture_device_ids)
    conn.execute(
        """
        SELECT sjv_raw_telegram_daily_upsert(
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        """,
        (
            meter_id,
            canonical.original_frame,
            canonical.frame_format,
            True,
            canonical.canonical_frame,
            canonical.frame_hash,
            canonical.access_number,
            capture.time_source,
            capture.captured_at_est,
            envelope.server_received_at,
            raw_id,
            raw_month,
            device_ids,
        ),
    )


def _enqueue_pending(conn, raw_id, raw_month):
    try:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO decode_queue (raw_telegram_id, raw_partition_month)
                VALUES (%s, %s)
                """,
                (raw_id, raw_month),
            )
    except psycopg.Error as exc:
        if exc.sqlstate != "23505":
            raise


def insert_dedup_candidates(conn, receipt_id, receipt_month, candidates):
    for raw_id, raw_month in candidates:
        conn.execute(
            """
            INSERT INTO ingest_dedup_candidates (
                receipt_id, receipt_partition_month,
                candidate_raw_telegram_id, candidate_partition_month
            ) VALUES (%s, %s, %s, %s)
            """,
            (receipt_id, receipt_month, raw_id, raw_month),
        )
