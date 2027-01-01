#!/usr/bin/env bash
# Creates the host D5 virtual environment from the locked d5 dependency group.
# Does not install packages globally, does not start D5 and does not touch
# running decode services, the database or app-kek.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
log_install_err_trap

usage() {
    printf '%s\n' \
        "Usage: ./scripts/install-decode-d5-runtime.sh" \
        "Creates ${DECODE_D5_VENV} from app/backend/uv.lock group d5." \
        "Needs uv at install time. Runtime uses only the venv interpreter." \
        "Does not start D5, systemd units or Docker services."
}

case "${1:-}" in
    --help|-h)
        [[ $# -eq 1 ]] || fail "--help takes no additional arguments."
        usage
        exit 0
        ;;
esac
[[ $# -eq 0 ]] || fail "This script accepts no arguments."

decode_d5_runtime_expected_owner() {
    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        printf '%s\n' "${EUID}"
    else
        printf '%s\n' 0
    fi
}

decode_d5_runtime_require_dir() {
    local path="$1" mode
    [[ ! -L "${path}" ]] || fail "${path} is a symlink. Refusing to use it."
    [[ -d "${path}" ]] || fail "${path} is not a directory."
    [[ "$(file_owner "${path}")" == "$(decode_d5_runtime_expected_owner)" ]] \
        || fail "${path} owner is not the required account."
    mode="$(file_mode "${path}")"
    (( (8#${mode} & 8#022) == 0 )) \
        || fail "${path} is writable by group or others."
}

print_header "Decode D5 host runtime"
check_environment
require_runtime_mounts

backend="${REPO_ROOT}/app/backend"
[[ -f "${backend}/pyproject.toml" && ! -L "${backend}/pyproject.toml" ]] \
    || fail "app/backend/pyproject.toml is missing."
[[ -f "${backend}/uv.lock" && ! -L "${backend}/uv.lock" ]] \
    || fail "app/backend/uv.lock is missing."
[[ -d "${DECODE_D5_CHECKOUT_APP}/backend/sjv_decode" ]] \
    || fail "D5 sources are missing under ${DECODE_D5_CHECKOUT_APP}."
[[ -d "${DECODE_D5_CHECKOUT_APP}/decode_launcher" ]] \
    || fail "decode_launcher sources are missing under ${DECODE_D5_CHECKOUT_APP}."

[[ ! -L "${DECODE_D5_RUNTIME_DIR}" ]] || fail "${DECODE_D5_RUNTIME_DIR} is a symlink."
if [[ -e "${DECODE_D5_RUNTIME_DIR}" ]]; then
    decode_d5_runtime_require_dir "${DECODE_D5_RUNTIME_DIR}"
else
    install -d -m 0755 "${DECODE_D5_RUNTIME_DIR}"
    decode_d5_runtime_require_dir "${DECODE_D5_RUNTIME_DIR}"
fi
[[ ! -L "${DECODE_D5_VENV}" ]] || fail "${DECODE_D5_VENV} is a symlink."
if [[ -e "${DECODE_D5_VENV}" ]]; then
    decode_d5_runtime_require_dir "${DECODE_D5_VENV}"
fi

[[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot install the D5 runtime."
require_command uv
require_command python3

(
    cd "${backend}"
    UV_PROJECT_ENVIRONMENT="${DECODE_D5_VENV}" \
        uv sync --frozen --no-dev --no-install-project --only-group d5 --python /usr/bin/python3
)

decode_d5_runtime_require_dir "${DECODE_D5_RUNTIME_DIR}"
decode_d5_runtime_require_dir "${DECODE_D5_VENV}"
[[ -x "${DECODE_D5_PYTHON}" ]] \
    || fail "D5 runtime interpreter is missing: ${DECODE_D5_PYTHON}"

PYTHONPATH="${DECODE_D5_PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1 \
    "${DECODE_D5_PYTHON}" -c \
    'import cryptography, psycopg, sjv_decode.d5, sjv_decode.decode, sjv_keys, sjv_ingest.wmbus_frame, decode_launcher'

ok "D5 runtime is ready at ${DECODE_D5_VENV}. D5 was not started."
print_footer "Decode D5 host runtime command finished."
