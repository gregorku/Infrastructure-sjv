#!/usr/bin/env bash
# Sets the password of the existing role sjv_provision from runtime .env.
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
        "Usage: ./scripts/set-provision-password.sh" \
        "Sets the password of the existing PostgreSQL role sjv_provision." \
        "Reads PG_PROVISION_PASSWORD through the runtime .env parser." \
        "The role must already exist with the approved attributes." \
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

print_header "Provision role password"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot set the sjv_provision password."
check_environment
require_mountpoint "${BASE_DIR}"
require_command docker
env_load_runtime

provision_secret="${RUNTIME_ENV[PG_PROVISION_PASSWORD]-}"
[[ -n "${provision_secret}" ]] || fail "PG_PROVISION_PASSWORD is missing."

role_state="$(docker_postgres_provision_role_state "$@")" \
    || fail "Unable to read the sjv_provision role state."
case "${role_state}" in
    missing)
        fail "Role sjv_provision is missing. Apply migration 0034 first."
        ;;
    unready)
        fail "Role sjv_provision does not have the approved attributes."
        ;;
    unset|set)
        ;;
    *)
        fail "sjv_provision role state is unusable."
        ;;
esac

if ! {
    printf '%s\n' "${provision_secret}"
    printf '%s\n' "${provision_secret}"
} | docker_postgres_set_provision_password "$@"; then
    provision_secret=""
    fail "Setting the sjv_provision password failed."
fi
provision_secret=""

role_state="$(docker_postgres_provision_role_state "$@")" \
    || fail "Unable to confirm the sjv_provision role state."
[[ "${role_state}" == set ]] || fail "sjv_provision password was not stored."

ok "Password for role sjv_provision is set. The secret was not printed."
print_footer "Provision role password command finished."
