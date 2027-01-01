"""Select the encrypted meter AES envelope for one stored raw telegram.

This module does not decode telegrams and does not return plaintext.
The decode worker remains unimplemented. Capture time, uncertainty and
key validity are resolved inside ``sjv_meter_aes_key_for_raw_telegram``.
The caller supplies only the raw telegram identity.
D5 uses a separate allowlisted function and must not call the general
worker lookup.
"""

from __future__ import annotations

from datetime import date, datetime

import psycopg


class MeterAesLookupError(Exception):
    """Lookup failure that never includes key material."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def lookup_meter_aes_key_enc(conn, raw_telegram_id, partition_month):
    """Return the wrapped envelope for one stored raw telegram.

    The worker must not pass capture time, ``time_source`` or
    ``time_uncertainty_ms``. The database function loads those values
    from the unique founding accepted receipt and then selects the
    documented key version.
    """
    if (
        isinstance(raw_telegram_id, bool)
        or not isinstance(raw_telegram_id, int)
        or raw_telegram_id <= 0
    ):
        raise MeterAesLookupError("telegram_not_found")
    if isinstance(partition_month, datetime) or not isinstance(partition_month, date):
        raise MeterAesLookupError("telegram_not_found")
    try:
        row = conn.execute(
            """
            SELECT key_id, aes_key_enc, valid_from, valid_to
              FROM public.sjv_meter_aes_key_for_raw_telegram(%s, %s)
            """,
            (raw_telegram_id, partition_month),
        ).fetchone()
    except psycopg.Error as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        message = str(exc)
        if sqlstate == "42501":
            raise MeterAesLookupError("permission_denied") from None
        if "undocumented" in message:
            raise MeterAesLookupError("undocumented_validity") from None
        if "validity is ambiguous" in message:
            raise MeterAesLookupError("ambiguous_validity") from None
        if "telegram not found" in message:
            raise MeterAesLookupError("telegram_not_found") from None
        if "meter id is required" in message:
            raise MeterAesLookupError("meter_not_found") from None
        if sqlstate in ("P0002", "02000") or "no key covers" in message:
            raise MeterAesLookupError("aes_key_not_found") from None
        if (
            sqlstate == "23514"
            or "trusted capture time" in message
            or "time uncertainty" in message
            or "uncertainty interval" in message
            or "founding accepted receipt" in message
            or "receipt time does not match" in message
        ):
            raise MeterAesLookupError("untrusted_capture_time") from None
        raise MeterAesLookupError("lookup_failed") from None
    if row is None:
        raise MeterAesLookupError("aes_key_not_found")
    return {
        "key_id": row[0],
        "aes_key_enc": bytes(row[1]),
        "valid_from": row[2],
        "valid_to": row[3],
    }


def lookup_decode_d5_meter_aes_key_enc(conn, raw_telegram_id, partition_month):
    """Return the wrapped envelope for one allowlisted D5 telegram.

    The D5 role must not call ``sjv_meter_aes_key_for_raw_telegram``.
    Identity, allowlist and partition checks happen inside the D5
    SECURITY DEFINER function before the envelope is returned.
    """
    if (
        isinstance(raw_telegram_id, bool)
        or not isinstance(raw_telegram_id, int)
        or raw_telegram_id <= 0
    ):
        raise MeterAesLookupError("telegram_not_found")
    if isinstance(partition_month, datetime) or not isinstance(partition_month, date):
        raise MeterAesLookupError("telegram_not_found")
    try:
        row = conn.execute(
            """
            SELECT key_id, aes_key_enc, valid_from, valid_to
              FROM public.sjv_decode_d5_aes_key_for_raw_telegram(%s, %s)
            """,
            (raw_telegram_id, partition_month),
        ).fetchone()
    except psycopg.Error as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        message = str(exc)
        if sqlstate == "42501":
            raise MeterAesLookupError("permission_denied") from None
        if "undocumented" in message:
            raise MeterAesLookupError("undocumented_validity") from None
        if "validity is ambiguous" in message:
            raise MeterAesLookupError("ambiguous_validity") from None
        if "not allowlisted" in message or "telegram not found" in message:
            raise MeterAesLookupError("telegram_not_found") from None
        if (
            "identity mismatch" in message
            or "access number mismatch" in message
            or "partition mismatch" in message
        ):
            raise MeterAesLookupError("identity_mismatch") from None
        if "meter id is required" in message:
            raise MeterAesLookupError("meter_not_found") from None
        if sqlstate in ("P0002", "02000") or "no key covers" in message:
            raise MeterAesLookupError("aes_key_not_found") from None
        if (
            sqlstate == "23514"
            or "trusted capture time" in message
            or "time uncertainty" in message
            or "uncertainty interval" in message
            or "founding accepted receipt" in message
            or "receipt time does not match" in message
            or "read-only transaction" in message
        ):
            raise MeterAesLookupError("untrusted_capture_time") from None
        raise MeterAesLookupError("lookup_failed") from None
    if row is None:
        raise MeterAesLookupError("aes_key_not_found")
    return {
        "key_id": row[0],
        "aes_key_enc": bytes(row[1]),
        "valid_from": row[2],
        "valid_to": row[3],
    }
