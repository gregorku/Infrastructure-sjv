#!/usr/bin/env bash
# Offline, read-only validation of a Mosquitto Dynamic Security JSON file.
# Does not start Docker or Mosquitto and never writes the JSON.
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
log_install_err_trap

usage() {
    printf '%s\n' \
        "Usage: ./scripts/check-mosquitto-dynsec.sh [path] [--expect-from-env]" \
        "Validates a dynamic-security.json against the SJV Mosquitto 2.1.2 contract." \
        "Default path: ${MOSQUITTO_DIR}/data/dynamic-security.json" \
        "Requires host python3 (Debian: apt-get install python3); not a container package." \
        "--expect-from-env compares admin/collector/healthcheck usernames from the" \
        "runtime .env without reading or printing passwords. It does not weaken" \
        "role, client or ACL security checks."
}

EXPECT_FROM_ENV=0
PATH_ARG=""
case "${1:-}" in
    --help|-h)
        usage
        exit 0
        ;;
esac

while [[ $# -gt 0 ]]; do
    case "$1" in
        --expect-from-env) EXPECT_FROM_ENV=1 ;;
        --help|-h) usage; exit 0 ;;
        -*)
            fail "Unknown option: $1"
            ;;
        *)
            [[ -z "${PATH_ARG}" ]] || fail "Only one path argument is allowed."
            PATH_ARG="$1"
            ;;
    esac
    shift
done

TARGET="${PATH_ARG:-${MOSQUITTO_DIR}/data/dynamic-security.json}"
VALIDATOR="${SCRIPT_DIR}/lib/mosquitto/dynsec_validate.py"
[[ -f "${VALIDATOR}" && ! -L "${VALIDATOR}" ]] || fail "Missing validator: ${VALIDATOR}"
require_command python3

EXTRA=()
if [[ "${EXPECT_FROM_ENV}" -eq 1 ]]; then
    env_load_runtime
    EXTRA+=(
        --expect-user "admin=${RUNTIME_ENV[MQTT_ADMIN_USER]}"
        --expect-user "collector=${RUNTIME_ENV[MQTT_COLLECTOR_USER]}"
        --expect-user "healthcheck=${RUNTIME_ENV[MQTT_HEALTHCHECK_USER]}"
    )
fi

print_header "Check Mosquitto Dynamic Security"
info "Validating ${TARGET} (read-only)."
# Passwords are never forwarded. The Python tool only receives usernames when asked.
if python3 "${VALIDATOR}" "${TARGET}" "${EXTRA[@]}"; then
    print_footer "Dynamic Security contract check passed."
    exit 0
fi
fail "Dynamic Security contract check failed."
