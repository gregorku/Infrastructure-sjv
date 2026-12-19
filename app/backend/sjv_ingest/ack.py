"""Pure Application ACK decision (R37-O1).

Builds the documented wire shape from a terminal delivery snapshot. No SQL,
network, hashing, or mutable state. Database loading and MQTT publish stay
outside this module.
"""

from __future__ import annotations

from dataclasses import dataclass

from sjv_ingest.esp_queue_msg_key import parse_esp_queue_msg_key

# Documented application ACK literals (docs/data-ingestion.md § ACK).
# ``duplicate_delivery`` is receipt-only (R37-O1 D2), never an ACK status.
# ``crc_error`` stays an internal receipt / R20 outcome. Wire ACK maps it
# onto the existing literal ``invalid``; it is not an ACK literal here.
APPLICATION_ACK_STATUSES = frozenset(
    (
        "accepted",
        "duplicate",
        "probable_duplicate",
        "needs_review",
        "uncertain",
        "id_collision",
        "suspect_replay",
        "unknown_meter",
        "invalid",
        "content_mismatch",
        "too_old",
        "unresolved",
        "conflict",
    )
)

WIRE_VERSION = 1


class ApplicationAckError(ValueError):
    """ACK cannot be built from the snapshot under the approved contract."""


class ApplicationAckWireAmbiguity(ApplicationAckError):
    """Wire ACK has no namespace; the same ``msg_key`` appears under more than one.

    Internal identity is ``(msg_key_namespace, msg_key)``. The approved wire
    form only carries ``msg_key``, so cross-namespace collisions cannot be
    expressed without inventing a contract change.
    """


class ApplicationAckForbiddenStatus(ApplicationAckError):
    """Terminal status is not an approved application ACK literal."""


class ApplicationAckInvalidMsgKey(ApplicationAckError):
    """``msg_key`` is not the R37 canonical ESP queue form."""


@dataclass(frozen=True)
class DeliveryItemSnapshot:
    """One TX1 item of a delivery plus its terminal TX2 projection.

    ``receipt_status`` is ``None`` when TX2 for this item has not committed.
    ``r20_outcome`` is the ``ingest_message_keys.outcome`` for the identity when
    an R20 row exists; ``None`` means no R20. It is never taken from wire
    ``proof_basis`` or ``identifier_proven``.

    ``item_index`` values in one snapshot MUST be unique (TX1 identity
    ``(payload_id, partition_month, item_index)``). Duplicate indexes are
    outside the database contract and are rejected.
    """

    item_index: int
    msg_key: str
    msg_key_namespace: str
    receipt_status: str | None
    r20_outcome: str | None = None


@dataclass(frozen=True)
class DeliverySnapshot:
    """Terminal state of one delivery (one ``payload_id``) for ACK decision."""

    items: tuple[DeliveryItemSnapshot, ...]


@dataclass(frozen=True)
class AckResult:
    """One wire ACK row: unique ``msg_key`` and terminal application status."""

    msg_key: str
    status: str


@dataclass(frozen=True)
class ApplicationAck:
    """Application ACK body matching the approved wire contract."""

    results: tuple[AckResult, ...]
    v: int = WIRE_VERSION

    def to_wire(self) -> dict:
        """Return the documented JSON object (no extra fields)."""

        return {
            "v": self.v,
            "results": [
                {"msg_key": row.msg_key, "status": row.status} for row in self.results
            ],
        }


def decide_application_ack(snapshot: DeliverySnapshot) -> ApplicationAck | None:
    """Decide Application ACK from a terminal delivery snapshot.

    Returns ``None`` when any item lacks a committed receipt (priority 5).
    Raises ``ApplicationAckError`` when the snapshot has no items (empty ACK
    is not a valid application result) or when ``item_index`` values are not
    unique.
    Raises ``ApplicationAckInvalidMsgKey`` when any ``msg_key`` fails R37
    canonical ESP queue validation (via ``parse_esp_queue_msg_key``).
    Raises ``ApplicationAckWireAmbiguity`` when the same ``msg_key`` text would
    appear under more than one namespace in ``results``.
    Raises ``ApplicationAckForbiddenStatus`` when a decided status is not an
    approved application ACK literal (including receipt-only
    ``duplicate_delivery``). Internal ``crc_error`` is mapped to wire
    ``invalid`` before this check.
    """

    if not isinstance(snapshot, DeliverySnapshot):
        raise TypeError("snapshot must be a DeliverySnapshot")

    items = snapshot.items
    if not items:
        raise ApplicationAckError(
            "DeliverySnapshot has no items; empty application ACK is not allowed"
        )
    _require_unique_item_indexes(items)
    if any(item.receipt_status is None for item in items):
        return None

    groups: dict[tuple[str, str], list[DeliveryItemSnapshot]] = {}
    order: list[tuple[str, str]] = []
    for item in sorted(items, key=lambda row: row.item_index):
        _require_wire_msg_key(item.msg_key, item.item_index)
        identity = (item.msg_key_namespace, item.msg_key)
        if identity not in groups:
            groups[identity] = []
            order.append(identity)
        groups[identity].append(item)

    decided: list[tuple[str, str, str]] = []
    for identity in order:
        namespace, msg_key = identity
        status = _ack_wire_status(_status_for_identity(groups[identity]))
        _require_ack_status(status, identity)
        decided.append((namespace, msg_key, status))

    _reject_wire_msg_key_ambiguity(decided)

    results = tuple(AckResult(msg_key=msg_key, status=status) for _, msg_key, status in decided)
    return ApplicationAck(results=results)


def _require_unique_item_indexes(items: tuple[DeliveryItemSnapshot, ...]) -> None:
    seen: set[int] = set()
    for item in items:
        index = item.item_index
        if isinstance(index, bool) or not isinstance(index, int):
            raise ApplicationAckError(
                f"item_index must be a non-negative int, not {index!r}"
            )
        if index < 0:
            raise ApplicationAckError(
                f"item_index must be a non-negative int, not {index!r}"
            )
        if index in seen:
            raise ApplicationAckError(
                f"duplicate item_index={index} in DeliverySnapshot; "
                "TX1 identity requires unique item_index per delivery"
            )
        seen.add(index)


def _require_wire_msg_key(msg_key: object, item_index: int) -> None:
    """Require R37 canonical ESP queue ``msg_key``; never rewrite the value."""

    try:
        parsed = parse_esp_queue_msg_key(msg_key)
    except ValueError as exc:
        raise ApplicationAckInvalidMsgKey(
            f"msg_key at item_index={item_index} is not R37 canonical: {exc}"
        ) from exc
    # Keep the exact stored spelling; parser must not normalize.
    if parsed.text != msg_key:
        raise ApplicationAckInvalidMsgKey(
            f"msg_key at item_index={item_index} changed under parse; "
            "normalization is forbidden"
        )


def _status_for_identity(members: list[DeliveryItemSnapshot]) -> str:
    # Priority 1: content_mismatch on the current delivery receipt.
    if any(member.receipt_status == "content_mismatch" for member in members):
        return "content_mismatch"

    # Priority 2: S3 — duplicate (namespace, msg_key) inside this envelope.
    if len(members) > 1:
        return "invalid"

    item = members[0]
    # Priority 3: R20 present → keys.outcome (never duplicate_delivery receipt).
    if item.r20_outcome is not None:
        return item.r20_outcome

    # Priority 4: first terminal receipt without R20.
    assert item.receipt_status is not None
    return item.receipt_status


def _ack_wire_status(status: str) -> str:
    """Project an internal terminal status onto the approved ACK wire literals.

    ``crc_error`` remains the stored receipt status and R20 ``keys.outcome``.
    Application ACK emits the existing literal ``invalid``. Other statuses are
    returned unchanged so unknown values still fail closed in
    ``_require_ack_status``.
    """

    if status == "crc_error":
        return "invalid"
    return status


def _require_ack_status(status: str, identity: tuple[str, str]) -> None:
    if status in APPLICATION_ACK_STATUSES:
        return
    namespace, msg_key = identity
    raise ApplicationAckForbiddenStatus(
        "status "
        f"{status!r} is not an approved application ACK literal "
        f"for identity ({namespace!r}, {msg_key!r})"
    )


def _reject_wire_msg_key_ambiguity(
    decided: list[tuple[str, str, str]],
) -> None:
    by_key: dict[str, set[str]] = {}
    for namespace, msg_key, _status in decided:
        by_key.setdefault(msg_key, set()).add(namespace)
    conflicts = sorted(
        msg_key for msg_key, namespaces in by_key.items() if len(namespaces) > 1
    )
    if not conflicts:
        return
    details = ", ".join(
        f"{msg_key!r} namespaces={sorted(by_key[msg_key])}" for msg_key in conflicts
    )
    raise ApplicationAckWireAmbiguity(
        "approved wire ACK has no msg_key_namespace; "
        f"ambiguous msg_key(s): {details}"
    )
