#!/usr/bin/env bash
set -Eeuo pipefail
# Installs the D5 systemd units from the Git checkout into the unit
# directory. Intended only for the Debian Incus container that runs SJV.
# Copies both units as root:root mode 0644 and reloads systemd. Does not
# enable, start or restart any unit and does not change other services.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
log_install_err_trap

DECODE_D5_URL_UNIT="sjv-decode-d5-url.service"
DECODE_D5_UNIT="sjv-decode-d5.service"
DECODE_D5_SYSTEMD_SOURCE_DIR=""

usage() {
    printf '%s\n' \
        "Usage: ./scripts/install-decode-d5-systemd.sh" \
        "Installs ${DECODE_D5_URL_UNIT} and ${DECODE_D5_UNIT} as root:root mode 0644." \
        "Runs systemctl daemon-reload after a successful copy." \
        "Does not enable, start or restart any unit and does not change other services."
}

case "${1:-}" in
    --help|-h)
        [[ $# -eq 1 ]] || fail "--help takes no additional arguments."
        usage
        exit 0
        ;;
esac
[[ $# -eq 0 ]] || fail "This script accepts no arguments."

decode_d5_systemd_expected_uid() {
    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        printf '%s\n' "${EUID}"
    else
        printf '%s\n' 0
    fi
}

decode_d5_systemd_expected_gid() {
    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        id -g
    else
        printf '%s\n' 0
    fi
}

decode_d5_systemd_source_dir() {
    local override="${SJV_TEST_D5_SYSTEMD_SRC:-}"
    DECODE_D5_SYSTEMD_SOURCE_DIR="${DECODE_D5_SYSTEMD_SRC}"
    if [[ "${SJV_TEST_MODE}" -eq 1 && -n "${override}" ]]; then
        [[ "${override}" == "${TEST_TMP_ROOT}/"* ]] \
            || fail "Test source directory must stay under ${TEST_TMP_ROOT}."
        [[ "${override}" != *..* ]] || fail "Test source directory is unsafe."
        DECODE_D5_SYSTEMD_SOURCE_DIR="${override}"
    fi
}

decode_d5_systemd_require_source() {
    local path="$1"
    [[ ! -L "${path}" ]] || fail "${path} is a symlink. Refusing to install it."
    [[ -f "${path}" ]] || fail "${path} is missing or is not a regular file."
    [[ -s "${path}" ]] || fail "${path} is empty."
    grep -Eq '^\[Unit\]$' "${path}" || fail "${path} is not a systemd unit file."
    grep -Eq '^\[Service\]$' "${path}" || fail "${path} is not a systemd unit file."
    if grep -Eq '^[[:space:]]*\[Install\][[:space:]]*$' "${path}"; then
        fail "${path} has an Install section. D5 units must not be enabled."
    fi
}

decode_d5_systemd_require_dest_dir() {
    local path="$1"
    [[ ! -L "${path}" ]] || fail "${path} is a symlink. Refusing to use it."
    [[ -d "${path}" ]] || fail "${path} is missing or is not a directory."
}

decode_d5_systemd_require_dest_file() {
    local path="$1"
    if [[ -L "${path}" ]]; then
        fail "${path} is a symlink. Refusing to replace it."
    fi
    if [[ -e "${path}" && ! -f "${path}" ]]; then
        fail "${path} exists and is not a regular file."
    fi
}

decode_d5_systemd_verify_installed() {
    local path="$1" mode uid gid
    [[ ! -L "${path}" ]] || fail "${path} is a symlink after installation."
    [[ -f "${path}" ]] || fail "${path} is not a regular file after installation."
    uid="$(stat -c '%u' "${path}")"
    gid="$(stat -c '%g' "${path}")"
    mode="$(stat -c '%a' "${path}")"
    [[ "${uid}" == "$(decode_d5_systemd_expected_uid)" ]] \
        || fail "${path} owner is not the required account."
    [[ "${gid}" == "$(decode_d5_systemd_expected_gid)" ]] \
        || fail "${path} group is not the required account."
    [[ "${mode}" == 644 ]] || fail "${path} mode is not 0644."
}

decode_d5_systemd_install_unit() {
    local src="$1" dest="$2"
    decode_d5_systemd_require_dest_file "${dest}"
    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        install -m 0644 "${src}" "${dest}"
    else
        install -o root -g root -m 0644 "${src}" "${dest}"
    fi
    decode_d5_systemd_verify_installed "${dest}"
}

decode_d5_systemd_os_release_file() {
    local file="/etc/os-release"
    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        file="${SJV_TEST_OS_RELEASE:-}"
        [[ -n "${file}" ]] || fail "Test mode requires SJV_TEST_OS_RELEASE."
        [[ "${file}" == "${TEST_TMP_ROOT}/"* ]] \
            || fail "Test os-release file must stay under ${TEST_TMP_ROOT}."
        [[ "${file}" != *..* ]] || fail "Test os-release file is unsafe."
    fi
    printf '%s\n' "${file}"
}

decode_d5_systemd_require_environment() {
    local os_release="" virt="" rc=0
    os_release="$(decode_d5_systemd_os_release_file)"
    [[ ! -L "${os_release}" ]] || fail "${os_release} is a symlink. Refusing to read it."
    [[ -f "${os_release}" && -r "${os_release}" ]] || fail "${os_release} is missing."
    # shellcheck disable=SC1090
    source "${os_release}"
    [[ "${ID:-}" == "debian" ]] \
        || fail "D5 systemd installation is only for the Debian Incus container."
    require_command systemd-detect-virt
    virt="$(systemd-detect-virt --container)" || rc=$?
    [[ "${rc}" -eq 0 ]] \
        || fail "D5 systemd installation requires an LXC container."
    [[ "${virt}" == "lxc" ]] \
        || fail "D5 systemd installation requires systemd-detect-virt --container = lxc."
}

print_header "Decode D5 systemd unit installation"
check_environment
decode_d5_systemd_require_environment
require_command install
require_command systemctl
require_command grep
require_command stat

decode_d5_systemd_source_dir
decode_d5_systemd_require_dest_dir "${DECODE_D5_SYSTEMD_UNIT_DIR}"
[[ ! -L "${DECODE_D5_SYSTEMD_SOURCE_DIR}" ]] \
    || fail "${DECODE_D5_SYSTEMD_SOURCE_DIR} is a symlink. Refusing to use it."
[[ -d "${DECODE_D5_SYSTEMD_SOURCE_DIR}" ]] \
    || fail "${DECODE_D5_SYSTEMD_SOURCE_DIR} is missing."

url_src="${DECODE_D5_SYSTEMD_SOURCE_DIR}/${DECODE_D5_URL_UNIT}"
d5_src="${DECODE_D5_SYSTEMD_SOURCE_DIR}/${DECODE_D5_UNIT}"
url_dest="${DECODE_D5_SYSTEMD_UNIT_DIR}/${DECODE_D5_URL_UNIT}"
d5_dest="${DECODE_D5_SYSTEMD_UNIT_DIR}/${DECODE_D5_UNIT}"

decode_d5_systemd_require_source "${url_src}"
decode_d5_systemd_require_source "${d5_src}"
grep -q 'ExecStart=/incus-dir/git/Infrastructure-sjv/scripts/write-decode-d5-url.sh' "${url_src}" \
    || fail "${url_src} does not start the Git URL writer."
grep -q 'ExecStart=/opt/sjv-decode-d5/venv/bin/python -m sjv_decode.d5 --url-file /var/lib/sjv-decode-d5/database.url' "${d5_src}" \
    || fail "${d5_src} does not start the dedicated D5 runtime."

decode_d5_systemd_require_dest_file "${url_dest}"
decode_d5_systemd_require_dest_file "${d5_dest}"
decode_d5_systemd_install_unit "${url_src}" "${url_dest}"
decode_d5_systemd_install_unit "${d5_src}" "${d5_dest}"

systemctl daemon-reload \
    || fail "systemctl daemon-reload failed."

ok "D5 systemd units are installed. Units were not enabled, started or restarted."
print_footer "Decode D5 systemd unit installation finished."
