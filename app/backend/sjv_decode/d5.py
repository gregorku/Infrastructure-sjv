"""Offline D5 validation of the two Sontex telegrams.

This module is not the production decode API. It opens the D5 database
role, the offline launcher client and ``load_d5_kek()``. It does not write
raw telegrams, the decode queue, readings or HCA history. Telegram bytes
and AES keys stay in memory and are never logged. The KEK is read only
from the systemd credential ``app-kek``.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from sjv_decode.decode import wipe_meter_key
from sjv_decode.errors import DecodeError
from sjv_decode.offline_client import (
    OfflineLauncherClient,
    require_verified_offline_image,
)
from sjv_decode.request import SONTEX_DRIVER, _build_decode_request, telegram_family
from sjv_decode.validate import interpret_decoder_output
from sjv_ingest.wmbus_frame import access_number_from_canonical_frame
from sjv_keys.lookup import MeterAesLookupError, lookup_decode_d5_meter_aes_key_enc
from sjv_keys.meter_key import MeterKeyError, decrypt_meter_key, load_d5_kek

D5_ROLE = "sjv_decode_d5"
D5_METER_ID = 75
D5_WMBUS_ID = "21771942"
D5_DRIVER = SONTEX_DRIVER
D5_FRAME_LENGTH = 191
FORBIDDEN_LOGINS = frozenset(
    {
        "sjv_bootstrap",
        "sjv_owner",
        "sjv_collector",
        "sjv_worker",
        "sjv_maintenance",
        "sjv_readonly",
        "sjv_provision",
        "sjv_api",
        "postgres",
        "pgbackrest",
    }
)
HISTORY_HCA_FIELDS = tuple(f"history_{index:02d}_hca" for index in range(1, 18))
REQUIRED_SONTEX_FIELDS = (
    "current_consumption_hca",
    "consumption_at_set_date_hca",
    "base_hca",
    *HISTORY_HCA_FIELDS,
)
PARTIAL_DECODE_MARKERS = (
    "partially decoded",
    "78 of 101",
)
D5_DIAGNOSTIC_PHASES = frozenset(
    (
        "database_url_load",
        "database_connect",
        "database_read_only",
        "database_role_check",
        "offline_launcher_preflight",
        "telegram_3082_load",
        "telegram_3082_aes_lookup",
        "telegram_3082_kek_load",
        "telegram_3082_key_decrypt",
        "telegram_3082_decode",
        "telegram_3082_result_validation",
        "telegram_7447_load",
        "telegram_7447_aes_lookup",
        "telegram_7447_kek_load",
        "telegram_7447_key_decrypt",
        "telegram_7447_decode",
        "telegram_7447_result_validation",
        "result_serialization",
    )
)
_D5_PHASE = "database_url_load"
# HCA comparison values come from the documented sample comparison of
# meter 21771942, not from a live re-decode in this source tree:
# docs/wmbusmeters-sontex.md "Ověřené chování na skutečných telegramových
# vzorcích", docs/architecture-decode-launcher.md section 8, and
# wmbusmeters/tests/sontex868-regression.md. Telegram bytes stay out of Git.
# Access numbers 13 and 22 are D5 target identifiers for IDs 3082 and 7447.
# They are read from the allowlisted canonical_frame by the existing ingest
# parser. D5 has no SELECT on raw_telegrams or meters.
TELEGRAM_SPECS = (
    {
        "raw_telegram_id": 3082,
        "year": 2026,
        "access_number": 13,
        "expected": {
            "current_consumption_hca": 221,
            "consumption_at_set_date_hca": 176,
            "base_hca": 106,
            "history_17_hca": 188,
        },
    },
    {
        "raw_telegram_id": 7447,
        "year": 2027,
        "access_number": 22,
        "expected": {
            "current_consumption_hca": 0,
            "consumption_at_set_date_hca": 221,
            "base_hca": 106,
            "history_17_hca": 221,
        },
    },
)


@dataclass(frozen=True)
class D5TelegramResult:
    raw_telegram_id: int
    partition_month: date
    meter_id: int
    access_number: int
    driver: str
    wmbus_id: str
    verified_image_id: str
    payload: dict
    expected: dict
    warning: str | None
    complete: bool
    eligible_for_storage: bool


def _set_d5_phase(phase):
    global _D5_PHASE
    if phase in D5_DIAGNOSTIC_PHASES:
        _D5_PHASE = phase


def current_d5_phase():
    if _D5_PHASE in D5_DIAGNOSTIC_PHASES:
        return _D5_PHASE
    return "database_url_load"


def _telegram_phase(raw_telegram_id, suffix):
    return f"telegram_{raw_telegram_id}_{suffix}"


def validate_offline_sontex_telegrams(conn):
    """Validate telegrams 3082 and 7447 without writing production state.

    Full offline preflight happens before AES lookup, before KEK load and
    before JSONL construction. The two results stay separate.
    """
    _set_d5_phase("database_read_only")
    _require_read_only(conn)
    _set_d5_phase("database_role_check")
    _require_d5_role(conn)
    _set_d5_phase("offline_launcher_preflight")
    client = OfflineLauncherClient()
    try:
        verified = require_verified_offline_image(client.verify_ready())
    except DecodeError:
        raise
    results = []
    for spec in TELEGRAM_SPECS:
        results.append(_validate_one_telegram(conn, client, verified, spec))
    if len(results) != 2:
        raise DecodeError("invalid_request")
    if results[0].raw_telegram_id == results[1].raw_telegram_id:
        raise DecodeError("invalid_request")
    return tuple(results)


def public_result(result):
    """Return a diagnostic object without telegram bytes or key material."""
    values = {}
    for field in REQUIRED_SONTEX_FIELDS:
        if field in result.payload:
            values[field] = result.payload[field]
    return {
        "raw_telegram_id": result.raw_telegram_id,
        "partition_month": result.partition_month.isoformat(),
        "meter_id": result.meter_id,
        "access_number": result.access_number,
        "driver": result.driver,
        "wmbus_id": result.wmbus_id,
        "verified_image_id": result.verified_image_id,
        "warning": result.warning,
        "complete": result.complete,
        "eligible_for_storage": False,
        "values": values,
        "expected": dict(result.expected),
    }


def _validate_one_telegram(conn, client, verified, spec):
    raw_telegram_id = spec["raw_telegram_id"]
    _set_d5_phase(_telegram_phase(raw_telegram_id, "load"))
    telegram = _load_d5_telegram(
        conn, raw_telegram_id, spec["year"], spec["access_number"]
    )
    meter = {
        "driver": telegram["driver"],
        "wmbus_id": telegram["wmbus_id"],
        "manufacturer_code": telegram["manufacturer_code"],
        "medium": telegram["medium"],
    }
    telegram_family(meter["driver"])
    envelope = None
    meter_key = None
    jsonl_line = None
    try:
        _set_d5_phase(_telegram_phase(raw_telegram_id, "aes_lookup"))
        try:
            envelope = lookup_decode_d5_meter_aes_key_enc(
                conn, raw_telegram_id, telegram["partition_month"]
            )
        except MeterAesLookupError as exc:
            raise DecodeError(exc.code) from None
        _set_d5_phase(_telegram_phase(raw_telegram_id, "kek_load"))
        try:
            opened_kek = load_d5_kek()
        except MeterKeyError as exc:
            raise DecodeError(exc.code) from None
        _set_d5_phase(_telegram_phase(raw_telegram_id, "key_decrypt"))
        try:
            meter_key = bytearray(decrypt_meter_key(opened_kek, envelope["aes_key_enc"]))
        except MeterKeyError as exc:
            raise DecodeError(exc.code) from None
        _set_d5_phase(_telegram_phase(raw_telegram_id, "decode"))
        jsonl_line = _build_decode_request(
            telegram["telegram_hex"],
            meter_key,
            meter["driver"],
        )
        returncode, stdout, decoded_image = client.decode(jsonl_line, verified)
        _set_d5_phase(_telegram_phase(raw_telegram_id, "result_validation"))
        decoded_image = require_verified_offline_image(decoded_image)
        payload, warning, complete = interpret_decoder_output(
            returncode,
            stdout,
            meter,
        )
        _require_complete_sontex(payload, warning, complete, stdout, spec["expected"])
        return D5TelegramResult(
            raw_telegram_id=raw_telegram_id,
            partition_month=telegram["partition_month"],
            meter_id=telegram["meter_id"],
            access_number=telegram["access_number"],
            driver=meter["driver"],
            wmbus_id=meter["wmbus_id"],
            verified_image_id=decoded_image.image_id,
            payload=payload,
            expected=dict(spec["expected"]),
            warning=warning,
            complete=True,
            eligible_for_storage=False,
        )
    finally:
        wipe_meter_key(meter_key)
        jsonl_line = None
        envelope = None


def _require_d5_role(conn):
    try:
        row = conn.execute("SELECT current_user").fetchone()
    except Exception:
        raise DecodeError("permission_denied") from None
    if row is None or row[0] != D5_ROLE:
        raise DecodeError("permission_denied")


def _require_read_only(conn):
    try:
        conn.read_only = True
    except Exception:
        raise DecodeError("permission_denied") from None
    if getattr(conn, "read_only", False) is not True:
        raise DecodeError("permission_denied")


def _load_d5_telegram(conn, raw_telegram_id, expected_year, expected_access_number):
    if (
        isinstance(raw_telegram_id, bool)
        or not isinstance(raw_telegram_id, int)
        or raw_telegram_id <= 0
    ):
        raise DecodeError("telegram_not_found")
    try:
        rows = conn.execute(
            """
            SELECT raw_telegram_id, partition_month, meter_id, canonical_frame,
                   access_number, driver, wmbus_id, manufacturer_code, medium
              FROM public.sjv_decode_d5_load_telegram(%s)
            """,
            (raw_telegram_id,),
        ).fetchall()
    except Exception:
        raise DecodeError("telegram_not_found") from None
    if not rows or len(rows) != 1:
        raise DecodeError("telegram_not_found")
    row = rows[0]
    if row[0] != raw_telegram_id or row[1] is None or row[2] is None or row[3] is None:
        raise DecodeError("telegram_not_found")
    partition_month = row[1]
    if isinstance(partition_month, datetime) or not isinstance(partition_month, date):
        raise DecodeError("telegram_not_found")
    if partition_month.year != expected_year:
        raise DecodeError("telegram_not_found")
    meter_id = int(row[2])
    if meter_id != D5_METER_ID:
        raise DecodeError("identity_mismatch")
    frame = bytes(row[3])
    if len(frame) != D5_FRAME_LENGTH:
        raise DecodeError("invalid_telegram")
    access_number = access_number_from_canonical_frame(frame)
    if access_number != expected_access_number or row[4] != expected_access_number:
        raise DecodeError("identity_mismatch")
    driver = row[5]
    wmbus_id = row[6]
    if not isinstance(driver, str) or driver.strip() != D5_DRIVER:
        raise DecodeError("identity_mismatch")
    if not isinstance(wmbus_id, str) or wmbus_id.strip() != D5_WMBUS_ID:
        raise DecodeError("identity_mismatch")
    return {
        "meter_id": meter_id,
        "partition_month": partition_month,
        "telegram_hex": frame.hex(),
        "access_number": access_number,
        "driver": driver.strip(),
        "wmbus_id": wmbus_id.strip(),
        "manufacturer_code": row[7],
        "medium": row[8],
    }


def _require_complete_sontex(payload, warning, complete, stdout, expected):
    if warning not in (None, ""):
        raise DecodeError("incomplete_decode")
    if complete is not True:
        raise DecodeError("incomplete_decode")
    text = stdout.lower() if isinstance(stdout, str) else ""
    for marker in PARTIAL_DECODE_MARKERS:
        if marker in text:
            raise DecodeError("incomplete_decode")
    for field in REQUIRED_SONTEX_FIELDS:
        if field not in payload:
            raise DecodeError("incomplete_decode")
        _require_hca_number(payload[field])
    for field, value in expected.items():
        if payload.get(field) != value:
            raise DecodeError("unexpected_sontex_value")


def _require_hca_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DecodeError("incomplete_decode")


def normalize_database_url(url):
    if not isinstance(url, str) or url.strip() == "":
        raise DecodeError("database_url_missing")
    return url.strip().replace("postgresql+psycopg://", "postgresql://", 1)


def load_database_url(*, url_file=None):
    if url_file:
        path = Path(url_file)
        try:
            info = path.lstat()
        except OSError:
            raise DecodeError("database_url_missing") from None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise DecodeError("database_url_missing")
        mode = info.st_mode & 0o777
        if mode not in (0o600, 0o400, 0o640):
            raise DecodeError("database_url_permissions")
        if info.st_uid not in (os.getuid(), 0):
            raise DecodeError("database_url_permissions")
        return normalize_database_url(path.read_text(encoding="utf-8"))
    raw = os.environ.get("SJV_DATABASE_URL", "")
    return normalize_database_url(raw)


def login_name_from_url(url):
    parsed = urlparse(normalize_database_url(url))
    username = unquote(parsed.username or "")
    if username == "":
        raise DecodeError("database_login_missing")
    return username


def require_d5_login_url(url):
    username = login_name_from_url(url)
    if username in FORBIDDEN_LOGINS or username != D5_ROLE:
        raise DecodeError("database_login_rejected")
    return username


def main(argv=None):
    """Run D5 validation and print two separate diagnostic objects."""
    import argparse
    import json
    import sys

    import psycopg

    parser = argparse.ArgumentParser(
        prog="sjv_decode.d5",
        description=(
            "Offline D5 validation of Sontex telegrams 3082 and 7447. "
            "Read-only database access. Does not write production state."
        ),
    )
    parser.add_argument(
        "--url-file",
        help="Read SJV_DATABASE_URL from a restricted file instead of the environment.",
    )
    args = parser.parse_args(argv)
    conn = None
    try:
        _set_d5_phase("database_url_load")
        url = load_database_url(url_file=args.url_file)
        require_d5_login_url(url)
        _set_d5_phase("database_connect")
        conn = psycopg.connect(url)
        results = validate_offline_sontex_telegrams(conn)
        _set_d5_phase("result_serialization")
        payload = {
            "telegram_3082": public_result(results[0]),
            "telegram_7447": public_result(results[1]),
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")
        return 0
    except DecodeError as exc:
        sys.stderr.write(exc.code + "\n")
        return 1
    except Exception:
        sys.stderr.write("d5_failed phase=" + current_d5_phase() + "\n")
        return 1
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
