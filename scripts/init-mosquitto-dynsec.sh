#!/usr/bin/env bash
# One-shot Mosquitto Dynamic Security bootstrap (M1.2b).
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
# shellcheck source=scripts/lib/mosquitto/dynsec_bootstrap.sh
source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"
log_install_err_trap

# Builds ${MOSQUITTO_DIR}/data/dynamic-security.json from runtime .env credentials
# using mosquitto_passwd -H sha512-pbkdf2 -U inside the pinned MOSQUITTO_IMAGE.
# Does not start the broker, does not modify Compose, and is not called by deploy.sh.
# Never enable xtrace: passwords and hashes must not land in logs.
[[ "${-}" != *x* ]] || fail "Refusing to run with shell xtrace enabled."

case "${1:-}" in
    "")
        ;;
    --help|-h)
        printf '%s\n' \
            "Usage: ./scripts/init-mosquitto-dynsec.sh" \
            "Creates ${MOSQUITTO_DIR}/data/dynamic-security.json once." \
            "Requires host python3 and Docker." \
            "Passwords are hashed by docker_mosquitto_passwd_u: one-shot --rm," \
            "--network none, --read-only, pinned MOSQUITTO_IMAGE, mosquitto_passwd -U." \
            "Not the running sjv-mosquitto container; do not install Mosquitto on the host." \
            "Installs only operational clients: admin, collector, healthcheck." \
            "Role esp-device ACL is included; ESP device accounts are NOT created here." \
            "Provision each receiver later (username = devices.code), one account per device." \
            "An existing valid JSON is left unchanged (SKIP)." \
            "An existing invalid or empty file is refused." \
            "Does not start sjv-mosquitto and is not part of deploy.sh." \
            "Public MQTT TLS terminates at Traefik :8883 (R40); no Mosquitto PEM."
        exit 0
        ;;
    *)
        fail "Unknown option: $1"
        ;;
esac

print_header "Mosquitto Dynamic Security bootstrap"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || warn "Test mode: using ${BASE_DIR} instead of ${PRODUCTION_BASE_DIR}."
check_environment
require_mountpoint "${BASE_DIR}"
dynsec_require_tools
env_load_runtime
dynsec_load_operational_secrets

export PYTHONPATH="${DYNSEC_LIB_DIR}${PYTHONPATH:+:${PYTHONPATH}}"

if dynsec_bootstrap_run; then
    print_footer "Dynamic Security bootstrap finished. Broker start is a separate step (TLS is on Traefik :8883)."
    exit 0
fi
fail "Dynamic Security bootstrap failed."
