"""Decode one stored raw telegram. Does not write readings or HCA rows.

The meter key is copied into a bytearray and that buffer is overwritten
after use. Immutable ``bytes`` and ``str`` copies, including the JSONL
line, cannot be reliably wiped. This module does not claim that every
copy of the key is erased.

``decode_raw_telegram`` is the production entry point. It creates the
launcher client itself, loads the production pin and KEK, and must not
pass a decrypted AES key to an unverified program. Preflight of the
launcher and of the image it actually verified happens before AES
envelope lookup, before KEK load and before JSONL construction. JSONL
construction that includes an AES key is an internal detail of this
library.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sjv_decode.decoder import (
    DECLARED_DECODER_IMAGE,
    DECLARED_DECODER_VERSION,
    library_decoder_identity,
)
from sjv_decode.errors import DecodeError
from sjv_decode.launcher_client import (
    ProductionLauncherClient,
    VerifiedLauncherImage,
    require_verified_launcher_image,
)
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


def decode_raw_telegram(conn, raw_telegram_id, partition_month):
    """Look up, unwrap and decode one telegram for production use.

    The library creates the production launcher client. The production
    KEK is loaded only through ``load_kek()``. A failed preflight refuses
    before envelope lookup, before KEK load and before unwrap.
    """
    _require_worker_role(conn)
    client = ProductionLauncherClient()
    try:
        verified = require_verified_launcher_image(client.verify_ready())
    except DecodeError:
        raise DecodeError("decoder_unverified") from None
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
        jsonl_line = _build_decode_request(
            telegram["telegram_hex"],
            meter_key,
            meter["driver"],
        )
        returncode, stdout, decoded_image = client.decode(jsonl_line, verified)
        verified = require_verified_launcher_image(decoded_image)
        payload, warning, complete = interpret_decoder_output(
            returncode,
            stdout,
            meter,
        )
        return _assemble_production_result(
            raw_telegram_id=raw_telegram_id,
            partition_month=partition_month,
            meter_id=telegram["meter_id"],
            meter=meter,
            family=family,
            payload=payload,
            warning=warning,
            complete=complete,
            verified_image=verified,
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
):
    """Build an unverified result from validated decoder output.

    This helper cannot mark decoder identity as verified. Isolated tests
    use it. A verified production result is assembled only from a sealed
    identity returned by the production launcher client.
    """
    del decoder
    identity = library_decoder_identity(None)
    del identity
    return DecodeResult(
        raw_telegram_id=raw_telegram_id,
        partition_month=partition_month,
        meter_id=meter_id,
        driver=meter["driver"],
        wmbus_id=meter["wmbus_id"],
        family=family,
        declared_decoder_image=DECLARED_DECODER_IMAGE,
        declared_decoder_version=DECLARED_DECODER_VERSION,
        verified_decoder_image=None,
        verified_decoder_version=None,
        decoder_identity_verified=False,
        payload=payload,
        warning=warning,
        complete=complete,
        eligible_for_storage=False,
    )


def _assemble_production_result(
    *,
    raw_telegram_id,
    partition_month,
    meter_id,
    meter,
    family,
    payload,
    warning,
    complete,
    verified_image,
):
    verified = require_verified_launcher_image(verified_image)
    identity_verified = type(verified) is VerifiedLauncherImage
    eligible = bool(identity_verified) and bool(complete)
    return DecodeResult(
        raw_telegram_id=raw_telegram_id,
        partition_month=partition_month,
        meter_id=meter_id,
        driver=meter["driver"],
        wmbus_id=meter["wmbus_id"],
        family=family,
        declared_decoder_image=DECLARED_DECODER_IMAGE,
        declared_decoder_version=DECLARED_DECODER_VERSION,
        verified_decoder_image=verified.image_id if identity_verified else None,
        verified_decoder_version=None,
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
