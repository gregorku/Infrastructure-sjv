#!/usr/bin/env bash
# Builds the custom wmbusmeters image from the synced runtime context.
# Does not start Compose, change .env, or remove images.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/deploy/docker.sh
source "${SCRIPT_DIR}/lib/deploy/docker.sh"
log_install_err_trap

WMBUS_IMAGE="infrastructure-sjv/wmbusmeters:3.1.1-sontex868"
WMBUS_BASE_IMAGE="docker.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"
WMBUS_CONTEXT="${STACK_DIR}/wmbusmeters"
WMBUS_REQUIRED=(
    Dockerfile
    build.sh
    pins
    .dockerignore
    drivers/sontex868.xmq
)

case "${1:-}" in
    "") ;;
    --help)
        printf '%s\n' "Usage: ./scripts/build-wmbusmeters.sh" \
            "Builds ${WMBUS_IMAGE} from the synced runtime context." \
            "The context must be ${WMBUS_CONTEXT}." \
            "Run ./scripts/init.sh first when that directory is missing or differs from Git." \
            "BASE_IMAGE is read from the synced pins file." \
            "Does not start Compose, change .env, or remove images." \
            "Test mode refuses the real build."
        exit 0
        ;;
    *) fail "Unknown option: $1" ;;
esac

wmbus_context_incomplete() {
    fail "The wmbusmeters build context is missing or incomplete. Run ./scripts/init.sh first."
}

wmbus_require_regular_file() {
    local path="$1"
    [[ -f "${path}" && ! -L "${path}" ]] || wmbus_context_incomplete
}

wmbus_check_context() {
    local rel src dst found base_image image_name
    [[ "${WMBUS_CONTEXT}" == "${STACK_DIR}/wmbusmeters" ]] || fail "Refusing an unexpected build context."
    # Production runtime data must stay outside the Git checkout. Test stacks
    # live under .test-tmp inside this checkout, but the Git source tree itself
    # is still refused.
    if [[ "${SJV_TEST_MODE}" -eq 0 ]]; then
        case "${WMBUS_CONTEXT}" in
            "${GIT_DIR}"|"${GIT_DIR}"/*)
                fail "Refusing to build from the Git checkout. Run ./scripts/init.sh first."
                ;;
        esac
    else
        case "${WMBUS_CONTEXT}" in
            "${GIT_DIR}/wmbusmeters"|"${GIT_DIR}/wmbusmeters"/*)
                fail "Refusing to build from the Git checkout. Run ./scripts/init.sh first."
                ;;
        esac
        [[ "${WMBUS_CONTEXT}" == "${TEST_TMP_ROOT}/"* ]] \
            || fail "Refusing an unexpected build context."
    fi
    [[ -d "${WMBUS_CONTEXT}" && ! -L "${WMBUS_CONTEXT}" ]] || wmbus_context_incomplete
    for rel in "${WMBUS_REQUIRED[@]}"; do
        wmbus_require_regular_file "${WMBUS_CONTEXT}/${rel}"
        wmbus_require_regular_file "${GIT_DIR}/wmbusmeters/${rel}"
        cmp -s "${GIT_DIR}/wmbusmeters/${rel}" "${WMBUS_CONTEXT}/${rel}" || wmbus_context_incomplete
    done
    src="$(cd -- "${GIT_DIR}/wmbusmeters" && find . -print | sed 's|^\./||' | sort)"
    dst="$(cd -- "${WMBUS_CONTEXT}" && find . -print | sed 's|^\./||' | sort)"
    [[ "${src}" == "${dst}" ]] || wmbus_context_incomplete
    found="$(find "${WMBUS_CONTEXT}" \( -name '.env' -o -name '.env.*' -o -name '*.pem' -o -name '*.key' -o -iname '*aes*' -o -iname '*secret*' \) -print)"
    [[ -z "${found}" ]] || fail "The wmbusmeters build context contains a secret-like file."
    base_image="$(sed -n 's/^BASE_IMAGE=//p' "${WMBUS_CONTEXT}/pins")"
    image_name="$(sed -n 's/^IMAGE_NAME=//p' "${WMBUS_CONTEXT}/pins")"
    [[ -n "${base_image}" ]] || fail "BASE_IMAGE is missing from the synced pins file."
    [[ "${base_image}" == "${WMBUS_BASE_IMAGE}" ]] || fail "BASE_IMAGE is not the pinned Debian digest."
    [[ "${base_image}" == *@sha256:* ]] || fail "BASE_IMAGE is a floating tag."
    [[ "${image_name}" == "${WMBUS_IMAGE}" ]] || fail "IMAGE_NAME is not ${WMBUS_IMAGE}."
}

print_header "${PROJECT_NAME} wmbusmeters image"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || warn "Test mode: using ${BASE_DIR} instead of ${PRODUCTION_BASE_DIR}."
check_environment
require_mountpoint "${BASE_DIR}"
wmbus_check_context
ok "Runtime build context matches the checkout."

if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
    # The shared helper refuses test mode before docker build. Do not probe the
    # Docker CLI or daemon here, so test mode never contacts Docker.
    # shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
    docker_build_wmbusmeters
    fail "Test mode refuses the real wmbusmeters image build."
fi

command -v docker >/dev/null 2>&1 || fail "Docker CLI is not available."
docker_engine_available || fail "Docker daemon is not available."
ok "Docker Engine is available."

# shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
docker_build_wmbusmeters
# shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
docker_wmbusmeters_image_present || fail "The built image ${WMBUS_IMAGE} is missing."
print_footer "wmbusmeters image build completed: ${WMBUS_IMAGE}"
