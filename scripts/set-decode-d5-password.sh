#!/usr/bin/env bash
# Sets the password of the existing role sjv_decode_d5 from runtime .env.
# Does not create the role, does not run migrations and does not print the secret.
# Never enable xtrace: the password must not land in logs or process arguments.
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

usage() {
    printf '%s\n' \
        "Usage: ./scripts/set-decode-d5-password.sh" \
        "Sets the password of the existing PostgreSQL role sjv_decode_d5." \
        "Reads PG_DECODE_D5_PASSWORD through the runtime .env parser." \
        "The role must already exist with the approved attributes and no membership." \
        "Does not create roles, run migrations or accept a role name." \
        "The password is not printed."
}

case "${1:-}" in
    --help|-h)
        [[ $# -eq 1 ]] || fail "--help takes no additional arguments."
        usage
        exit 0
        ;;
esac
[[ $# -eq 0 ]] || fail "This script accepts no arguments."

print_header "Decode D5 role password"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot set the sjv_decode_d5 password."
check_environment
require_runtime_mounts
require_command docker
env_load_runtime

decode_d5_secret="${RUNTIME_ENV[PG_DECODE_D5_PASSWORD]-}"
unset 'RUNTIME_ENV[PG_DECODE_D5_PASSWORD]'
[[ -n "${decode_d5_secret}" ]] || fail "PG_DECODE_D5_PASSWORD is missing."

role_state="$(docker_postgres_decode_d5_role_state "$@")" \
    || fail "Unable to read the sjv_decode_d5 role state."
case "${role_state}" in
    missing)
        fail "Role sjv_decode_d5 is missing. Apply migration 0042 first."
        ;;
    unready)
        fail "Role sjv_decode_d5 does not have the approved attributes or membership."
        ;;
    unset|set)
        ;;
    *)
        fail "sjv_decode_d5 role state is unusable."
        ;;
esac

if ! {
    printf '%s\n' "${decode_d5_secret}"
    printf '%s\n' "${decode_d5_secret}"
} | docker_postgres_set_decode_d5_password "$@"; then
    decode_d5_secret=""
    fail "Setting the sjv_decode_d5 password failed."
fi
decode_d5_secret=""

role_state="$(docker_postgres_decode_d5_role_state "$@")" \
    || fail "Unable to confirm the sjv_decode_d5 role state."
[[ "${role_state}" == set ]] || fail "sjv_decode_d5 password was not stored."

ok "Password for role sjv_decode_d5 is set. The secret was not printed."
print_footer "Decode D5 role password command finished."
