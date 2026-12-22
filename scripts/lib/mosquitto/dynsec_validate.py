#!/usr/bin/env python3
# Offline Dynamic Security JSON validator for Mosquitto 2.1.2 (SJV contract).
# Read-only: never writes the JSON file. Does not talk to Docker or Mosquitto.
"""Validate a Mosquitto dynamic-security.json against the SJV ACL contract.

Contract sources:
- docs/data-ingestion.md (topic namespace and role intent)
- Mosquitto 2.1.2 Dynamic Security plugin (acltype names, %u on pattern ACLs)

Security model (M1.2a):
- Exactly four required roles with exact ACL allowlists.
- Optional diagnostic role monitor-readonly with an exact read-only ACL.
- Exactly one admin, one collector, one healthcheck client.
- Optional diagnostic client sjv-monitor with client ID mqtt-explorer-sjv-01.
- The diagnostic role and client are both absent, or both present together.
- Client sjv-monitor is never treated as an ESP device.
- Every other non-operational client is an ESP device with exactly role esp-device.
- --expect-user only checks operational usernames; it never weakens checks.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ACL_TYPES = frozenset(
    {
        "publishClientSend",
        "publishClientReceive",
        "subscribeLiteral",
        "subscribePattern",
        "unsubscribeLiteral",
        "unsubscribePattern",
    }
)

DEFAULT_ACL_KEYS = (
    "publishClientSend",
    "publishClientReceive",
    "subscribe",
    "unsubscribe",
)

ROLE_ESP = "esp-device"
ROLE_COLLECTOR = "collector"
ROLE_HEALTH = "healthcheck"
ROLE_ADMIN = "dynsec-admin"
ROLE_MONITOR = "monitor-readonly"
CLIENT_MONITOR = "sjv-monitor"
CLIENTID_MONITOR = "mqtt-explorer-sjv-01"
ALLOWED_ROLES = frozenset({ROLE_ESP, ROLE_COLLECTOR, ROLE_HEALTH, ROLE_ADMIN, ROLE_MONITOR})
REQUIRED_ROLES = (ROLE_ESP, ROLE_COLLECTOR, ROLE_HEALTH, ROLE_ADMIN)

STOCK_ROLE_NAMES = frozenset(
    {
        "admin",
        "client",
        "topic-observe",
        "broker-admin",
        "super-admin",
        "sys-observe",
        "sys-notify",
    }
)

UPLINK = ("telegrams", "readings", "telemetry", "events", "heartbeat", "status")

OPERATIONAL_CLIENT_ROLES = {
    "admin": ROLE_ADMIN,
    "collector": ROLE_COLLECTOR,
    "healthcheck": ROLE_HEALTH,
}


def _esp_acls() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for leaf in UPLINK:
        out.append(("publishClientSend", f"sjv/v1/dev/%u/{leaf}"))
    for leaf in ("ack", "config"):
        topic = f"sjv/v1/dev/%u/{leaf}"
        out.append(("subscribePattern", topic))
        out.append(("publishClientReceive", topic))
        out.append(("unsubscribePattern", topic))
    return out


def _collector_acls() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for leaf in UPLINK:
        topic = f"sjv/v1/dev/+/{leaf}"
        out.append(("subscribePattern", topic))
        out.append(("publishClientReceive", topic))
        out.append(("unsubscribePattern", topic))
    out.append(("publishClientSend", "sjv/v1/dev/+/ack"))
    return out


def _health_acls() -> list[tuple[str, str]]:
    topic = "$SYS/broker/version"
    return [
        ("subscribeLiteral", topic),
        ("publishClientReceive", topic),
        ("unsubscribeLiteral", topic),
    ]


def _admin_acls() -> list[tuple[str, str]]:
    topic = "$CONTROL/dynamic-security/#"
    return [
        ("publishClientSend", topic),
        ("publishClientReceive", topic),
        ("subscribePattern", topic),
        ("unsubscribePattern", topic),
    ]


def _monitor_acls() -> list[tuple[str, str]]:
    topic = "sjv/v1/dev/esp32-test/telegrams"
    return [
        ("subscribeLiteral", topic),
        ("publishClientReceive", topic),
    ]


EXPECTED_ROLE_ACLS: dict[str, frozenset[tuple[str, str]]] = {
    ROLE_ESP: frozenset(_esp_acls()),
    ROLE_COLLECTOR: frozenset(_collector_acls()),
    ROLE_HEALTH: frozenset(_health_acls()),
    ROLE_ADMIN: frozenset(_admin_acls()),
    ROLE_MONITOR: frozenset(_monitor_acls()),
}


class DynsecValidationError(Exception):
    """One or more contract violations."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("\n".join(errors))


class DuplicateJsonKeyError(ValueError):
    """Raised while parsing when any JSON object repeats a key."""

    def __init__(self, key: str) -> None:
        self.key = key
        # Never include object values (may hold secrets) in the message.
        super().__init__(f"Duplicate JSON object key {key!r}")


def _reject_duplicate_object_keys(pairs: list[tuple[Any, Any]]) -> dict[str, Any]:
    """object_pairs_hook: build a dict and fail on the first repeated key.

    Applies to every JSON object at every nesting level. This closes the
    mismatch where Python json.loads keeps the last duplicate value while
    Mosquitto 2.1.2 cJSON_GetObjectItem keeps the first.
    """
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise DuplicateJsonKeyError(str(key))
        out[key] = value
    return out


def loads_dynsec_json(text: str) -> Any:
    """Parse JSON and reject duplicate object keys before semantic checks."""
    return json.loads(text, object_pairs_hook=_reject_duplicate_object_keys)


def _err(errors: list[str], message: str) -> None:
    errors.append(message)


def _as_object(value: Any, label: str, errors: list[str]) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        _err(errors, f"{label} must be a JSON object.")
        return None
    return value


def _as_array(value: Any, label: str, errors: list[str]) -> list[Any] | None:
    if not isinstance(value, list):
        _err(errors, f"{label} must be a JSON array.")
        return None
    return value


def _normalize_acl_entries(
    role_name: str, acls_raw: Any, errors: list[str]
) -> set[tuple[str, str, bool]]:
    entries: set[tuple[str, str, bool]] = set()
    seen_keys: dict[tuple[str, str], bool] = {}
    acls = _as_array(acls_raw, f"roles[{role_name!r}].acls", errors)
    if acls is None:
        return entries
    for index, item in enumerate(acls):
        label = f"roles[{role_name!r}].acls[{index}]"
        obj = _as_object(item, label, errors)
        if obj is None:
            continue
        acltype = obj.get("acltype")
        topic = obj.get("topic")
        allow = obj.get("allow")
        if not isinstance(acltype, str) or acltype not in ACL_TYPES:
            _err(errors, f"{label}: invalid acltype {acltype!r}.")
            continue
        if not isinstance(topic, str) or not topic:
            _err(errors, f"{label}: topic must be a non-empty string.")
            continue
        if not isinstance(allow, bool):
            _err(errors, f"{label}: allow must be a boolean.")
            continue
        if "priority" in obj and not isinstance(obj["priority"], int):
            _err(errors, f"{label}: priority must be an integer when present.")
        key = (acltype, topic)
        if key in seen_keys:
            if seen_keys[key] != allow:
                _err(
                    errors,
                    f"{label}: conflicting ACL for {acltype} topic {topic!r}.",
                )
            else:
                _err(
                    errors,
                    f"{label}: duplicate ACL for {acltype} topic {topic!r}.",
                )
            continue
        seen_keys[key] = allow
        entries.add((acltype, topic, allow))
    return entries


def _validate_default_acl(tree: dict[str, Any], errors: list[str]) -> None:
    raw = tree.get("defaultACLAccess")
    if raw is None:
        _err(errors, "Missing defaultACLAccess.")
        return
    obj = _as_object(raw, "defaultACLAccess", errors)
    if obj is None:
        return
    for key in DEFAULT_ACL_KEYS:
        if key not in obj:
            _err(errors, f"defaultACLAccess missing {key}.")
            continue
        if obj[key] is not False:
            _err(errors, f"defaultACLAccess.{key} must be false (deny).")
    unexpected = set(obj) - set(DEFAULT_ACL_KEYS)
    for key in sorted(unexpected):
        _err(errors, f"defaultACLAccess has unexpected field {key!r}.")


def _validate_roles(tree: dict[str, Any], errors: list[str]) -> dict[str, set[tuple[str, str, bool]]]:
    roles_out: dict[str, set[tuple[str, str, bool]]] = {}
    roles_raw = tree.get("roles")
    if roles_raw is None:
        _err(errors, "Missing roles array.")
        return roles_out
    roles = _as_array(roles_raw, "roles", errors)
    if roles is None:
        return roles_out

    seen_names: set[str] = set()
    for index, item in enumerate(roles):
        label = f"roles[{index}]"
        obj = _as_object(item, label, errors)
        if obj is None:
            continue
        name = obj.get("rolename")
        if not isinstance(name, str) or not name:
            _err(errors, f"{label}: rolename must be a non-empty string.")
            continue
        if name in seen_names:
            _err(errors, f"Duplicate role {name!r}.")
            continue
        seen_names.add(name)
        if name not in ALLOWED_ROLES:
            if name in STOCK_ROLE_NAMES:
                _err(errors, f"Stock role {name!r} is not allowed in SJV dynsec JSON.")
            else:
                _err(
                    errors,
                    f"Role {name!r} is not allowed; only {sorted(ALLOWED_ROLES)} are permitted.",
                )
            # Still parse ACLs so duplicate/invalid ACL errors surface, but do not
            # treat the role as a valid allowlisted role for client assignment.
            _normalize_acl_entries(name, obj.get("acls", []), errors)
            continue
        acls = _normalize_acl_entries(name, obj.get("acls", []), errors)
        roles_out[name] = acls

    for required in REQUIRED_ROLES:
        if required not in roles_out:
            _err(errors, f"Missing required role {required!r}.")
            continue
        expected = EXPECTED_ROLE_ACLS[required]
        actual_allow = {(t, topic) for (t, topic, allow) in roles_out[required] if allow}
        actual_deny = {(t, topic) for (t, topic, allow) in roles_out[required] if not allow}
        if actual_deny:
            _err(
                errors,
                f"Role {required!r} must not contain deny ACL entries "
                f"(defaults already deny): {sorted(actual_deny)!r}.",
            )
        missing = expected - actual_allow
        extra = actual_allow - expected
        for item in sorted(missing):
            _err(errors, f"Role {required!r} missing ACL {item[0]} {item[1]!r}.")
        for item in sorted(extra):
            _err(errors, f"Role {required!r} has unexpected ACL {item[0]} {item[1]!r}.")

    if ROLE_MONITOR in roles_out:
        expected = EXPECTED_ROLE_ACLS[ROLE_MONITOR]
        actual_allow = {(t, topic) for (t, topic, allow) in roles_out[ROLE_MONITOR] if allow}
        actual_deny = {(t, topic) for (t, topic, allow) in roles_out[ROLE_MONITOR] if not allow}
        if actual_deny:
            _err(
                errors,
                f"Role {ROLE_MONITOR!r} must not contain deny ACL entries "
                f"(defaults already deny): {sorted(actual_deny)!r}.",
            )
        missing = expected - actual_allow
        extra = actual_allow - expected
        for item in sorted(missing):
            _err(errors, f"Role {ROLE_MONITOR!r} missing ACL {item[0]} {item[1]!r}.")
        for item in sorted(extra):
            _err(errors, f"Role {ROLE_MONITOR!r} has unexpected ACL {item[0]} {item[1]!r}.")

    return roles_out


def _client_role_names(client: dict[str, Any], label: str, errors: list[str]) -> list[str]:
    roles_raw = client.get("roles", [])
    if roles_raw is None:
        roles_raw = []
    roles = _as_array(roles_raw, f"{label}.roles", errors)
    if roles is None:
        return []
    names: list[str] = []
    for index, item in enumerate(roles):
        rlabel = f"{label}.roles[{index}]"
        obj = _as_object(item, rlabel, errors)
        if obj is None:
            continue
        name = obj.get("rolename")
        if not isinstance(name, str) or not name:
            _err(errors, f"{rlabel}: rolename must be a non-empty string.")
            continue
        names.append(name)
    return names


def _holders_of(by_user: dict[str, dict[str, Any]], role: str) -> list[str]:
    return [name for name, info in by_user.items() if role in info["roles"]]


def _validate_clients(
    tree: dict[str, Any],
    role_names: set[str],
    errors: list[str],
    expected_users: dict[str, str] | None,
) -> None:
    clients_raw = tree.get("clients")
    if clients_raw is None:
        _err(errors, "Missing clients array.")
        return
    clients = _as_array(clients_raw, "clients", errors)
    if clients is None:
        return

    by_user: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(clients):
        label = f"clients[{index}]"
        obj = _as_object(item, label, errors)
        if obj is None:
            continue
        username = obj.get("username")
        if not isinstance(username, str) or not username:
            _err(errors, f"{label}: username must be a non-empty string.")
            continue
        if username in by_user:
            _err(errors, f"Duplicate client {username!r}.")
            continue
        if username == "democlient":
            _err(errors, "Client democlient is forbidden.")
        if "password" in obj:
            # Never print the password value.
            _err(
                errors,
                f"Client {username!r} must not include a plaintext password field; "
                f"use encoded_password only.",
            )
        encoded = obj.get("encoded_password")
        if not isinstance(encoded, str) or not encoded:
            _err(errors, f"Client {username!r} must have a non-empty encoded_password.")
        elif encoded.startswith("set_") or " " in encoded:
            _err(errors, f"Client {username!r} encoded_password looks invalid.")
        assigned = _client_role_names(obj, label, errors)
        for role in assigned:
            if role in STOCK_ROLE_NAMES:
                _err(errors, f"Client {username!r} must not use stock role {role!r}.")
            elif role not in ALLOWED_ROLES:
                _err(
                    errors,
                    f"Client {username!r} references disallowed role {role!r}.",
                )
            elif role not in role_names:
                _err(errors, f"Client {username!r} references unknown role {role!r}.")
        groups = obj.get("groups")
        if groups:
            _err(errors, f"Client {username!r} must not belong to groups in M1.2a.")
        by_user[username] = {"roles": assigned, "raw": obj}

    # Always enforce exactly one holder per operational role, with that single role.
    operational_usernames: dict[str, str] = {}
    for kind, wanted_role in OPERATIONAL_CLIENT_ROLES.items():
        holders = _holders_of(by_user, wanted_role)
        if not holders:
            _err(errors, f"No client is assigned role {wanted_role!r} ({kind}).")
            continue
        if len(holders) > 1:
            _err(
                errors,
                f"Role {wanted_role!r} is assigned to multiple clients: {holders!r}.",
            )
        for holder in holders:
            assigned = by_user[holder]["roles"]
            if assigned != [wanted_role]:
                _err(
                    errors,
                    f"Client {holder!r} must have exactly role {wanted_role!r}, "
                    f"got {assigned!r}.",
                )
        if len(holders) == 1 and by_user[holders[0]]["roles"] == [wanted_role]:
            operational_usernames[kind] = holders[0]

    # Optional username expectation: names only; security checks above always run.
    if expected_users:
        for kind, username in expected_users.items():
            wanted_role = OPERATIONAL_CLIENT_ROLES[kind]
            if username not in by_user:
                _err(errors, f"Missing operational client for {kind}: {username!r}.")
                continue
            actual = operational_usernames.get(kind)
            if actual is not None and actual != username:
                _err(
                    errors,
                    f"Operational {kind} client must be {username!r}, found {actual!r}.",
                )
            elif wanted_role not in by_user[username]["roles"]:
                _err(
                    errors,
                    f"Client {username!r} must have exactly role {wanted_role!r}, "
                    f"got {by_user[username]['roles']!r}.",
                )

    operational_names = set(operational_usernames.values())
    if expected_users:
        # Prefer expected names when resolving the operational set for ESP checks,
        # even if uniqueness errors were already reported above.
        for kind, username in expected_users.items():
            if username in by_user:
                operational_names.add(username)

    monitor_occurrences = 0
    for item in clients:
        if isinstance(item, dict) and item.get("username") == CLIENT_MONITOR:
            monitor_occurrences += 1

    monitor_holders = _holders_of(by_user, ROLE_MONITOR)
    diagnostic_present = (
        ROLE_MONITOR in role_names
        or monitor_occurrences > 0
        or CLIENT_MONITOR in by_user
        or bool(monitor_holders)
    )
    if diagnostic_present:
        if ROLE_MONITOR not in role_names:
            _err(errors, f"Diagnostic client requires role {ROLE_MONITOR!r}.")
        if CLIENT_MONITOR not in by_user:
            _err(errors, f"Role {ROLE_MONITOR!r} requires client {CLIENT_MONITOR!r}.")
        if monitor_holders != [CLIENT_MONITOR]:
            _err(
                errors,
                f"Role {ROLE_MONITOR!r} must be assigned only to {CLIENT_MONITOR!r}, "
                f"got {monitor_holders!r}.",
            )
        if CLIENT_MONITOR in by_user:
            assigned = by_user[CLIENT_MONITOR]["roles"]
            if assigned != [ROLE_MONITOR]:
                _err(
                    errors,
                    f"Client {CLIENT_MONITOR!r} must have exactly role {ROLE_MONITOR!r}, "
                    f"got {assigned!r}.",
                )
            if ROLE_ESP in assigned:
                _err(
                    errors,
                    f"Client {CLIENT_MONITOR!r} must not use role {ROLE_ESP!r}.",
                )
            clientid = by_user[CLIENT_MONITOR]["raw"].get("clientid")
            if clientid != CLIENTID_MONITOR:
                _err(
                    errors,
                    f"Client {CLIENT_MONITOR!r} must use client ID {CLIENTID_MONITOR!r}.",
                )
        # Reserved diagnostic username is never an ESP device, even when checks fail.
        operational_names.add(CLIENT_MONITOR)

    for username, info in by_user.items():
        if username == CLIENT_MONITOR or username in operational_names:
            continue
        assigned = info["roles"]
        if not assigned:
            _err(
                errors,
                f"Client {username!r} has no roles; non-operational clients must be "
                f"ESP devices with exactly role {ROLE_ESP!r}.",
            )
        elif assigned != [ROLE_ESP]:
            _err(
                errors,
                f"Client {username!r} must be an ESP device with exactly role "
                f"{ROLE_ESP!r}, got {assigned!r}.",
            )


def _validate_groups(tree: dict[str, Any], errors: list[str]) -> None:
    if "anonymousGroup" in tree and tree["anonymousGroup"]:
        _err(errors, "anonymousGroup must not be set.")
    groups = tree.get("groups")
    if groups is None:
        return
    arr = _as_array(groups, "groups", errors)
    if arr is None:
        return
    if arr:
        _err(errors, "groups must be empty for the SJV M1.2a contract.")


def validate_dynsec_document(
    tree: Any,
    *,
    expected_users: dict[str, str] | None = None,
) -> list[str]:
    """Return a list of error strings; empty means PASS."""
    errors: list[str] = []
    root = _as_object(tree, "document", errors)
    if root is None:
        return errors
    _validate_default_acl(root, errors)
    roles = _validate_roles(root, errors)
    _validate_groups(root, errors)
    _validate_clients(root, set(roles), errors, expected_users)
    return errors


def validate_dynsec_file(
    path: Path,
    *,
    expected_users: dict[str, str] | None = None,
) -> list[str]:
    errors: list[str] = []
    if not path.exists():
        return [f"Missing file: {path}"]
    if path.is_symlink():
        return [f"Refusing symlink: {path}"]
    if not path.is_file():
        return [f"Not a regular file: {path}"]
    raw = path.read_bytes()
    if len(raw) == 0:
        return [f"Empty file: {path}"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return [f"File is not valid UTF-8: {path}"]
    try:
        tree = loads_dynsec_json(text)
    except DuplicateJsonKeyError as exc:
        # Fail before semantic validation. Key name only — never dump values.
        return [f"Duplicate JSON object key {exc.key!r} in {path}."]
    except json.JSONDecodeError as exc:
        return [f"Invalid JSON in {path}: {exc.msg} at line {exc.lineno} column {exc.colno}"]
    return validate_dynsec_document(tree, expected_users=expected_users)


def _parse_expect_users(values: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise SystemExit(f"Invalid --expect-user {item!r}; use kind=username")
        kind, username = item.split("=", 1)
        if kind not in OPERATIONAL_CLIENT_ROLES:
            raise SystemExit(
                f"Unknown --expect-user kind {kind!r}; "
                f"use admin, collector, or healthcheck"
            )
        if not username:
            raise SystemExit(f"Empty username for --expect-user {kind}")
        out[kind] = username
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a Mosquitto 2.1.2 dynamic-security.json against the SJV contract."
    )
    parser.add_argument("path", type=Path, help="Path to dynamic-security.json")
    parser.add_argument(
        "--expect-user",
        action="append",
        default=[],
        metavar="KIND=USERNAME",
        help="Optional operational client username check (admin=…, collector=…, healthcheck=…). "
        "Never pass passwords. Does not weaken role or ACL checks.",
    )
    args = parser.parse_args(argv)
    expected = _parse_expect_users(args.expect_user) if args.expect_user else None
    if expected is not None and set(expected) != set(OPERATIONAL_CLIENT_ROLES):
        missing = set(OPERATIONAL_CLIENT_ROLES) - set(expected)
        if missing:
            print(
                f"When using --expect-user, provide all of admin, collector, healthcheck "
                f"(missing: {sorted(missing)})",
                file=sys.stderr,
            )
            return 2

    before = None
    if args.path.is_file() and not args.path.is_symlink():
        before = args.path.read_bytes()

    errors = validate_dynsec_file(args.path, expected_users=expected)

    if before is not None and args.path.read_bytes() != before:
        errors.append(f"Validator modified the file (bug): {args.path}")

    if errors:
        for message in errors:
            print(message, file=sys.stderr)
        print(f"FAIL: {len(errors)} problem(s) in {args.path}", file=sys.stderr)
        return 1
    print(f"PASS: {args.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
