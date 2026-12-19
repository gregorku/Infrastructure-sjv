"""Trusted ESP MQTT TX1 path (R37-O4 / T2).

Sets final ``proof_basis`` in one transaction after P1–P7 checks.
General ``accept()`` stays NULL-basis only. No MQTT transport here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from sjv_ingest.contract import Envelope, Item, SourceTime
from sjv_ingest.esp_queue_msg_key import parse_esp_queue_msg_key
from sjv_ingest.meter_ingress_filter import assert_items_still_allowed_locked
from sjv_ingest.payloads import (
    insert_empty_receipt,
    insert_items_with_proof_basis,
    insert_payload,
)
from sjv_ingest.service import BLOCKING, AcceptResult, IngestRejected
from sjv_ingest.tx import ingest_transaction
from sjv_ingest.validate import (
    DUPLICATE_ITEM_INDEX,
    INVALID_ITEM_INDEX,
    ITEM_ORDER,
    ValidationIssue,
    validate,
)

TRUSTED_TRANSPORT = "mqtt"
TRUSTED_NAMESPACE = "mqtt"
ESP_QUEUE_PROOF_BASIS = "esp_queue_v1"

EXPECTED_REGISTER_SQLSTATES = frozenset({"SJ014", "SJ015", "23505", "23P01"})

# Index issues are not in accept() BLOCKING; trusted path rejects them before
# INSERT so proof_basis_by_index cannot mis-assign and PK collisions are avoided.
_TRUSTED_INDEX_BLOCKING = frozenset(
    {
        DUPLICATE_ITEM_INDEX,
        ITEM_ORDER,
        INVALID_ITEM_INDEX,
    }
)

_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_UINT64_MAX = 0xFFFFFFFFFFFFFFFF

INVALID_TRUSTED_SOURCE = "invalid_trusted_source"
INVALID_TRUSTED_ENDPOINT = "invalid_trusted_endpoint"


@dataclass(frozen=True)
class TrustedEspAuth:
    """Authenticated device and resolved ingest identity (never from wire JSON)."""

    device_id: int
    ingest_source_id: int
    endpoint_id: int | None = None


@dataclass(frozen=True)
class TrustedEspAcceptInput:
    """Trusted delivery: auth context plus wire body/items.

    ``enforce_meter_ingress``: when True (MQTT orchestrator path), TX1
    re-checks the live allowlist under ``FOR SHARE``. Library unit/IT
    fixtures that are not real wMBus frames may set False.
    """

    auth: TrustedEspAuth
    server_received_at: datetime
    original: bytes
    items: tuple[Item, ...] = ()
    enforce_meter_ingress: bool = True


@dataclass(frozen=True)
class ActiveEspLookup:
    """Result of reading active esp_instance rows for one device."""

    kind: Literal["none", "single", "multiple"]
    value: str | None = None


def collect_v_set(items: tuple[Item, ...]) -> frozenset[str]:
    """Distinct claimed instance ids; both msg_key and rx branches, no else-if."""

    claimed: set[str] = set()
    for item in items:
        try:
            parsed = parse_esp_queue_msg_key(item.msg_key)
        except (TypeError, ValueError):
            parsed = None
        if parsed is not None:
            claimed.add(parsed.instance_id)

        rx = _rx_instance_id(item)
        if rx is not None and _HEX16.fullmatch(rx) is not None:
            claimed.add(rx)
    return frozenset(claimed)


def has_p7_duplicate(items: tuple[Item, ...]) -> bool:
    """Duplicate ``(mqtt, msg_key)`` using the trusted namespace."""

    seen: set[tuple[str, str]] = set()
    for item in items:
        if not isinstance(item.msg_key, str) or not item.msg_key:
            continue
        identity = (TRUSTED_NAMESPACE, item.msg_key)
        if identity in seen:
            return True
        seen.add(identity)
    return False


def item_passes_p3_p6(item: Item) -> bool:
    """Structural P3/P5/P6 (+ trigger-required rx_uptime) for planned esp_queue_v1.

    Also rejects non-integral ``device_rx_unix_ms`` when present so a bypass of
    ``validate()`` cannot hand PostgreSQL ``numeric(20,0)`` a roundable value.
    """

    try:
        parsed = parse_esp_queue_msg_key(item.msg_key)
    except (TypeError, ValueError):
        return False
    source_time = item.source_time
    if source_time is None:
        return False
    if source_time.rx_instance_id != parsed.instance_id:
        return False
    if source_time.rx_boot != parsed.boot_counter:
        return False
    if not _uint64_field_ok(source_time.rx_uptime_ms, required=True):
        return False
    if not _uint64_field_ok(source_time.device_rx_unix_ms, required=False):
        return False
    return True


def plan_proof_basis(
    items: tuple[Item, ...],
    *,
    v_set: frozenset[str],
    p7_duplicate: bool,
    p4_allows: bool,
) -> dict[int, str | None]:
    """Per-item planned basis before / inside TX1 (P4 flag from TX1 state)."""

    if p7_duplicate or len(v_set) != 1 or not p4_allows:
        return {item.index: None for item in items}
    planned: dict[int, str | None] = {}
    for item in items:
        if item_passes_p3_p6(item):
            planned[item.index] = ESP_QUEUE_PROOF_BASIS
        else:
            planned[item.index] = None
    return planned


def build_trusted_envelope(
    auth: TrustedEspAuth,
    server_received_at: datetime,
    original: bytes,
    items: tuple[Item, ...],
    proof_basis_by_index: dict[int, str | None] | None = None,
) -> Envelope:
    """Assemble Envelope from trusted auth; discard wire basis/namespace."""

    rewritten: list[Item] = []
    for item in items:
        basis = None
        if proof_basis_by_index is not None:
            basis = proof_basis_by_index.get(item.index)
        rewritten.append(
            replace(
                item,
                proof_basis=basis,
                msg_key_namespace=TRUSTED_NAMESPACE,
            )
        )
    return Envelope(
        ingest_source_id=auth.ingest_source_id,
        transport=TRUSTED_TRANSPORT,
        server_received_at=server_received_at,
        original=original,
        items=tuple(rewritten),
        endpoint_id=auth.endpoint_id,
        device_id=auth.device_id,
    )


def trusted_esp_accept(conn, delivery: TrustedEspAcceptInput) -> AcceptResult:
    """TX1 trusted path: P1–P7, optional first-reg, final proof_basis."""

    if not isinstance(delivery, TrustedEspAcceptInput):
        raise TypeError("delivery must be a TrustedEspAcceptInput")
    if not isinstance(delivery.auth, TrustedEspAuth):
        raise TypeError("delivery.auth must be a TrustedEspAuth")
    if not getattr(conn, "autocommit", False):
        raise RuntimeError(
            "trusted_esp_accept requires autocommit so the payload commit is durable"
        )

    # Pre-TX1: structure only (auth bindings re-checked inside TX1).
    draft = build_trusted_envelope(
        delivery.auth,
        delivery.server_received_at,
        delivery.original,
        delivery.items,
    )
    checked = validate(draft)
    blocking = tuple(
        issue
        for issue in checked.issues
        if issue.code in BLOCKING or issue.code in _TRUSTED_INDEX_BLOCKING
    )
    if blocking:
        raise IngestRejected(blocking)

    v_set = collect_v_set(delivery.items)
    p7_duplicate = has_p7_duplicate(delivery.items)
    # Provisional plan assumes P4 may allow; TX1 may force all NULL.
    provisional = plan_proof_basis(
        delivery.items,
        v_set=v_set,
        p7_duplicate=p7_duplicate,
        p4_allows=True,
    )

    if len(delivery.items) == 0:
        return _store_empty_trusted(conn, draft)

    payload_id, payload_month = _store_trusted_payload(
        conn,
        delivery.auth,
        draft,
        v_set=v_set,
        p7_duplicate=p7_duplicate,
        provisional=provisional,
        enforce_meter_ingress=delivery.enforce_meter_ingress,
    )
    return AcceptResult(payload_id, payload_month, awaiting_evaluation=True)


def _store_empty_trusted(conn, envelope: Envelope) -> AcceptResult:
    """Match ``accept()`` empty path: payload TX, then empty-receipt TX.

    Extra step vs ``accept()``: trusted auth binding check inside the payload TX.
    Same ``AcceptResult`` fields: awaiting_evaluation=False, receipt_status=invalid.
    """

    with ingest_transaction(conn):
        _require_collector(conn)
        _assert_trusted_auth_bindings(
            conn, envelope.device_id, envelope.ingest_source_id, envelope.endpoint_id
        )
        payload_id, payload_month = insert_payload(conn, envelope)
    with ingest_transaction(conn):
        _require_collector(conn)
        receipt_id, receipt_month = insert_empty_receipt(
            conn, envelope, payload_id, payload_month
        )
    return AcceptResult(
        payload_id,
        payload_month,
        awaiting_evaluation=False,
        receipt_id=receipt_id,
        receipt_partition_month=receipt_month,
        receipt_status="invalid",
    )


def _store_trusted_payload(
    conn,
    auth: TrustedEspAuth,
    draft: Envelope,
    *,
    v_set: frozenset[str],
    p7_duplicate: bool,
    provisional: dict[int, str | None],
    enforce_meter_ingress: bool = True,
):
    with ingest_transaction(conn):
        _require_collector(conn)
        _assert_trusted_auth_bindings(
            conn, auth.device_id, auth.ingest_source_id, auth.endpoint_id
        )
        # Authoritative allowlist re-check under FOR SHARE (concurrent replace).
        if enforce_meter_ingress:
            assert_items_still_allowed_locked(conn, draft.items)

        p4_allows = _resolve_p4_and_maybe_register(
            conn,
            auth.device_id,
            v_set=v_set,
            p7_duplicate=p7_duplicate,
            provisional=provisional,
        )
        final_basis = plan_proof_basis(
            draft.items,
            v_set=v_set,
            p7_duplicate=p7_duplicate,
            p4_allows=p4_allows,
        )
        envelope = build_trusted_envelope(
            auth,
            draft.server_received_at,
            draft.original,
            draft.items,
            proof_basis_by_index=final_basis,
        )
        # R37 lock prefix before INSERT: devices FOR UPDATE, then active
        # esp_instance. INSERT ingest_payloads would otherwise take FOR KEY
        # SHARE on devices first and a concurrent TX1 of the same device
        # deadlocks when the item trigger later asks for FOR UPDATE.
        if any(item.proof_basis == ESP_QUEUE_PROOF_BASIS for item in envelope.items):
            instance_id = next(iter(v_set))
            conn.execute(
                "SELECT sjv_esp_p4_assert(%s, %s)",
                (envelope.device_id, instance_id),
            )
        payload_id, payload_month = insert_payload(conn, envelope)
        insert_items_with_proof_basis(conn, envelope, payload_id, payload_month)
        return payload_id, payload_month


def _resolve_p4_and_maybe_register(
    conn,
    device_id: int,
    *,
    v_set: frozenset[str],
    p7_duplicate: bool,
    provisional: dict[int, str | None],
) -> bool:
    """Return whether any item may receive esp_queue_v1 under P4.

    Does not emulate DEFINER lock order. First-reg uses ``register_free``;
    INSERT ``esp_queue_v1`` remains guarded by the BEFORE INSERT trigger.

    Foreign active V (no local binding): ``register_free`` raises SJ015 inside a
    savepoint; only the savepoint rolls back; caller continues INSERT with NULL
    basis in the same TX1.
    """

    if p7_duplicate or len(v_set) != 1:
        return False

    v = next(iter(v_set))
    active = _active_esp_instance(conn, device_id)

    if active.kind == "multiple":
        # Inconsistent multi-active: fail closed, never first-reg.
        return False

    if active.kind == "single":
        return active.value == v

    # kind == "none": first-reg only if at least one item would need basis.
    if not any(basis == ESP_QUEUE_PROOF_BASIS for basis in provisional.values()):
        return False

    import psycopg

    try:
        with conn.transaction():
            conn.execute(
                "SELECT sjv_esp_instance_register_free(%s, %s)",
                (device_id, v),
            )
    except psycopg.Error as exc:
        # SJ015: V active on another device — expected; savepoint already undone.
        if exc.sqlstate in EXPECTED_REGISTER_SQLSTATES:
            return False
        raise
    return True


def _active_esp_instance(conn, device_id: int) -> ActiveEspLookup:
    """Read active esp_instance rows for D (hint inside TX1; DB is authority).

    Distinguishes none / single / multiple. Multiple must not be treated as free.
    """

    rows = conn.execute(
        """
        SELECT value
        FROM device_external_ids
        WHERE device_id = %s
          AND kind = 'esp_instance'
          AND valid_to IS NULL
        ORDER BY id
        LIMIT 2
        """,
        (device_id,),
    ).fetchall()
    if not rows:
        return ActiveEspLookup("none")
    if len(rows) > 1:
        return ActiveEspLookup("multiple")
    return ActiveEspLookup("single", rows[0][0])


def _assert_trusted_auth_bindings(conn, device_id, ingest_source_id, endpoint_id):
    source = conn.execute(
        """
        SELECT 1
        FROM ingest_sources
        WHERE id = %s
          AND kind = 'device'
          AND device_id = %s
        """,
        (ingest_source_id, device_id),
    ).fetchone()
    if source is None:
        raise IngestRejected(
            (ValidationIssue(INVALID_TRUSTED_SOURCE),)
        )

    if endpoint_id is None:
        return
    endpoint = conn.execute(
        """
        SELECT 1
        FROM ingest_endpoints
        WHERE id = %s
          AND transport = 'mqtt'
          AND status = 'active'
        """,
        (endpoint_id,),
    ).fetchone()
    if endpoint is None:
        raise IngestRejected(
            (ValidationIssue(INVALID_TRUSTED_ENDPOINT),)
        )


def _require_collector(conn):
    role = conn.execute("SELECT current_user").fetchone()[0]
    if role != "sjv_collector":
        raise PermissionError("trusted_esp_accept stores rows only as sjv_collector")


def _rx_instance_id(item: Item) -> str | None:
    source_time = item.source_time
    if source_time is None:
        return None
    if not isinstance(source_time, SourceTime):
        return None
    value = source_time.rx_instance_id
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    return value


def _uint64_field_ok(value, *, required: bool) -> bool:
    if value is None:
        return not required
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return 0 <= value <= _UINT64_MAX
