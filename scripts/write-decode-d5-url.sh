#!/usr/bin/env bash
set -Eeuo pipefail
# Writes the D5 database URL file from runtime .env and the live
# sjv-postgresql address on sjv-internal. Host and port are never taken
# from arguments or from PG_DECODE_D5_HOST / PG_DECODE_D5_PORT.
# Never enable xtrace: the password must not land in logs or process arguments.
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

decode_d5_url_tmp=""
decode_d5_secret=""
decode_d5_url=""

decode_d5_url_cleanup() {
    decode_d5_secret=""
    decode_d5_url=""
    if [[ -n "${decode_d5_url_tmp}" && ( -e "${decode_d5_url_tmp}" || -L "${decode_d5_url_tmp}" ) ]]; then
        rm -f -- "${decode_d5_url_tmp}"
    fi
    decode_d5_url_tmp=""
}
trap decode_d5_url_cleanup EXIT

usage() {
    printf '%s\n' \
        "Usage: ./scripts/write-decode-d5-url.sh" \
        "Writes ${DECODE_D5_URL_FILE} from runtime .env." \
        "Reads PG_DECODE_D5_USER, PG_DECODE_D5_PASSWORD and PG_DB through env_load_runtime." \
        "Discovers the current sjv-postgresql IPv4 on sjv-internal through Docker." \
        "Uses the fixed PostgreSQL port ${DECODE_D5_PG_PORT}." \
        "Does not accept a host, port, user or password argument." \
        "Does not read a stored host or port from .env." \
        "The URL and the password are not printed."
}

case "${1:-}" in
    --help|-h)
        [[ $# -eq 1 ]] || fail "--help takes no additional arguments."
        usage
        exit 0
        ;;
esac
[[ $# -eq 0 ]] || fail "This script accepts no arguments."

require_root
print_header "Decode D5 database URL file"

decode_d5_url_require_existing_dir() {
    local dir="$1"
    [[ ! -L "${dir}" ]] || fail "${dir} is a symlink. Refusing to use it."
    [[ -d "${dir}" ]] || fail "${dir} exists and is not a directory."
    [[ "$(cd -- "${dir}" && pwd -P)" == "${dir}" ]] || fail "${dir} is not a canonical path."
    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        [[ "$(file_owner "${dir}")" == "${EUID}" ]] \
            || fail "${dir} owner is not the current user."
        [[ "$(file_mode "${dir}")" == "700" ]] \
            || fail "${dir} mode is not 700."
        return 0
    fi
    [[ "$(file_owner "${dir}")" == "0" ]] \
        || fail "${dir} owner is not root."
    [[ "$(stat -c '%G' "${dir}")" == "sjv-decode-d5" ]] \
        || fail "${dir} group is not sjv-decode-d5."
    [[ "$(file_mode "${dir}")" == "750" ]] \
        || fail "${dir} mode is not 750."
}

decode_d5_url_prepare_dir() {
    local dir="${DECODE_D5_STATE_DIR}"
    [[ "${dir}" == /* && "${dir}" != "/" && "${dir}" != *..* ]] || fail "Unsafe D5 URL directory."
    [[ ! -L "${dir}" ]] || fail "${dir} is a symlink. Refusing to use it."
    if [[ ! -e "${dir}" ]]; then
        umask 077
        if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
            install -d -m 0700 "${dir}"
        else
            getent group sjv-decode-d5 >/dev/null \
                || fail "Group sjv-decode-d5 is missing. Run ./scripts/install-decode-host.sh first."
            install -d -m 0750 -o root -g sjv-decode-d5 "${dir}"
        fi
    fi
    decode_d5_url_require_existing_dir "${dir}"
}

decode_d5_url_refuse_symlink() {
    local path="$1"
    if [[ -L "${path}" ]]; then
        fail "${path} is a symlink. Refusing to replace it."
    fi
    if [[ -e "${path}" && ! -f "${path}" ]]; then
        fail "${path} exists and is not a regular file."
    fi
}

# A failed preparation must not leave a previous URL as a usable endpoint.
decode_d5_url_invalidate() {
    local path="${DECODE_D5_URL_FILE}"
    decode_d5_url_refuse_symlink "${path}"
    if [[ -e "${path}" ]]; then
        rm -f -- "${path}"
    fi
}

# Prepare the target first, then drop any previous regular URL so a later
# failure cannot leave a usable endpoint. Environment, mounts, Docker and
# IP discovery run only after that invalidation.
decode_d5_url_prepare_dir
decode_d5_url_refuse_symlink "${DECODE_D5_URL_FILE}"
decode_d5_url_invalidate

check_environment
require_runtime_mounts
require_command docker
env_load_runtime

decode_d5_user="${RUNTIME_ENV[PG_DECODE_D5_USER]-}"
decode_d5_secret="${RUNTIME_ENV[PG_DECODE_D5_PASSWORD]-}"
unset 'RUNTIME_ENV[PG_DECODE_D5_PASSWORD]'
decode_d5_db="${RUNTIME_ENV[PG_DB]-}"
decode_d5_host=""
decode_d5_port="${DECODE_D5_PG_PORT}"

[[ "${decode_d5_user}" == "sjv_decode_d5" ]] || fail "PG_DECODE_D5_USER must be sjv_decode_d5."
[[ -n "${decode_d5_secret}" ]] || fail "PG_DECODE_D5_PASSWORD is missing."
[[ "${decode_d5_secret}" != set_* ]] || fail "PG_DECODE_D5_PASSWORD is still a placeholder."
[[ -n "${decode_d5_db}" ]] || fail "PG_DB is missing."
[[ "${decode_d5_port}" == "5432" ]] || fail "PostgreSQL port must be 5432."

# shellcheck disable=SC2119 # helper accepts no arguments
if ! decode_d5_host="$(docker_postgres_decode_d5_ipv4)"; then
    decode_d5_host=""
    decode_d5_url_invalidate
    fail "sjv-postgresql IPv4 discovery failed."
fi
[[ -n "${decode_d5_host}" ]] || fail "sjv-postgresql IPv4 address is missing."
env_ipv4_ok "${decode_d5_host}" || fail "sjv-postgresql IPv4 address is invalid."

umask 077
decode_d5_url_tmp="$(mktemp "${DECODE_D5_STATE_DIR}/.database.url.XXXXXX")"
[[ ! -L "${decode_d5_url_tmp}" ]] || fail "Temporary URL file is a symlink."
decode_d5_url="postgresql://${decode_d5_user}:${decode_d5_secret}@${decode_d5_host}:${decode_d5_port}/${decode_d5_db}"
printf '%s\n' "${decode_d5_url}" > "${decode_d5_url_tmp}"
decode_d5_url=""
decode_d5_secret=""
chmod 0600 "${decode_d5_url_tmp}"
if [[ "${SJV_TEST_MODE}" -eq 0 ]]; then
    getent passwd sjv-decode-d5 >/dev/null \
        || fail "User sjv-decode-d5 is missing. Run ./scripts/install-decode-host.sh first."
    chown sjv-decode-d5:sjv-decode-d5 "${decode_d5_url_tmp}"
fi
[[ "$(file_mode "${decode_d5_url_tmp}")" == "600" ]] || fail "Temporary URL file mode is not 600."
[[ ! -L "${decode_d5_url_tmp}" ]] || fail "Temporary URL file is a symlink."
mv -f -- "${decode_d5_url_tmp}" "${DECODE_D5_URL_FILE}"
decode_d5_url_tmp=""
decode_d5_url_refuse_symlink "${DECODE_D5_URL_FILE}"
[[ "$(file_mode "${DECODE_D5_URL_FILE}")" == "600" ]] || fail "${DECODE_D5_URL_FILE} mode is not 600."
if [[ "${SJV_TEST_MODE}" -eq 0 ]]; then
    [[ "$(file_owner "${DECODE_D5_URL_FILE}")" == "$(id -u sjv-decode-d5)" ]] \
        || fail "${DECODE_D5_URL_FILE} owner is not sjv-decode-d5."
fi

ok "D5 database URL file is ready. The URL was not printed."
print_footer "Decode D5 database URL command finished."
