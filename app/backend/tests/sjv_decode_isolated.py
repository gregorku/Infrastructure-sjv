"""Isolated decode helper. Not a production API.

This module uses only explicit test telegrams and allowlisted test AES
keys. Those test keys are distinct from confirmed production AES keys,
including a 16-byte all-zero key. It does not open a database connection,
does not perform a production AES lookup and does not load the production
KEK. A database connection or a key outside the test allowlist is
refused, so this path cannot obtain a production AES envelope.

Key passing stays in this test module. Shared production helpers may
validate decoder output, but they must not receive an AES key.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sjv_decode.decode import assemble_decode_result, wipe_meter_key
from sjv_decode.errors import DecodeError
from sjv_decode.request import _build_decode_request, telegram_family
from sjv_decode.validate import interpret_decoder_output
from sjv_keys.meter_key import METER_KEY_LENGTHS

TEST_METER_KEY = b"SJVMETERKEY12345"
# Confirmed production AES keys include 16 zero bytes. All-zero keys of
# either documented length stay off the test allowlist.
KNOWN_PRODUCTION_AES_KEYS = frozenset((bytes(16), bytes(32)))
TEST_METER_KEYS = frozenset((TEST_METER_KEY,))
if TEST_METER_KEYS & KNOWN_PRODUCTION_AES_KEYS:
    raise RuntimeError("test AES keys must differ from known production keys")
if any(key == bytes(len(key)) for key in TEST_METER_KEYS):
    raise RuntimeError("all-zero AES keys are not test keys")


class IsolatedTestDecoder:
    """Isolated-test wrapper. Must not receive production AES keys."""

    def __init__(self, inner):
        if inner is None or not hasattr(inner, "run"):
            raise DecodeError("decoder_unavailable")
        self.inner = inner

    def run(self, jsonl_line):
        return self.inner.run(jsonl_line)


@dataclass(frozen=True)
class IsolatedTestTelegram:
    raw_telegram_id: int
    partition_month: date
    meter_id: int
    telegram: bytes
    driver: str
    wmbus_id: str
    test_meter_key: bytes


def decode_isolated_test(sample, decoder):
    """Decode one test telegram with an allowlisted test AES key.

    ``sample`` must be ``IsolatedTestTelegram``. A production database
    connection is refused. The result is never production-authorized.
    """
    _refuse_production_source(sample)
    _refuse_production_source(decoder)
    if type(sample) is not IsolatedTestTelegram:
        raise DecodeError("invalid_test_sample")
    if type(decoder) is not IsolatedTestDecoder:
        raise DecodeError("decoder_unverified")
    if (
        isinstance(sample.raw_telegram_id, bool)
        or not isinstance(sample.raw_telegram_id, int)
        or sample.raw_telegram_id <= 0
    ):
        raise DecodeError("telegram_not_found")
    if isinstance(sample.partition_month, datetime) or not isinstance(
        sample.partition_month, date
    ):
        raise DecodeError("telegram_not_found")
    if not isinstance(sample.telegram, (bytes, bytearray)) or not sample.telegram:
        raise DecodeError("invalid_telegram")
    if not isinstance(sample.driver, str) or sample.driver.strip() == "":
        raise DecodeError("invalid_driver")
    if not isinstance(sample.wmbus_id, str) or sample.wmbus_id.strip() == "":
        raise DecodeError("identity_mismatch")
    test_key = _require_test_meter_key(sample.test_meter_key)
    family = telegram_family(sample.driver.strip())
    meter = {
        "driver": sample.driver.strip(),
        "wmbus_id": sample.wmbus_id.strip(),
    }
    meter_key = bytearray(test_key)
    jsonl_line = None
    try:
        jsonl_line = _build_decode_request(
            bytes(sample.telegram).hex(),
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
            raw_telegram_id=sample.raw_telegram_id,
            partition_month=sample.partition_month,
            meter_id=sample.meter_id,
            meter=meter,
            family=family,
            decoder=decoder,
            payload=payload,
            warning=warning,
            complete=complete,
            production_authorized=False,
        )
    finally:
        wipe_meter_key(meter_key)
        jsonl_line = None


def _require_test_meter_key(test_key):
    if not isinstance(test_key, (bytes, bytearray)) or len(test_key) not in METER_KEY_LENGTHS:
        raise DecodeError("invalid_meter_key")
    key = bytes(test_key)
    if key in KNOWN_PRODUCTION_AES_KEYS or key == bytes(len(key)):
        raise DecodeError("invalid_meter_key")
    if key not in TEST_METER_KEYS:
        raise DecodeError("invalid_meter_key")
    return key


def _refuse_production_source(value):
    if hasattr(value, "execute") or hasattr(value, "cursor"):
        raise DecodeError("production_source_refused")
