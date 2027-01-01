#!/usr/bin/env bash
# Prepares decode host accounts, groups, directories and the shared lock.
# Intended only for the Debian Incus container that runs SJV, not the NixOS host.
# Does not install or start systemd units, write a pin or candidate, or call Docker.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/deploy/decode-layout.sh
source "${SCRIPT_DIR}/lib/deploy/decode-layout.sh"
log_install_err_trap

case "${1:-}" in
    "") ;;
    --help)
        printf '%s\n' "Usage: sudo ./scripts/install-decode-host.sh" \
            "Creates decode system accounts, groups, directories and concurrency.lock." \
            "Does not install or start systemd units and does not write a production pin."
        exit 0
        ;;
    *) fail "Unknown option: $1" ;;
esac

print_header "${PROJECT_NAME} decode host installation"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Decode host installation does not run in test mode."
[[ "${EUID}" -eq 0 ]] || fail "This script must be run as root inside the Incus container."
[[ -r /etc/os-release ]] || fail "/etc/os-release is missing."
# shellcheck disable=SC1091
source /etc/os-release
[[ "${ID:-}" == "debian" ]] || fail "Decode host installation is only for the Debian Incus container."

require_command awk
require_command getent
require_command groupadd
require_command useradd
require_command usermod
require_command passwd
require_command id
require_command install
require_command stat
require_command chmod
require_command chown

[[ ! -L "${DATA_DIR}" ]] || fail "${DATA_DIR} is a symlink. Refusing to use it."
[[ -d "${DATA_DIR}" ]] || fail "${DATA_DIR} does not exist. Run ./scripts/init.sh first."
[[ "$(cd -- "${DATA_DIR}" && pwd -P)" == "${DATA_DIR}" ]] || fail "${DATA_DIR} is not a canonical path."
require_mountpoint "${BASE_DIR}"
decode_require_checkout
decode_layout_prepare
print_footer "Decode host layout is in place. systemd units were not installed or started. Production pin remains absent."
