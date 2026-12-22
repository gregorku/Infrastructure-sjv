#!/usr/bin/env python3
# MQTT Dynamic Security client management for ESP receivers.
# Talks only to $CONTROL/dynamic-security/v1 on the internal broker.
# Never prints passwords, hashes, or ACL contents.
"""Manage ESP Dynsec clients through the Mosquitto 2.1.2 control API.

Request JSON is published to $CONTROL/dynamic-security/v1.
The broker replies on $CONTROL/dynamic-security/v1/response with:
  {"responses":[{"command":"...","correlationData":"..."}]} on success
  {"responses":[{"command":"...","error":"...","correlationData":"..."}]} on failure

Mosquitto 2.1.2 echoes correlationData only when the command included it.
A reply is accepted only when correlationData matches the current request.
MQTT PUBACK is not treated as command success.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import time
from typing import Any, Protocol

CONTROL_TOPIC = "$CONTROL/dynamic-security/v1"
RESPONSE_TOPIC = "$CONTROL/dynamic-security/v1/response"
BROKER_HOST = "sjv-mosquitto"
BROKER_PORT = 1883
ROLE_ESP = "esp-device"
ROLE_ESP_PRIORITY = -1
ADMIN_CLIENT_ID = "sjv-mqtt-users"
DEFAULT_TIMEOUT_S = 10.0

# One MQTT topic level. Matches the documented devices.code constraint.
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PASSWORD_RE = re.compile(r"^[A-Za-z0-9_-]{32,}$")
PROTECTED_NAMES = frozenset({"sjv-admin", "sjv-collector", "sjv-healthcheck", "sjv-monitor"})

FORBIDDEN_COMMANDS = frozenset(
    {
        "createRole",
        "deleteRole",
        "modifyRole",
        "addRoleACL",
        "removeRoleACL",
        "setDefaultACLAccess",
        "createGroup",
        "deleteGroup",
        "modifyGroup",
        "removeClientRole",
        "modifyClient",
    }
)


class DynsecUsersError(Exception):
    """Safe error: the message must never include secrets."""


class DynsecApiError(DynsecUsersError):
    """The broker processed the command and returned a Dynsec error."""


class DynsecTransportError(DynsecUsersError):
    """Timeout, disconnect, PUBACK failure, or an unusable control reply."""


class DynsecTransport(Protocol):
    def request(self, command: dict[str, Any]) -> dict[str, Any]:
        """Send one Dynsec command and return the matching response object."""


def generate_password() -> str:
    """Return a CSPRNG password compatible with Mosquitto and stdin JSON."""
    value = secrets.token_urlsafe(32)
    if not PASSWORD_RE.fullmatch(value):
        raise DynsecUsersError("Generated password is not usable.")
    return value


def validate_username(username: str) -> str:
    if not isinstance(username, str) or username == "":
        raise DynsecUsersError("Username is empty.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in username):
        raise DynsecUsersError("Username contains a control character.")
    if any(ch in username for ch in ("/", "+", "#", " ", "\t")):
        raise DynsecUsersError("Username contains a forbidden character.")
    if not USERNAME_RE.fullmatch(username):
        raise DynsecUsersError("Username is not a valid MQTT device name.")
    return username


def protected_set(names: list[str] | None) -> set[str]:
    out = set(PROTECTED_NAMES)
    if names:
        for name in names:
            if not isinstance(name, str) or not name:
                raise DynsecUsersError("Protected account name is invalid.")
            out.add(name)
    return out


def is_protected(username: str, protected: set[str]) -> bool:
    return username in protected or username.casefold() in {item.casefold() for item in protected}


def _role_entries(client: dict[str, Any]) -> list[tuple[str, int]]:
    roles = client.get("roles", [])
    if roles is None:
        roles = []
    if not isinstance(roles, list):
        raise DynsecUsersError("Client roles are not a list.")
    entries: list[tuple[str, int]] = []
    for item in roles:
        if not isinstance(item, dict):
            raise DynsecUsersError("Client role entry is invalid.")
        name = item.get("rolename")
        if not isinstance(name, str) or not name:
            raise DynsecUsersError("Client role name is invalid.")
        # Mosquitto 2.1.2 omits priority when it is the default -1.
        priority = item.get("priority", ROLE_ESP_PRIORITY)
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise DynsecUsersError("Client role priority is invalid.")
        entries.append((name, priority))
    return entries


def _role_names(client: dict[str, Any]) -> list[str]:
    return [name for name, _priority in _role_entries(client)]


def _has_esp_role(client: dict[str, Any]) -> bool:
    return _role_entries(client) == [(ROLE_ESP, ROLE_ESP_PRIORITY)]


def _client_disabled(client: dict[str, Any]) -> bool:
    if "disabled" not in client:
        return False
    value = client.get("disabled")
    if not isinstance(value, bool):
        raise DynsecUsersError("Client disabled flag is invalid.")
    return value


def _require_esp_client(client: dict[str, Any], username: str, protected: set[str]) -> dict[str, Any]:
    found = client.get("username")
    if found != username:
        raise DynsecUsersError("Dynsec client username does not match the request.")
    if is_protected(username, protected):
        raise DynsecUsersError(f"Account {username!r} is a protected operational account.")
    if client.get("clientid") != username:
        raise DynsecUsersError("ESP account client id does not match the username.")
    if not _has_esp_role(client):
        raise DynsecUsersError(f"Account {username!r} is not an ESP client with role {ROLE_ESP}.")
    groups = client.get("groups", [])
    if groups:
        raise DynsecUsersError(f"Account {username!r} belongs to a group and is refused.")
    return client


def _public_state(client: dict[str, Any]) -> str:
    return "disabled" if _client_disabled(client) else "enabled"


def new_correlation_data() -> str:
    return secrets.token_urlsafe(18)


def _expect_success(response: dict[str, Any], command: str) -> dict[str, Any]:
    if not isinstance(response, dict):
        raise DynsecTransportError("Dynsec response is not an object.")
    got = response.get("command")
    if got != command:
        raise DynsecTransportError("Dynsec response command does not match the request.")
    error = response.get("error")
    if error is not None:
        if not isinstance(error, str) or not error:
            raise DynsecTransportError("Dynsec error field is invalid.")
        raise DynsecApiError(error)
    return response


def correlated_response(
    payload: bytes,
    command: str,
    correlation: str,
) -> dict[str, Any] | None:
    """Return the matching Dynsec result, or None when the payload is stale.

    A missing or different correlationData is ignored. A payload that carries
    this request's correlationData must be a single matching command result.
    """
    if not correlation:
        raise DynsecTransportError("Dynsec correlationData is missing.")
    try:
        text = payload.decode("utf-8")
        tree = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(tree, dict):
        return None
    responses = tree.get("responses")
    if not isinstance(responses, list):
        return None
    matched: list[dict[str, Any]] = []
    for item in responses:
        if not isinstance(item, dict):
            continue
        got = item.get("correlationData")
        if got == correlation:
            matched.append(item)
    if not matched:
        return None
    if len(responses) != 1 or len(matched) != 1:
        raise DynsecTransportError("Dynsec response must contain exactly one result.")
    return _expect_success(matched[0], command)


def _command(transport: DynsecTransport, payload: dict[str, Any]) -> dict[str, Any]:
    name = payload.get("command")
    if not isinstance(name, str) or not name:
        raise DynsecUsersError("Dynsec command name is missing.")
    if name == "addClientRole" or name in FORBIDDEN_COMMANDS:
        raise DynsecUsersError("Refusing a Dynsec command that changes roles or ACL.")
    response = transport.request(payload)
    return _expect_success(response, name)


def _assign_esp_role(transport: DynsecTransport, username: str) -> None:
    """Assign only the fixed ESP role. Callers cannot choose the role or ACL."""
    validate_username(username)
    response = transport.request(
        {
            "command": "addClientRole",
            "username": username,
            "rolename": ROLE_ESP,
            "priority": ROLE_ESP_PRIORITY,
        }
    )
    _expect_success(response, "addClientRole")


def get_client(transport: DynsecTransport, username: str) -> dict[str, Any] | None:
    try:
        response = _command(transport, {"command": "getClient", "username": username})
    except DynsecApiError as exc:
        if str(exc) == "Client not found":
            return None
        raise
    data = response.get("data")
    if not isinstance(data, dict):
        raise DynsecUsersError("getClient response is missing data.")
    client = data.get("client")
    if not isinstance(client, dict):
        raise DynsecUsersError("getClient response is missing the client object.")
    return client


def list_accounts(transport: DynsecTransport, protected: set[str]) -> dict[str, Any]:
    response = _command(
        transport,
        {"command": "listClients", "verbose": True, "count": -1, "offset": 0},
    )
    data = response.get("data")
    if not isinstance(data, dict):
        raise DynsecUsersError("listClients response is missing data.")
    clients = data.get("clients")
    if not isinstance(clients, list):
        raise DynsecUsersError("listClients response is missing clients.")
    total = data.get("totalCount")
    if not isinstance(total, int) or total != len(clients):
        raise DynsecUsersError("listClients response count is incomplete.")
    esp: list[dict[str, str]] = []
    held: list[dict[str, str]] = []
    for item in clients:
        if not isinstance(item, dict):
            raise DynsecUsersError("listClients returned a non-object client.")
        username = item.get("username")
        if not isinstance(username, str) or not username:
            raise DynsecUsersError("listClients returned a client without a username.")
        # Drop any unexpected secret fields from the public listing.
        if "password" in item or "encoded_password" in item or "salt" in item:
            raise DynsecUsersError("listClients response contained a secret field.")
        if is_protected(username, protected):
            held.append({"username": username, "state": _public_state(item)})
            continue
        _require_esp_client(item, username, protected)
        esp.append({"username": username, "state": _public_state(item)})
    esp.sort(key=lambda row: row["username"])
    held.sort(key=lambda row: row["username"])
    return {"ok": True, "op": "list", "esp": esp, "protected": held}


def _owned_create_client(
    client: dict[str, Any],
    username: str,
    protected: set[str],
    *,
    role_assigned: bool,
    role_unknown: bool,
) -> bool:
    if client.get("username") != username:
        return False
    if is_protected(username, protected):
        return False
    if client.get("clientid") != username:
        return False
    groups = client.get("groups", [])
    if groups:
        return False
    try:
        entries = _role_entries(client)
    except DynsecUsersError:
        return False
    if role_unknown:
        return entries in ([], [(ROLE_ESP, ROLE_ESP_PRIORITY)])
    if role_assigned:
        return entries == [(ROLE_ESP, ROLE_ESP_PRIORITY)]
    return entries == []


def _compensate_created(
    transport: DynsecTransport,
    username: str,
    protected: set[str],
    *,
    role_assigned: bool,
    role_unknown: bool,
) -> None:
    try:
        leftover = get_client(transport, username)
    except DynsecUsersError as exc:
        raise DynsecUsersError(
            "ESP account state is unknown after a failed create."
        ) from exc
    if leftover is None:
        return
    if not _owned_create_client(
        leftover,
        username,
        protected,
        role_assigned=role_assigned,
        role_unknown=role_unknown,
    ):
        raise DynsecUsersError(
            "ESP account state is unknown after a failed create."
        )
    try:
        _command(transport, {"command": "deleteClient", "username": username})
    except DynsecApiError as exc:
        if str(exc) != "Client not found":
            raise DynsecUsersError(
                "Partial ESP account could not be removed after a failed create."
            ) from exc
    except DynsecUsersError as exc:
        raise DynsecUsersError(
            "Partial ESP account could not be removed after a failed create."
        ) from exc
    try:
        remaining = get_client(transport, username)
    except DynsecUsersError as exc:
        raise DynsecUsersError(
            "ESP account state is unknown after a failed create."
        ) from exc
    if remaining is not None:
        raise DynsecUsersError("Partial ESP account is still present after compensation.")


def add_account(
    transport: DynsecTransport,
    username: str,
    password: str,
    protected: set[str],
) -> dict[str, Any]:
    validate_username(username)
    if is_protected(username, protected):
        raise DynsecUsersError(f"Account {username!r} is a protected operational account.")
    if not isinstance(password, str) or not PASSWORD_RE.fullmatch(password):
        raise DynsecUsersError("ESP password is missing or unusable.")
    created = False
    unknown_outcome = False
    role_assigned = False
    role_unknown = False
    if get_client(transport, username) is not None:
        raise DynsecUsersError("Client already exists")
    try:
        try:
            _command(
                transport,
                {
                    "command": "createClient",
                    "username": username,
                    "password": password,
                    "clientid": username,
                },
            )
            created = True
        except DynsecApiError:
            created = False
            unknown_outcome = False
            raise
        except DynsecUsersError:
            created = False
            unknown_outcome = True
            raise
        client = get_client(transport, username)
        if client is None:
            raise DynsecUsersError("Created ESP account was not found.")
        if not _owned_create_client(
            client,
            username,
            protected,
            role_assigned=False,
            role_unknown=False,
        ):
            raise DynsecUsersError("Created ESP account does not match this create operation.")
        if _client_disabled(client):
            raise DynsecUsersError("Created ESP account is disabled.")
        try:
            _assign_esp_role(transport, username)
            role_assigned = True
        except DynsecApiError:
            role_assigned = False
            role_unknown = False
            raise
        except DynsecUsersError:
            role_assigned = False
            role_unknown = True
            raise
        client = get_client(transport, username)
        if client is None:
            raise DynsecUsersError("Created ESP account was not found.")
        _require_esp_client(client, username, protected)
        if _client_disabled(client):
            raise DynsecUsersError("Created ESP account is disabled.")
    except Exception as exc:
        if created or unknown_outcome:
            try:
                _compensate_created(
                    transport,
                    username,
                    protected,
                    role_assigned=role_assigned,
                    role_unknown=role_unknown or unknown_outcome,
                )
            except DynsecUsersError as compensation_error:
                raise compensation_error from exc
        raise
    return {"ok": True, "op": "add", "username": username, "state": "enabled"}


def _load_esp(transport: DynsecTransport, username: str, protected: set[str]) -> dict[str, Any]:
    validate_username(username)
    if is_protected(username, protected):
        raise DynsecUsersError(f"Account {username!r} is a protected operational account.")
    client = get_client(transport, username)
    if client is None:
        raise DynsecUsersError("Client not found")
    return _require_esp_client(client, username, protected)


def disable_account(transport: DynsecTransport, username: str, protected: set[str]) -> dict[str, Any]:
    _load_esp(transport, username, protected)
    _command(transport, {"command": "disableClient", "username": username})
    client = get_client(transport, username)
    if client is None:
        raise DynsecUsersError("ESP account disappeared after disable.")
    _require_esp_client(client, username, protected)
    if not _client_disabled(client):
        raise DynsecUsersError("ESP account is not disabled after disableClient.")
    return {"ok": True, "op": "disable", "username": username, "state": "disabled"}


def enable_account(transport: DynsecTransport, username: str, protected: set[str]) -> dict[str, Any]:
    _load_esp(transport, username, protected)
    _command(transport, {"command": "enableClient", "username": username})
    client = get_client(transport, username)
    if client is None:
        raise DynsecUsersError("ESP account disappeared after enable.")
    _require_esp_client(client, username, protected)
    if _client_disabled(client):
        raise DynsecUsersError("ESP account is still disabled after enableClient.")
    return {"ok": True, "op": "enable", "username": username, "state": "enabled"}


def set_password(
    transport: DynsecTransport,
    username: str,
    password: str,
    protected: set[str],
) -> dict[str, Any]:
    _load_esp(transport, username, protected)
    if not isinstance(password, str) or not PASSWORD_RE.fullmatch(password):
        raise DynsecUsersError("ESP password is missing or unusable.")
    _command(
        transport,
        {"command": "setClientPassword", "username": username, "password": password},
    )
    client = get_client(transport, username)
    if client is None:
        raise DynsecUsersError("ESP account disappeared after password change.")
    _require_esp_client(client, username, protected)
    return {"ok": True, "op": "password", "username": username, "state": _public_state(client)}


def remove_account(transport: DynsecTransport, username: str, protected: set[str]) -> dict[str, Any]:
    _load_esp(transport, username, protected)
    _command(transport, {"command": "deleteClient", "username": username})
    if get_client(transport, username) is not None:
        raise DynsecUsersError("ESP account is still present after deleteClient.")
    return {"ok": True, "op": "remove", "username": username}


def execute_request(transport: DynsecTransport, request: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(request, dict):
        raise DynsecUsersError("Request is not an object.")
    for key in ("role", "rolename", "roles", "acl", "acls"):
        if key in request:
            raise DynsecUsersError("Admin request must not choose a role or ACL.")
    op = request.get("op")
    protected = protected_set(request.get("protected") if isinstance(request.get("protected"), list) else None)
    if op == "list":
        return list_accounts(transport, protected)
    username = request.get("username")
    if not isinstance(username, str):
        raise DynsecUsersError("Username is missing.")
    if op == "add":
        password = request.get("client_password")
        if not isinstance(password, str):
            raise DynsecUsersError("ESP password is missing or unusable.")
        return add_account(transport, username, password, protected)
    if op == "disable":
        return disable_account(transport, username, protected)
    if op == "enable":
        return enable_account(transport, username, protected)
    if op == "password":
        password = request.get("client_password")
        if not isinstance(password, str):
            raise DynsecUsersError("ESP password is missing or unusable.")
        return set_password(transport, username, password, protected)
    if op == "remove":
        return remove_account(transport, username, protected)
    raise DynsecUsersError("Unknown operation.")


def parse_response_payload(payload: bytes, command: str, correlation: str) -> dict[str, Any]:
    matched = correlated_response(payload, command, correlation)
    if matched is None:
        raise DynsecTransportError("Dynsec response correlationData does not match the request.")
    return matched


class LiveMqttTransport:
    """paho-mqtt 2.2.0 transport. Imported only inside the admin container."""

    def __init__(
        self,
        username: str,
        password: str,
        *,
        host: str = BROKER_HOST,
        port: int = BROKER_PORT,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        if host != BROKER_HOST or port != BROKER_PORT:
            raise DynsecUsersError("Admin transport may connect only to sjv-mosquitto:1883.")
        if not username or not password:
            raise DynsecUsersError("Admin credentials are missing.")
        self._username = username
        self._password = password
        self._timeout_s = timeout_s
        self._client = None
        self._inbox: list[bytes] = []
        self._connected = False
        self._subscribed = False
        self._connect_error = ""

    def connect(self) -> None:
        try:
            from paho.mqtt.client import CallbackAPIVersion, Client
            from paho.mqtt.enums import MQTTProtocolVersion
        except ImportError as exc:
            raise DynsecUsersError("paho-mqtt is not available in the admin process.") from exc

        client = Client(
            CallbackAPIVersion.VERSION2,
            client_id=ADMIN_CLIENT_ID,
            clean_session=True,
            protocol=MQTTProtocolVersion.MQTTv311,
        )
        client.username_pw_set(self._username, self._password)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        client.on_subscribe = self._on_subscribe
        self._client = client
        try:
            client.connect(BROKER_HOST, BROKER_PORT, keepalive=30)
        except OSError as exc:
            raise DynsecTransportError("Internal MQTT broker is unavailable.") from exc
        client.loop_start()
        deadline = time.monotonic() + self._timeout_s
        while time.monotonic() < deadline:
            if self._connect_error:
                self.close()
                raise DynsecUsersError(self._connect_error)
            if self._connected:
                break
            time.sleep(0.05)
        else:
            self.close()
            raise DynsecUsersError("Timed out connecting to the internal MQTT broker.")
        result, _mid = client.subscribe(RESPONSE_TOPIC, qos=1)
        if result != 0:
            self.close()
            raise DynsecUsersError("Unable to subscribe to the Dynsec response topic.")
        deadline = time.monotonic() + self._timeout_s
        while time.monotonic() < deadline:
            if self._connect_error:
                self.close()
                raise DynsecUsersError(self._connect_error)
            if self._subscribed:
                return
            if not self._connected:
                self.close()
                raise DynsecUsersError("Admin MQTT connection was lost.")
            time.sleep(0.05)
        self.close()
        raise DynsecUsersError("Timed out subscribing to the Dynsec response topic.")

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:  # noqa: ANN001
        del client, userdata, flags, properties
        failed = getattr(reason_code, "is_failure", None)
        if failed is True or (failed is None and int(reason_code) != 0):
            self._connect_error = "Admin MQTT connection was refused."
            return
        self._connected = True

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None) -> None:  # noqa: ANN001
        del client, userdata, flags, reason_code, properties
        self._connected = False
        self._subscribed = False

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties=None) -> None:  # noqa: ANN001
        del client, userdata, mid, properties
        if not reason_codes:
            self._connect_error = "Dynsec response subscription was refused."
            return
        reason = reason_codes[0]
        if getattr(reason, "is_failure", False):
            self._connect_error = "Dynsec response subscription was refused."
            return
        self._subscribed = True

    def _on_message(self, client, userdata, message) -> None:  # noqa: ANN001
        del client, userdata
        if message.topic == RESPONSE_TOPIC:
            self._inbox.append(bytes(message.payload))

    def request(self, command: dict[str, Any]) -> dict[str, Any]:
        if self._client is None or not self._connected:
            raise DynsecUsersError("Admin MQTT connection is not open.")
        name = command.get("command")
        if not isinstance(name, str):
            raise DynsecUsersError("Dynsec command name is missing.")
        correlation = new_correlation_data()
        outbound = dict(command)
        outbound["correlationData"] = correlation
        self._inbox.clear()
        payload = json.dumps({"commands": [outbound]}, ensure_ascii=False, separators=(",", ":"))
        info = self._client.publish(CONTROL_TOPIC, payload.encode("utf-8"), qos=1, retain=False)
        try:
            info.wait_for_publish(timeout=self._timeout_s)
        except Exception as exc:
            raise DynsecTransportError("Timed out waiting for MQTT PUBACK.") from exc
        if not info.is_published():
            raise DynsecTransportError("MQTT PUBACK was not received.")
        deadline = time.monotonic() + self._timeout_s
        while time.monotonic() < deadline:
            if not self._connected:
                raise DynsecTransportError("Admin MQTT connection was lost.")
            while self._inbox:
                matched = correlated_response(self._inbox.pop(0), name, correlation)
                if matched is not None:
                    return matched
            time.sleep(0.05)
        raise DynsecTransportError("Timed out waiting for the Dynsec API response.")

    def close(self) -> None:
        client = self._client
        self._client = None
        self._connected = False
        if client is None:
            return
        try:
            client.loop_stop()
            client.disconnect()
        except Exception:
            return


def _read_stdio_request() -> dict[str, Any]:
    raw = sys.stdin.buffer.read()
    if not raw:
        raise DynsecUsersError("Admin request is empty.")
    try:
        tree = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DynsecUsersError("Admin request is not valid JSON.") from exc
    if not isinstance(tree, dict):
        raise DynsecUsersError("Admin request is not an object.")
    return tree


def _stdio_main() -> int:
    request = _read_stdio_request()
    admin_user = request.get("admin_user")
    admin_password = request.get("admin_password")
    if not isinstance(admin_user, str) or not isinstance(admin_password, str):
        raise DynsecUsersError("Admin credentials are missing.")
    # The admin process must never receive database settings.
    for key in request:
        if str(key).startswith("PG_") or key in {"SJV_DATABASE_URL", "POSTGRES_PASSWORD"}:
            raise DynsecUsersError("Admin request must not contain database credentials.")
    transport = LiveMqttTransport(admin_user, admin_password)
    try:
        transport.connect()
        result = execute_request(transport, request)
    finally:
        transport.close()
        request.pop("admin_password", None)
        request.pop("client_password", None)
    json.dump(result, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    validate_username(args.username)
    return 0


def _cmd_generate(_args: argparse.Namespace) -> int:
    sys.stdout.write(generate_password() + "\n")
    return 0


def _cmd_build_request(_args: argparse.Namespace) -> int:
    # Lines: op, username, admin_user, admin_password, client_password,
    # protected names. Empty username/password lines are allowed for list.
    raw = sys.stdin.buffer.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DynsecUsersError("Request input is not valid UTF-8.") from exc
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if len(lines) < 6:
        raise DynsecUsersError("Request input is incomplete.")
    op, username, admin_user, admin_password, client_password = lines[:5]
    protected = [line for line in lines[5:] if line]
    request = {
        "op": op,
        "username": username,
        "admin_user": admin_user,
        "admin_password": admin_password,
        "client_password": client_password,
        "protected": protected,
    }
    json.dump(request, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    return 0


def _cmd_format(_args: argparse.Namespace) -> int:
    raw = sys.stdin.buffer.read()
    try:
        tree = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DynsecUsersError("Admin result is not valid JSON.") from exc
    if not isinstance(tree, dict) or tree.get("ok") is not True:
        error = tree.get("error") if isinstance(tree, dict) else None
        raise DynsecUsersError(error if isinstance(error, str) and error else "Admin operation failed.")
    op = tree.get("op")
    if op == "list":
        print("ESP clients:")
        esp = tree.get("esp")
        if not isinstance(esp, list):
            raise DynsecUsersError("List result is missing ESP clients.")
        if not esp:
            print("  (none)")
        for item in esp:
            if not isinstance(item, dict):
                raise DynsecUsersError("List result contains an invalid ESP row.")
            print(f"  {item.get('username')}  {item.get('state')}")
        print("Protected accounts:")
        held = tree.get("protected")
        if not isinstance(held, list):
            raise DynsecUsersError("List result is missing protected accounts.")
        for item in held:
            if not isinstance(item, dict):
                raise DynsecUsersError("List result contains an invalid protected row.")
            print(f"  {item.get('username')}  protected  {item.get('state')}")
        return 0
    username = tree.get("username")
    state = tree.get("state")
    if op == "remove":
        print(f"Removed ESP client {username}.")
        return 0
    if op in {"add", "disable", "enable", "password"}:
        print(f"ESP client {username} is {state}.")
        return 0
    raise DynsecUsersError("Unknown operation result.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SJV Mosquitto ESP account helper.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_val = sub.add_parser("validate")
    p_val.add_argument("username")
    p_val.set_defaults(func=_cmd_validate)
    p_gen = sub.add_parser("generate")
    p_gen.set_defaults(func=_cmd_generate)
    p_build = sub.add_parser("build-request")
    p_build.set_defaults(func=_cmd_build_request)
    p_fmt = sub.add_parser("format")
    p_fmt.set_defaults(func=_cmd_format)
    p_stdio = sub.add_parser("stdio")
    p_stdio.set_defaults(func=lambda _args: _stdio_main())
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except DynsecUsersError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
