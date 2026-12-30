"""Load and validate a meter import manifest. AES keys are never accepted here."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sjv_meter_import.errors import ImportError
from sjv_registry.errors import RegistryError
from sjv_registry.identity import (
    MEDIA,
    normalize_display_name,
    normalize_display_order,
    normalize_manufacturer_code,
    normalize_medium,
    normalize_nameplate_serial,
    normalize_optional_text,
    normalize_uint8,
    normalize_wmbus_id,
)

IMPORT_STATUS = "active"

REQUIRED_FIELDS = (
    "manufacturer_code",
    "wmbus_id",
    "nameplate_serial",
    "medium",
    "apartment_id",
    "installed_at",
    "initial_value",
    "reason",
    "display_name",
    "display_order",
)
OPTIONAL_FIELDS = (
    "wmbus_version",
    "wmbus_type",
    "driver",
    "model",
    "primary_register",
    "unit",
    "location",
    "seal_number",
    "note",
    "status",
)
ALLOWED_FIELDS = frozenset(REQUIRED_FIELDS + OPTIONAL_FIELDS)
FORBIDDEN_FIELDS = frozenset(
    {
        "aes",
        "aes_key",
        "aes_key_enc",
        "aes_key_fingerprint",
        "aes_key_hex",
        "kek",
        "meter_aes",
        "meter_key",
        "plaintext",
    }
)
_CSV_NULL = frozenset({"null", "NULL"})


def _fail(code, detail):
    raise ImportError(code, detail)


def _reject_unknown_keys(payload, allowed, where):
    if not isinstance(payload, dict):
        _fail("invalid_manifest", f"{where} must be an object")
    extra = []
    for key in payload:
        name = str(key)
        lowered = name.lower()
        if lowered in FORBIDDEN_FIELDS or name in FORBIDDEN_FIELDS:
            _fail("aes_key_in_manifest", f"{where} must not contain {name}")
        if name not in allowed:
            extra.append(name)
    if extra:
        _fail("unknown_field", f"{where} has unknown fields: {', '.join(sorted(extra))}")


def _require_present(record, field, index):
    if field not in record:
        _fail("missing_field", f"record {index} is missing {field}")
    value = record[field]
    if value is None and field != "initial_value":
        _fail("missing_field", f"record {index} has empty {field}")
    if (
        isinstance(value, str)
        and value.strip() == ""
        and field not in {"initial_value", "display_name"}
    ):
        _fail("missing_field", f"record {index} has empty {field}")
    return value


def _parse_apartment_id(value, index):
    if isinstance(value, bool) or value is None:
        _fail("invalid_apartment_id", f"record {index} apartment_id is invalid")
    if isinstance(value, int):
        apartment_id = value
    elif isinstance(value, str) and value.strip().isdigit():
        apartment_id = int(value.strip())
    else:
        _fail("invalid_apartment_id", f"record {index} apartment_id is invalid")
    if apartment_id <= 0:
        _fail("invalid_apartment_id", f"record {index} apartment_id is invalid")
    return apartment_id


def _parse_installed_at(value, index):
    if not isinstance(value, str) or value.strip() == "":
        _fail("invalid_installed_at", f"record {index} installed_at is invalid")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _fail("invalid_installed_at", f"record {index} installed_at is invalid")
    if parsed.tzinfo is None:
        _fail("invalid_installed_at", f"record {index} installed_at needs a timezone")
    return parsed


def _finite_decimal(value, index):
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError, ArithmeticError):
        _fail("invalid_initial_value", f"record {index} initial_value is invalid")
    if not number.is_finite():
        _fail("invalid_initial_value", f"record {index} initial_value is invalid")
    return number


def _parse_json_initial_value(value, index):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail("invalid_initial_value", f"record {index} initial_value is invalid")
    return _finite_decimal(value, index)


def _parse_csv_initial_value(value, index):
    if value is None:
        _fail("missing_field", f"record {index} has empty initial_value")
    if not isinstance(value, str):
        _fail("invalid_initial_value", f"record {index} initial_value is invalid")
    text = value.strip()
    if text in _CSV_NULL:
        return None
    if text == "":
        _fail("missing_field", f"record {index} has empty initial_value")
    if text.lower() in {"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        _fail("invalid_initial_value", f"record {index} initial_value is invalid")
    return _finite_decimal(text, index)


def _optional_uint8(record, field, index):
    if field not in record or record[field] is None or record[field] == "":
        return None
    value = record[field]
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    try:
        return normalize_uint8(value, f"invalid_{field}")
    except RegistryError:
        _fail(f"invalid_{field}", f"record {index} {field} is invalid")


def _parse_display_name(value, index):
    try:
        return normalize_display_name(value)
    except RegistryError:
        _fail("invalid_display_name", f"record {index} display_name is invalid")


def _parse_display_order(value, index):
    if isinstance(value, bool) or value is None:
        _fail("invalid_display_order", f"record {index} display_order is invalid")
    if isinstance(value, int):
        order = value
    elif isinstance(value, str) and value.strip().isdigit():
        order = int(value.strip())
    else:
        _fail("invalid_display_order", f"record {index} display_order is invalid")
    try:
        return normalize_display_order(order)
    except RegistryError:
        _fail("invalid_display_order", f"record {index} display_order is invalid")


def _optional_text(record, field, index):
    if field not in record:
        return None
    try:
        return normalize_optional_text(record[field], f"invalid_{field}")
    except RegistryError:
        _fail(f"invalid_{field}", f"record {index} {field} is invalid")


def _normalize_record(record, index, *, source):
    _reject_unknown_keys(record, ALLOWED_FIELDS, f"record {index}")
    raw = {field: _require_present(record, field, index) for field in REQUIRED_FIELDS}
    try:
        manufacturer = normalize_manufacturer_code(raw["manufacturer_code"])
    except RegistryError:
        _fail(
            "invalid_manufacturer_code",
            f"record {index} manufacturer_code is invalid",
        )
    try:
        wmbus_id = normalize_wmbus_id(raw["wmbus_id"])
    except RegistryError:
        _fail("invalid_wmbus_id", f"record {index} wmbus_id must be 8 hex characters")
    try:
        nameplate = normalize_nameplate_serial(raw["nameplate_serial"])
    except RegistryError:
        _fail("invalid_nameplate_serial", f"record {index} nameplate_serial is invalid")
    try:
        medium = normalize_medium(raw["medium"])
    except RegistryError:
        _fail(
            "invalid_medium",
            f"record {index} medium must be one of {', '.join(sorted(MEDIA))}",
        )
    reason = raw["reason"]
    if not isinstance(reason, str) or reason.strip() == "":
        _fail("invalid_reason", f"record {index} reason is invalid")
    status = IMPORT_STATUS
    if "status" in record:
        if record["status"] != IMPORT_STATUS:
            _fail(
                "invalid_status",
                f"record {index} status must be the exact string {IMPORT_STATUS}",
            )
    return {
        "index": index,
        "manufacturer_code": manufacturer,
        "wmbus_id": wmbus_id,
        "nameplate_serial": nameplate,
        "medium": medium,
        "apartment_id": _parse_apartment_id(raw["apartment_id"], index),
        "installed_at": _parse_installed_at(raw["installed_at"], index),
        "initial_value": (
            _parse_json_initial_value(raw["initial_value"], index)
            if source == "json"
            else _parse_csv_initial_value(raw["initial_value"], index)
        ),
        "reason": reason.strip(),
        "display_name": _parse_display_name(raw["display_name"], index),
        "display_order": _parse_display_order(raw["display_order"], index),
        "wmbus_version": _optional_uint8(record, "wmbus_version", index),
        "wmbus_type": _optional_uint8(record, "wmbus_type", index),
        "driver": _optional_text(record, "driver", index),
        "model": _optional_text(record, "model", index),
        "primary_register": _optional_text(record, "primary_register", index),
        "unit": _optional_text(record, "unit", index),
        "location": _optional_text(record, "location", index),
        "seal_number": _optional_text(record, "seal_number", index),
        "note": _optional_text(record, "note", index),
        "status": status,
        "register_request_id": (
            f"import-register:{manufacturer}:{wmbus_id}:{nameplate}"
        ),
        "install_request_id": (
            f"import-install:{manufacturer}:{wmbus_id}:"
            f"{_parse_apartment_id(raw['apartment_id'], index)}:"
            f"{_parse_installed_at(raw['installed_at'], index).isoformat()}"
        ),
    }


def _load_json(path):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        _fail("invalid_manifest", "manifest JSON cannot be read")
    if not isinstance(payload, dict):
        _fail("invalid_manifest", "manifest JSON must be an object with meters")
    _reject_unknown_keys(payload, frozenset({"meters"}), "manifest")
    if "meters" not in payload:
        _fail("invalid_manifest", "manifest JSON must contain meters")
    records = payload["meters"]
    if not isinstance(records, list) or records == []:
        _fail("invalid_manifest", "manifest must contain at least one meter")
    return records


def _csv_value(row, field):
    if field not in row:
        return None
    value = row[field]
    if value is None:
        return None
    return value


def _load_csv(path):
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                _fail("invalid_manifest", "manifest CSV has no header")
            headers = [name.strip() for name in reader.fieldnames]
            for name in headers:
                lowered = name.lower()
                if lowered in FORBIDDEN_FIELDS or name in FORBIDDEN_FIELDS:
                    _fail("aes_key_in_manifest", f"manifest CSV must not contain {name}")
                if name not in ALLOWED_FIELDS:
                    _fail("unknown_field", f"manifest CSV has unknown field {name}")
            missing = [field for field in REQUIRED_FIELDS if field not in headers]
            if missing:
                _fail(
                    "missing_field",
                    "manifest CSV is missing " + ", ".join(missing),
                )
            records = []
            for row in reader:
                item = {}
                for field in headers:
                    item[field] = _csv_value(row, field)
                records.append(item)
    except ImportError:
        raise
    except (OSError, UnicodeError, csv.Error):
        _fail("invalid_manifest", "manifest CSV cannot be read")
    if records == []:
        _fail("invalid_manifest", "manifest must contain at least one meter")
    return records


def load_manifest(path):
    """Return normalized records. Duplicate identities reject the whole file."""

    manifest_path = Path(path)
    if not manifest_path.is_file() or manifest_path.is_symlink():
        _fail("invalid_manifest", "manifest must be a regular file")
    suffix = manifest_path.suffix.lower()
    if suffix == ".json":
        raw_records = _load_json(manifest_path)
        source = "json"
    elif suffix == ".csv":
        raw_records = _load_csv(manifest_path)
        source = "csv"
    else:
        _fail("invalid_manifest", "manifest must be JSON or CSV")

    records = []
    seen_wmbus = {}
    seen_serial = {}
    errors = []
    for offset, raw in enumerate(raw_records, start=1):
        try:
            record = _normalize_record(raw, offset, source=source)
        except ImportError as exc:
            errors.append(str(exc))
            continue
        previous_wmbus = seen_wmbus.get(record["wmbus_id"])
        if previous_wmbus is not None:
            errors.append(
                "duplicate_wmbus_id: "
                f"records {previous_wmbus} and {offset} share {record['wmbus_id']}"
            )
        else:
            seen_wmbus[record["wmbus_id"]] = offset
        previous_serial = seen_serial.get(record["nameplate_serial"])
        if previous_serial is not None:
            errors.append(
                "duplicate_nameplate_serial: "
                f"records {previous_serial} and {offset} share a nameplate serial"
            )
        else:
            seen_serial[record["nameplate_serial"]] = offset
        records.append(record)
    if errors:
        codes = []
        for item in errors:
            codes.append(item.split(":", 1)[0])
        if "invalid_manufacturer_code" in codes:
            raise ImportError("invalid_manufacturer_code", "; ".join(errors))
        if "invalid_status" in codes:
            raise ImportError("invalid_status", "; ".join(errors))
        if "duplicate_wmbus_id" in codes:
            raise ImportError("duplicate_wmbus_id", "; ".join(errors))
        if "duplicate_nameplate_serial" in codes:
            raise ImportError("duplicate_nameplate_serial", "; ".join(errors))
        if "aes_key_in_manifest" in codes:
            raise ImportError("aes_key_in_manifest", "; ".join(errors))
        if "invalid_display_name" in codes:
            raise ImportError("invalid_display_name", "; ".join(errors))
        if "invalid_display_order" in codes:
            raise ImportError("invalid_display_order", "; ".join(errors))
        raise ImportError("invalid_manifest", "; ".join(errors))
    return records
