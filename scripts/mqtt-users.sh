#!/usr/bin/env bash
# Explicit administrator tool for ESP MQTT accounts in Mosquitto Dynamic Security.
# Not called by deploy.sh. Never enable xtrace: passwords must not land in logs.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/env/env.sh
source "${SCRIPT_DIR}/lib/env/env.sh"
# shellcheck source=scripts/lib/deploy/docker.sh
source "${SCRIPT_DIR}/lib/deploy/docker.sh"
log_install_err_trap

[[ "${-}" != *x* ]] || fail "Refusing to run with shell xtrace enabled."

DYNSEC_USERS_PY="${SCRIPT_DIR}/lib/mosquitto/dynsec_users.py"

usage() {
    printf '%s\n' \
        "Usage: ./scripts/mqtt-users.sh list" \
        "       ./scripts/mqtt-users.sh add USERNAME" \
        "       ./scripts/mqtt-users.sh disable USERNAME" \
        "       ./scripts/mqtt-users.sh enable USERNAME" \
        "       ./scripts/mqtt-users.sh password USERNAME" \
        "       ./scripts/mqtt-users.sh remove USERNAME" \
        "Manages ESP Dynamic Security clients on the internal broker sjv-mosquitto:1883." \
        "The admin container joins only sjv-mqtt-admin." \
        "Does not connect through the public MQTT endpoint :8883." \
        "Does not change roles, ACL, or the protected accounts sjv-admin," \
        "sjv-collector, sjv-healthcheck and sjv-monitor." \
        "add and password print a generated password once." \
        "remove asks the administrator to type the username again." \
        "Not part of deploy.sh."
}

mqtt_users_require_tools() {
    require_command python3
    require_command docker
    [[ -f "${DYNSEC_USERS_PY}" && ! -L "${DYNSEC_USERS_PY}" ]] \
        || fail "Missing ESP account helper: ${DYNSEC_USERS_PY}"
}

mqtt_users_protected_names() {
    printf '%s\n' \
        "${RUNTIME_ENV[MQTT_ADMIN_USER]}" \
        "${RUNTIME_ENV[MQTT_COLLECTOR_USER]}" \
        "${RUNTIME_ENV[MQTT_HEALTHCHECK_USER]}" \
        sjv-admin sjv-collector sjv-healthcheck sjv-monitor
}

mqtt_users_refuse_protected() {
    local username="$1" name
    while IFS= read -r name; do
        [[ -n "${name}" ]] || continue
        if [[ "${username}" == "${name}" ]]; then
            fail "Account ${username} is a protected operational account."
        fi
    done < <(mqtt_users_protected_names)
}

mqtt_users_confirm_remove() {
    local username="$1" typed=""
    if [[ ! -t 0 ]]; then
        fail "remove requires an interactive confirmation of the username."
    fi
    printf 'Type %s to confirm removal: ' "${username}" >&2
    IFS= read -r typed || fail "Removal was not confirmed."
    [[ "${typed}" == "${username}" ]] || fail "Removal was not confirmed."
}

mqtt_users_build_and_run() {
    local op="$1" username="$2" client_value="$3"
    local request
    request="$(
        {
            printf '%s\n' "${op}"
            printf '%s\n' "${username}"
            printf '%s\n' "${RUNTIME_ENV[MQTT_ADMIN_USER]}"
            # Feed the admin secret through a here-string so the value is not
            # printed by a printf/echo line and never appears in argv.
            cat /dev/fd/3
            printf '%s\n' "${client_value}"
            mqtt_users_protected_names
        } 3<<<"${RUNTIME_ENV[MQTT_ADMIN_PASSWORD]}" | python3 "${DYNSEC_USERS_PY}" build-request
    )" || fail "Unable to prepare the Dynamic Security request."
    MQTT_USERS_RESULT="$(printf '%s' "${request}" | docker_mqtt_users)" \
        || fail "Dynamic Security administration failed."
}

mqtt_users_format_result() {
    printf '%s' "${MQTT_USERS_RESULT}" | python3 "${DYNSEC_USERS_PY}" format \
        || fail "Dynamic Security administration returned an unusable result."
}

mqtt_users_show_one_time_value() {
    # Print only after the remote operation succeeded. A later format error
    # must not hide the password. The value is not sent to diagnostics.
    printf 'One-time password (shown once): %s\n' "${one_time_value}"
    one_time_value=""
}

OP="${1:-}"
USER_ARG="${2:-}"

case "${OP}" in
    --help|-h)
        usage
        exit 0
        ;;
esac

print_header "MQTT ESP accounts"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || warn "Test mode: using ${BASE_DIR} instead of ${PRODUCTION_BASE_DIR}."
check_environment
require_mountpoint "${BASE_DIR}"
mqtt_users_require_tools
env_load_runtime

[[ -n "${OP}" ]] || fail "A command is required. Use --help."

case "${OP}" in
    list)
        [[ $# -eq 1 ]] || fail "list takes no username."
        mqtt_users_build_and_run list "" ""
        mqtt_users_format_result
        ;;
    add|disable|enable|password|remove)
        [[ $# -eq 2 ]] || fail "${OP} requires exactly one username."
        python3 "${DYNSEC_USERS_PY}" validate "${USER_ARG}" \
            || fail "Username is not valid."
        mqtt_users_refuse_protected "${USER_ARG}"
        one_time_value=""
        if [[ "${OP}" == add || "${OP}" == password ]]; then
            one_time_value="$(python3 "${DYNSEC_USERS_PY}" generate)" \
                || fail "Unable to generate an ESP password."
        fi
        if [[ "${OP}" == remove ]]; then
            mqtt_users_confirm_remove "${USER_ARG}"
        fi
        mqtt_users_build_and_run "${OP}" "${USER_ARG}" "${one_time_value}"
        if [[ "${OP}" == add || "${OP}" == password ]]; then
            mqtt_users_show_one_time_value
        fi
        mqtt_users_format_result
        ;;
    *)
        fail "Unknown command: ${OP}"
        ;;
esac

print_footer "MQTT ESP account command finished."
