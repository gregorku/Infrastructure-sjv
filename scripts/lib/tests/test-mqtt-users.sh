#!/usr/bin/env bash
# Offline ESP Dynsec account tests. No Docker, no broker, no live JSON.
# shellcheck disable=SC2016

MQTT_USERS_PY="${REPO_ROOT}/scripts/lib/mosquitto/dynsec_users.py"
MQTT_USERS_SH="${REPO_ROOT}/scripts/mqtt-users.sh"
MQTT_USERS_DOCKER="${REPO_ROOT}/scripts/lib/deploy/docker.sh"

# Checks executed commands in the one-time password helper. Comment text is
# ignored so a comment that mentions diagnostics cannot fail the test.
# shellcheck disable=SC2317,SC2329 # passed to t_check by name
mqtt_users_one_time_helper_is_stdout_only() {
    local file="$1" body
    body="$(awk '/^mqtt_users_show_one_time_value\(\)/,/^}/' "${file}" | grep -v '^[[:space:]]*#')"
    [[ "${body}" == *"printf 'One-time password"* ]] || return 1
    [[ "${body}" != *">&2"* ]] || return 1
    [[ "${body}" == *'one_time_value=""'* ]] || return 1
    if printf '%s\n' "${body}" | grep -Eq '(^|[[:space:]])(warn|error|info|ok|fail)([[:space:]]|$)'; then
        return 1
    fi
    return 0
}

# In-memory Dynsec stand-in used by the Python unit checks.
mqtt_users_python() {
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${REPO_ROOT}/scripts/lib/mosquitto" python3 "$@"
}

test_mqtt_users() {
    print_section "MQTT ESP account administration"
    local out secret helper body canary

    if ! command -v python3 >/dev/null 2>&1; then
        t_fail "python3 is required for MQTT ESP account tests. Install the python3 package: apt-get install python3 shellcheck"
        return
    fi

    t_check "mqtt-users.sh exists" test -x "${MQTT_USERS_SH}"
    t_check "dynsec_users.py exists" test -f "${MQTT_USERS_PY}"

    t_expect_ok "valid device username is accepted" \
        mqtt_users_python "${MQTT_USERS_PY}" validate esp32-test
    t_expect_fail "empty username is rejected" "Username is empty." \
        mqtt_users_python "${MQTT_USERS_PY}" validate ""
    t_expect_fail "slash in username is rejected" "forbidden" \
        mqtt_users_python "${MQTT_USERS_PY}" validate 'esp/32'
    t_expect_fail "plus in username is rejected" "forbidden" \
        mqtt_users_python "${MQTT_USERS_PY}" validate 'esp+32'
    t_expect_fail "hash in username is rejected" "forbidden" \
        mqtt_users_python "${MQTT_USERS_PY}" validate 'esp#32'
    t_expect_fail "space in username is rejected" "forbidden" \
        mqtt_users_python "${MQTT_USERS_PY}" validate 'esp 32'

    secret="$(mqtt_users_python "${MQTT_USERS_PY}" generate)"
    t_check "generated password has the safe alphabet and length" \
        bash -c '[[ "$1" =~ ^[A-Za-z0-9_-]{32,}$ ]]' _ "${secret}"

    out="$(
        mqtt_users_python - <<'PY'
import json

from dynsec_users import (
    DynsecApiError,
    DynsecTransportError,
    DynsecUsersError,
    ROLE_ESP,
    correlated_response,
    execute_request,
)

# Response shapes follow Mosquitto 2.1.2 plugins/dynamic-security/clients.c
# and mosquitto_control_command_reply: success has command, failure adds error,
# correlationData is echoed only when the command included it.
# getClient/listClients verbose objects include username, optional clientid,
# roles, groups and connections. disabled is present only when true.
# Passwords and encoded_password are not returned by getClient or listClients.


def reply(command, correlation=None, error=None, data=None):
    item = {"command": command}
    if error is not None:
        item["error"] = error
    if data is not None:
        item["data"] = data
    if correlation is not None:
        item["correlationData"] = correlation
    return item


class Fake:
    def __init__(self):
        self.clients = {
            "sjv-admin": {
                "username": "sjv-admin",
                "clientid": "sjv-admin",
                "roles": [{"rolename": "dynsec-admin"}],
                "groups": [],
                "connections": [],
            },
            "sjv-collector": {
                "username": "sjv-collector",
                "clientid": "sjv-collector",
                "roles": [{"rolename": "collector"}],
                "groups": [],
                "connections": [],
            },
            "sjv-healthcheck": {
                "username": "sjv-healthcheck",
                "clientid": "sjv-healthcheck",
                "roles": [{"rolename": "healthcheck"}],
                "groups": [],
                "connections": [],
            },
        }
        self.commands = []
        self.payloads = []
        self.fail_on = {}
        self.timeout_on = set()
        self.create_timeout_inserts = False
        self.role_timeout_assigns = False
        self.fail_get_after_create = False
        self.fail_get_during_compensation = False
        self.fail_delete = False
        self.mutate_after_create = None
        self.created = False
        self.gets = 0

    def _client_json(self, client):
        roles = []
        for role in client.get("roles") or []:
            item_role = {"rolename": role["rolename"]}
            if role.get("priority", -1) != -1:
                item_role["priority"] = role["priority"]
            roles.append(item_role)
        item = {
            "username": client["username"],
            "roles": roles,
            "groups": list(client.get("groups") or []),
            "connections": list(client.get("connections") or []),
        }
        if client.get("clientid"):
            item["clientid"] = client["clientid"]
        if client.get("disabled") is True:
            item["disabled"] = True
        return item

    def request(self, command):
        name = command["command"]
        self.commands.append(name)
        self.payloads.append(dict(command))
        correlation = command.get("correlationData")
        if name in self.timeout_on:
            self.timeout_on.remove(name)
            if name == "createClient" and self.create_timeout_inserts:
                self._insert_created(command)
            if name == "addClientRole" and self.role_timeout_assigns:
                self._assign_role(command)
            raise DynsecTransportError("Timed out waiting for the Dynsec API response.")
        if name in self.fail_on:
            err = self.fail_on.pop(name)
            return reply(name, correlation, error=err)
        if name == "listClients":
            clients = [self._client_json(item) for item in self.clients.values()]
            return reply(name, correlation, data={"totalCount": len(clients), "clients": clients})
        if name == "getClient":
            self.gets += 1
            if self.created and self.fail_get_after_create:
                self.fail_get_after_create = False
                raise DynsecTransportError("Timed out waiting for the Dynsec API response.")
            if self.fail_get_during_compensation and self.gets > 2:
                raise DynsecTransportError("Timed out waiting for the Dynsec API response.")
            client = self.clients.get(command["username"])
            if client is None:
                return reply(name, correlation, error="Client not found")
            return reply(name, correlation, data={"client": self._client_json(client)})
        if name == "createClient":
            username = command["username"]
            if "roles" in command:
                raise SystemExit("createClient must not assign a role")
            if username in self.clients:
                return reply(name, correlation, error="Client already exists")
            self._insert_created(command)
            return reply(name, correlation)
        if name == "addClientRole":
            if command.get("rolename") != ROLE_ESP or command.get("priority") != -1:
                raise SystemExit("addClientRole assigned a role other than esp-device")
            client = self.clients.get(command["username"])
            if client is None:
                return reply(name, correlation, error="Client not found")
            self._assign_role(command)
            return reply(name, correlation)
        if name == "disableClient":
            client = self.clients.get(command["username"])
            if client is None:
                return reply(name, correlation, error="Client not found")
            client["disabled"] = True
            return reply(name, correlation)
        if name == "enableClient":
            client = self.clients.get(command["username"])
            if client is None:
                return reply(name, correlation, error="Client not found")
            client.pop("disabled", None)
            return reply(name, correlation)
        if name == "setClientPassword":
            if command["username"] not in self.clients:
                return reply(name, correlation, error="Client not found")
            return reply(name, correlation)
        if name == "deleteClient":
            if self.fail_delete:
                raise DynsecTransportError("Admin MQTT connection was lost.")
            if command["username"] not in self.clients:
                return reply(name, correlation, error="Client not found")
            del self.clients[command["username"]]
            return reply(name, correlation)
        return reply(name, correlation, error="Unknown command")

    def _insert_created(self, command):
        username = command["username"]
        self.clients[username] = {
            "username": username,
            "clientid": command.get("clientid"),
            "roles": [],
            "groups": [],
            "connections": [],
        }
        if self.mutate_after_create:
            self.mutate_after_create(self.clients[username])
        self.created = True

    def _assign_role(self, command):
        client = self.clients[command["username"]]
        client["roles"] = [{"rolename": command["rolename"]}]


protected = ["sjv-admin", "sjv-collector", "sjv-healthcheck"]
password = "A" * 43
baseline = {
    "sjv-admin": [{"rolename": "dynsec-admin"}],
    "sjv-collector": [{"rolename": "collector"}],
    "sjv-healthcheck": [{"rolename": "healthcheck"}],
}


def run(fake, req):
    req = dict(req)
    req["protected"] = protected
    return execute_request(fake, req)


def assert_ops_untouched(fake):
    for name, roles in baseline.items():
        assert fake.clients[name]["roles"] == roles
        assert "disabled" not in fake.clients[name]
    forbidden = {
        "createRole",
        "deleteRole",
        "modifyRole",
        "addRoleACL",
        "removeRoleACL",
        "setDefaultACLAccess",
        "createGroup",
        "removeClientRole",
        "modifyClient",
    }
    assert forbidden.isdisjoint(fake.commands)
    for payload in fake.payloads:
        if payload["command"] == "addClientRole":
            assert payload["rolename"] == ROLE_ESP
            assert payload["priority"] == -1
        if payload["command"] == "createClient":
            assert "roles" not in payload


fake = Fake()
listed = run(fake, {"op": "list"})
assert listed["esp"] == []
assert [row["username"] for row in listed["protected"]] == ["sjv-admin", "sjv-collector", "sjv-healthcheck"]

added = run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
assert added["username"] == "esp32-test"
assert fake.clients["esp32-test"]["roles"] == [{"rolename": ROLE_ESP}]
assert fake.clients["esp32-test"]["clientid"] == "esp32-test"
assert "createClient" in fake.commands and "addClientRole" in fake.commands
assert fake.commands.index("createClient") < fake.commands.index("addClientRole")
create_payload = [item for item in fake.payloads if item["command"] == "createClient"][-1]
assert "roles" not in create_payload
role_payload = [item for item in fake.payloads if item["command"] == "addClientRole"][-1]
assert role_payload == {"command": "addClientRole", "username": "esp32-test", "rolename": ROLE_ESP, "priority": -1}
assert_ops_untouched(fake)

try:
    run(fake, {"op": "add", "username": "esp32-other", "client_password": password, "rolename": "dynsec-admin"})
    raise SystemExit("request chose a role")
except DynsecUsersError as exc:
    assert "must not choose a role" in str(exc)

try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("duplicate add succeeded")
except DynsecUsersError as exc:
    assert "already exists" in str(exc)

try:
    run(fake, {"op": "disable", "username": "sjv-admin"})
    raise SystemExit("protected disable succeeded")
except DynsecUsersError as exc:
    assert "protected" in str(exc)

try:
    run(fake, {"op": "disable", "username": "esp32-missing"})
    raise SystemExit("missing disable succeeded")
except DynsecUsersError as exc:
    assert str(exc) == "Client not found"

fake.clients["esp32-mismatch"] = {
    "username": "esp32-mismatch",
    "clientid": "other-id",
    "roles": [{"rolename": ROLE_ESP}],
    "groups": [],
    "connections": [],
}
try:
    run(fake, {"op": "list"})
    raise SystemExit("mismatched client id listed")
except DynsecUsersError as exc:
    assert "client id" in str(exc)
for op in ("disable", "enable", "password", "remove"):
    before = dict(fake.clients["esp32-mismatch"])
    req = {"op": op, "username": "esp32-mismatch"}
    if op == "password":
        req["client_password"] = "C" * 43
    try:
        run(fake, req)
        raise SystemExit(f"mismatched client id {op} succeeded")
    except DynsecUsersError as exc:
        assert "client id" in str(exc)
    assert fake.clients["esp32-mismatch"]["clientid"] == "other-id"
    assert "disabled" not in fake.clients["esp32-mismatch"]
    assert fake.clients["esp32-mismatch"]["roles"] == before["roles"]
assert "disableClient" not in fake.commands
assert "setClientPassword" not in fake.commands
assert "deleteClient" not in fake.commands

fake.clients["esp32-nocid"] = {
    "username": "esp32-nocid",
    "roles": [{"rolename": ROLE_ESP}],
    "groups": [],
    "connections": [],
}
try:
    run(fake, {"op": "disable", "username": "esp32-nocid"})
    raise SystemExit("missing client id disable succeeded")
except DynsecUsersError as exc:
    assert "client id" in str(exc)
assert "disabled" not in fake.clients["esp32-nocid"]
try:
    run(fake, {"op": "password", "username": "esp32-nocid", "client_password": "C" * 43})
    raise SystemExit("missing client id password succeeded")
except DynsecUsersError as exc:
    assert "client id" in str(exc)
try:
    run(fake, {"op": "remove", "username": "esp32-nocid"})
    raise SystemExit("missing client id remove succeeded")
except DynsecUsersError as exc:
    assert "client id" in str(exc)
assert "esp32-nocid" in fake.clients
del fake.clients["esp32-mismatch"]
del fake.clients["esp32-nocid"]

disabled = run(fake, {"op": "disable", "username": "esp32-test"})
assert disabled["state"] == "disabled"
assert fake.clients["esp32-test"]["disabled"] is True
enabled = run(fake, {"op": "enable", "username": "esp32-test"})
assert enabled["state"] == "enabled"
assert "disabled" not in fake.clients["esp32-test"]
changed = run(fake, {"op": "password", "username": "esp32-test", "client_password": "B" * 43})
assert changed["op"] == "password"
removed = run(fake, {"op": "remove", "username": "esp32-test"})
assert removed["op"] == "remove"
assert "esp32-test" not in fake.clients
assert_ops_untouched(fake)

fake = Fake()
fake.timeout_on.add("listClients")
try:
    run(fake, {"op": "list"})
    raise SystemExit("timeout succeeded")
except DynsecUsersError as exc:
    assert "Timed out" in str(exc)

fake = Fake()
fake.fail_on["listClients"] = "Not authorized"
try:
    run(fake, {"op": "list"})
    raise SystemExit("denied succeeded")
except DynsecUsersError as exc:
    assert str(exc) == "Not authorized"

fake = Fake()
fake.fail_on["createClient"] = "Internal error"
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("create error succeeded")
except DynsecUsersError as exc:
    assert str(exc) == "Internal error"
    assert "esp32-test" not in fake.clients
    assert "deleteClient" not in fake.commands

fake = Fake()
fake.timeout_on.add("createClient")
fake.create_timeout_inserts = False
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("unknown create timeout succeeded")
except DynsecUsersError as exc:
    assert "Timed out" in str(exc)
    assert "esp32-test" not in fake.clients

fake = Fake()
fake.timeout_on.add("createClient")
fake.create_timeout_inserts = True
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("inserted timeout succeeded")
except DynsecUsersError as exc:
    assert "Timed out" in str(exc)
    assert "esp32-test" not in fake.clients
    assert "deleteClient" in fake.commands

fake = Fake()
fake.fail_on["addClientRole"] = "Role not found"
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("role assignment failure succeeded")
except DynsecUsersError as exc:
    assert str(exc) == "Role not found"
    assert "esp32-test" not in fake.clients
    assert "deleteClient" in fake.commands

fake = Fake()
fake.timeout_on.add("addClientRole")
fake.role_timeout_assigns = False
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("role timeout succeeded")
except DynsecUsersError as exc:
    assert "Timed out" in str(exc)
    assert "esp32-test" not in fake.clients

fake = Fake()
fake.timeout_on.add("addClientRole")
fake.role_timeout_assigns = True
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("assigned role timeout succeeded")
except DynsecUsersError as exc:
    assert "Timed out" in str(exc)
    assert "esp32-test" not in fake.clients

fake = Fake()
fake.mutate_after_create = lambda client: client.update({"clientid": "other-id"})
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("unexpected client id succeeded")
except DynsecUsersError as exc:
    assert "unknown" in str(exc) or "does not match" in str(exc)
    assert fake.clients["esp32-test"]["clientid"] == "other-id"
    assert "deleteClient" not in fake.commands

fake = Fake()
fake.mutate_after_create = lambda client: client.update({"roles": [{"rolename": "collector"}]})
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("unexpected role succeeded")
except DynsecUsersError as exc:
    assert "unknown" in str(exc) or "does not match" in str(exc)
    assert fake.clients["esp32-test"]["roles"] == [{"rolename": "collector"}]
    assert "deleteClient" not in fake.commands

fake = Fake()
fake.mutate_after_create = lambda client: client.update({"groups": [{"groupname": "ops"}]})
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("unexpected group succeeded")
except DynsecUsersError as exc:
    assert "unknown" in str(exc) or "does not match" in str(exc)
    assert fake.clients["esp32-test"]["groups"] == [{"groupname": "ops"}]
    assert "deleteClient" not in fake.commands

fake = Fake()
fake.fail_get_after_create = True
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("get after create succeeded")
except DynsecUsersError as exc:
    assert "Timed out" in str(exc)
    assert "esp32-test" not in fake.clients

fake = Fake()
fake.fail_on["addClientRole"] = "Role not found"
fake.fail_get_during_compensation = True
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("compensation get failure succeeded")
except DynsecUsersError as exc:
    assert "unknown" in str(exc)
    assert "esp32-test" in fake.clients
    assert "deleteClient" not in fake.commands

fake = Fake()
fake.fail_on["addClientRole"] = "Role not found"
fake.fail_delete = True
try:
    run(fake, {"op": "add", "username": "esp32-test", "client_password": password})
    raise SystemExit("compensation delete failure succeeded")
except DynsecUsersError as exc:
    assert "could not be removed" in str(exc) or "unknown" in str(exc)
    assert "esp32-test" in fake.clients

stale = json.dumps({"responses": [reply("getClient", "old-correlation", data={"client": {"username": "esp32-test"}})]}).encode()
assert correlated_response(stale, "createClient", "new-correlation") is None
missing = json.dumps({"responses": [reply("createClient")]}).encode()
assert correlated_response(missing, "createClient", "new-correlation") is None
matched = json.dumps({"responses": [reply("createClient", "new-correlation")]}).encode()
assert correlated_response(matched, "createClient", "new-correlation")["command"] == "createClient"
try:
    correlated_response(
        json.dumps({"responses": [reply("listClients", "new-correlation")]}).encode(),
        "createClient",
        "new-correlation",
    )
    raise SystemExit("wrong command accepted")
except DynsecTransportError:
    pass
try:
    correlated_response(
        json.dumps({"responses": [reply("createClient", "new-correlation"), reply("createClient", "new-correlation")]}).encode(),
        "createClient",
        "new-correlation",
    )
    raise SystemExit("two responses accepted")
except DynsecTransportError as exc:
    assert "exactly one" in str(exc)

print("mqtt-users python checks passed")
PY
    )"
    t_check "offline Dynsec account operations pass" \
        bash -c '[[ "$1" == *"mqtt-users python checks passed"* ]]' _ "${out}"
    t_check "python account checks omit the generated password" \
        t_not_contains "${out}" "${secret}"

    canary="CANARY-admin-passwd-mqtt-users-do-not-print"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash "${MQTT_USERS_SH}" --help
    t_check "mqtt-users help succeeds" test "${T_RC}" -eq 0
    t_check "mqtt-users help names the internal broker" t_contains "${T_OUT}" "sjv-mosquitto:1883"
    t_check "mqtt-users help names the admin network" t_contains "${T_OUT}" "sjv-mqtt-admin"

    helper="$(awk '/^docker_mqtt_users\(\)/,/^}/' "${MQTT_USERS_DOCKER}")"
    t_check "admin helper uses the collector image on sjv-mqtt-admin" \
        bash -c '[[ "$1" == *"sjv-collector:local"* && "$1" == *"--network sjv-mqtt-admin"* && "$1" == *"dynsec_users.py stdio"* ]]' _ "${helper}"
    t_check "admin helper does not join the database network" \
        bash -c '! printf "%s\n" "$1" | grep -q -- "--network sjv-internal"' _ "${helper}"
    t_check "admin helper refuses PostgreSQL on the admin network" \
        bash -c '[[ "$1" == *"sjv-postgresql must not join sjv-mqtt-admin"* ]]' _ "${helper}"
    t_check "admin helper requires sjv-mosquitto as the only admin-network member" \
        bash -c '[[ "$1" == *"sjv-mqtt-admin must contain only sjv-mosquitto"* ]]' _ "${helper}"
    t_check "admin helper does not pass secrets through Docker environment or argv" \
        bash -c '! printf "%s\n" "$1" | grep -Eq -- " -e |--env |MQTT_ADMIN_PASSWORD|PG_|dynamic-security.json|8883"' _ "${helper}"
    t_check "admin helper does not mount PostgreSQL or dynsec JSON" \
        bash -c '! printf "%s\n" "$1" | grep -Eq "postgresql:|/var/lib/postgresql|dynamic-security.json|/mosquitto/data"' _ "${helper}"
    t_check "deploy.sh does not start MQTT account administration" \
        bash -c '! grep -q "mqtt-users" "$1"' _ "${REPO_ROOT}/scripts/deploy.sh"
    t_check "collector compose does not receive the admin password" \
        bash -c '! grep -q "MQTT_ADMIN_PASSWORD" "$1"' _ "${REPO_ROOT}/compose/60-collector.yml"
    t_check "collector stays on sjv-internal only" \
        bash -c 'grep -qx "      - sjv-internal" "$1" && ! grep -q "sjv-mqtt-admin" "$1"' _ "${REPO_ROOT}/compose/60-collector.yml"
    t_check "PostgreSQL stays off the MQTT admin network" \
        bash -c '! grep -q "sjv-mqtt-admin" "$1"' _ "${REPO_ROOT}/compose/40-postgresql.yml"

    body="$(<"${MQTT_USERS_SH}")"
    t_check "mqtt-users refuses xtrace" t_contains "${body}" "shell xtrace"
    t_check "mqtt-users source does not print the admin password variable" \
        bash -c '! grep -E "(echo|printf|info|ok|warn|error|fail).*MQTT_ADMIN_PASSWORD" "$1"' _ "${MQTT_USERS_SH}"
    t_check "one-time password is shown before result formatting" \
        bash -c 'show=$(grep -n "mqtt_users_show_one_time_value" "$1" | tail -n 1 | cut -d: -f1); fmt=$(grep -n "mqtt_users_format_result" "$1" | tail -n 1 | cut -d: -f1); [[ -n "$show" && -n "$fmt" && "$show" -lt "$fmt" ]]' _ "${MQTT_USERS_SH}"
    t_check "one-time password helper does not send the value to diagnostics" \
        mqtt_users_one_time_helper_is_stdout_only "${MQTT_USERS_SH}"

    # Host-side request builder must keep the canary out of argv. The builder
    # itself is allowed to emit JSON on stdout; the shell tool never logs it.
    out="$(
        {
            printf '%s\n' list "" sjv-admin
            printf '%s\n' "${canary}"
            printf '%s\n' ""
            printf '%s\n' sjv-admin sjv-collector sjv-healthcheck
        } | mqtt_users_python "${MQTT_USERS_PY}" build-request
    )"
    t_check "request builder accepts stdin secrets" t_contains "${out}" '"op":"list"'
    t_check "request builder output is not printed by the shell tool" \
        bash -c '! grep -q "build-request" "$1" || grep -q "docker_mqtt_users" "$1"' _ "${MQTT_USERS_SH}"
}

run_mqtt_users_tests() {
    print_header "MQTT ESP accounts"
    test_mqtt_users
}
