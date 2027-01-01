"""Decode one stored raw telegram. Does not write readings or HCA rows.

The meter key is copied into a bytearray and that buffer is overwritten
after use. Immutable ``bytes`` and ``str`` copies, including the JSONL
line, cannot be reliably wiped. This module does not claim that every
copy of the key is erased.

``decode_raw_telegram`` is the production entry point. It loads the
production KEK only through ``load_kek()``. It must not pass a decrypted
AES key to an unverified program. Until a library-verified launch of the
pinned image exists, that production path refuses with
``decoder_unverified`` before AES envelope lookup and before decryption.
This module does not provide a general helper that accepts an arbitrary
AES key and an arbitrary decoder. Isolated tests live in the test tree
and are not a production API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sjv_decode.decoder import (
    DECLARED_DECODER_IMAGE,
    DECLARED_DECODER_VERSION,
    library_decoder_identity,
    production_decoder_is_verified,
)
from sjv_decode.errors import DecodeError
from sjv_decode.request import _build_decode_request, telegram_family
from sjv_decode.validate import interpret_decoder_output
from sjv_keys.lookup import MeterAesLookupError, lookup_meter_aes_key_enc
from sjv_keys.meter_key import MeterKeyError, decrypt_meter_key, load_kek

WORKER_ROLE = "sjv_worker"


@dataclass(frozen=True)
class DecodeResult:
    raw_telegram_id: int
    partition_month: date
    meter_id: int
    driver: str
    wmbus_id: str
    family: str
    declared_decoder_image: str
    declared_decoder_version: str
    verified_decoder_image: str | None
    verified_decoder_version: str | None
    decoder_identity_verified: bool
    payload: dict
    warning: str | None
    complete: bool
    eligible_for_storage: bool


def decode_raw_telegram(
    conn,
    raw_telegram_id,
    partition_month,
    decoder,
):
    """Look up, unwrap and decode one telegram for production use.

    The production KEK is loaded only by this library through ``load_kek()``.
    An unverified decoder is refused before envelope lookup and before
    unwrap. A real AES key is passed only to a library-verified decoder.
    Returning JSON is not proof that the pinned image ran.
    """
    _require_worker_role(conn)
    if not production_decoder_is_verified(decoder):
        raise DecodeError("decoder_unverified")
    telegram = _load_telegram(conn, raw_telegram_id, partition_month)
    meter = _load_meter(conn, telegram["meter_id"])
    family = telegram_family(meter["driver"])
    envelope = None
    meter_key = None
    jsonl_line = None
    try:
        try:
            envelope = lookup_meter_aes_key_enc(conn, raw_telegram_id, partition_month)
        except MeterAesLookupError as exc:
            raise DecodeError(exc.code) from None
        try:
            opened_kek = load_kek()
        except MeterKeyError as exc:
            raise DecodeError(exc.code) from None
        try:
            meter_key = bytearray(decrypt_meter_key(opened_kek, envelope["aes_key_enc"]))
        except MeterKeyError as exc:
            raise DecodeError(exc.code) from None
        if not production_decoder_is_verified(decoder):
            raise DecodeError("decoder_unverified")
        jsonl_line = _build_decode_request(
            telegram["telegram_hex"],
            meter_key,
            meter["driver"],
        )
        run = decoder.run(jsonl_line)
        payload, warning, complete = interpret_decoder_output(
            run.returncode,
            run.stdout,
            meter,
        )
        return assemble_decode_result(
            raw_telegram_id=raw_telegram_id,
            partition_month=partition_month,
            meter_id=telegram["meter_id"],
            meter=meter,
            family=family,
            decoder=decoder,
            payload=payload,
            warning=warning,
            complete=complete,
            production_authorized=True,
        )
    finally:
        wipe_meter_key(meter_key)
        jsonl_line = None
        envelope = None


def assemble_decode_result(
    *,
    raw_telegram_id,
    partition_month,
    meter_id,
    meter,
    family,
    decoder,
    payload,
    warning,
    complete,
    production_authorized,
):
    """Build a result from validated decoder output. Does not accept an AES key.

    ``production_authorized`` is decided by the caller path, not by decoder
    identity claims. Isolated tests must pass False.
    """
    identity = library_decoder_identity(decoder)
    verified = bool(identity.verified) and production_decoder_is_verified(decoder)
    if not verified:
        identity_verified = False
        verified_image = None
        verified_version = None
    else:
        identity_verified = True
        verified_image = identity.verified_image
        verified_version = identity.verified_version
    eligible = bool(production_authorized) and complete and identity_verified
    return DecodeResult(
        raw_telegram_id=raw_telegram_id,
        partition_month=partition_month,
        meter_id=meter_id,
        driver=meter["driver"],
        wmbus_id=meter["wmbus_id"],
        family=family,
        declared_decoder_image=DECLARED_DECODER_IMAGE,
        declared_decoder_version=DECLARED_DECODER_VERSION,
        verified_decoder_image=verified_image,
        verified_decoder_version=verified_version,
        decoder_identity_verified=identity_verified,
        payload=payload,
        warning=warning,
        complete=complete,
        eligible_for_storage=eligible,
    )


def wipe_meter_key(buf):
    if isinstance(buf, bytearray):
        for index in range(len(buf)):
            buf[index] = 0


def _require_worker_role(conn):
    try:
        row = conn.execute("SELECT current_user").fetchone()
    except Exception:
        raise DecodeError("permission_denied") from None
    if row is None or row[0] != WORKER_ROLE:
        raise DecodeError("permission_denied")


def _load_telegram(conn, raw_telegram_id, partition_month):
    if (
        isinstance(raw_telegram_id, bool)
        or not isinstance(raw_telegram_id, int)
        or raw_telegram_id <= 0
    ):
        raise DecodeError("telegram_not_found")
    if isinstance(partition_month, datetime) or not isinstance(partition_month, date):
        raise DecodeError("telegram_not_found")
    try:
        row = conn.execute(
            """
            SELECT meter_id, canonical_frame
              FROM public.raw_telegrams
             WHERE id = %s
               AND partition_month = %s
            """,
            (raw_telegram_id, partition_month),
        ).fetchone()
    except Exception:
        raise DecodeError("telegram_not_found") from None
    if row is None or row[0] is None or row[1] is None:
        raise DecodeError("telegram_not_found")
    frame = bytes(row[1])
    if not frame:
        raise DecodeError("invalid_telegram")
    return {"meter_id": int(row[0]), "telegram_hex": frame.hex()}


def _load_meter(conn, meter_id):
    try:
        row = conn.execute(
            """
            SELECT driver, wmbus_id, manufacturer_code, medium
              FROM public.meters
             WHERE id = %s
            """,
            (meter_id,),
        ).fetchone()
    except Exception:
        raise DecodeError("meter_not_found") from None
    if row is None:
        raise DecodeError("meter_not_found")
    driver = row[0]
    wmbus_id = row[1]
    if not isinstance(driver, str) or driver.strip() == "":
        raise DecodeError("invalid_driver")
    if not isinstance(wmbus_id, str) or wmbus_id.strip() == "":
        raise DecodeError("identity_mismatch")
    return {
        "driver": driver.strip(),
        "wmbus_id": wmbus_id.strip(),
        "manufacturer_code": row[2],
        "medium": row[3],
    }
