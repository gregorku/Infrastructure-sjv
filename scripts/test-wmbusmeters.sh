#!/usr/bin/env bash
# One-shot checks of the custom wmbusmeters image.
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
WMBUS_COMMIT="80ea82184569412d53060037ed8e9bd3af1b6b05"
WMBUS_PUBLIC_TELEGRAM="${SJV_WMBUSMETERS_PUBLIC_TELEGRAM}"

case "${1:-}" in
    "") ;;
    --help)
        printf '%s\n' "Usage: ./scripts/test-wmbusmeters.sh" \
            "Checks the already built image ${WMBUS_IMAGE}." \
            "Runs one-shot containers with --network none, --read-only, --cap-drop ALL and no-new-privileges." \
            "Does not start Compose, change .env, or remove images." \
            "Real SJV sample telegrams are not in this repository and stay NEOVĚŘENO."
        exit 0
        ;;
    *) fail "Unknown option: $1" ;;
esac

print_header "${PROJECT_NAME} wmbusmeters image test"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || warn "Test mode: using ${BASE_DIR} instead of ${PRODUCTION_BASE_DIR}."
check_environment
require_runtime_mounts

if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
    fail "Test mode refuses wmbusmeters image checks."
fi

command -v docker >/dev/null 2>&1 || fail "Docker CLI is not available."
docker_engine_available || fail "Docker daemon is not available."
command -v jq >/dev/null 2>&1 || fail "jq is not available. Install the host package jq: apt-get install jq"

smoke="NEOVĚŘENO"
decode="NEOVĚŘENO"
sjv="NEOVĚŘENO"

# shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
if ! docker_wmbusmeters_image_present; then
    error "Image build: NEOVĚŘENO. Image ${WMBUS_IMAGE} is missing. Run ./scripts/build-wmbusmeters.sh first."
    error "Runtime smoke test: NEOVĚŘENO"
    error "Driver decode test: NEOVĚŘENO"
    error "SJV telegram tests: NEOVĚŘENO"
    fail "The custom wmbusmeters image is not present."
fi
ok "Image build: image ${WMBUS_IMAGE} is present."

# shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
image_user="$(docker_wmbusmeters_image_user)"
[[ "${image_user}" == "wmbusmeters" || "${image_user}" == "10003" || "${image_user}" == "10003:10003" ]] \
    || fail "The image user is not the unprivileged wmbusmeters account."

help_out="$(docker_wmbusmeters_run --help 2>&1)"
[[ "${help_out%%$'\n'*}" == "wmbusmeters version: 3.1.1" ]] \
    || fail "wmbusmeters --help did not report version 3.1.1."
ok "Runtime smoke test: --help succeeded."

version_out="$(docker_wmbusmeters_run --version 2>&1)"
[[ "${version_out}" == "wmbusmeters: 3.1.1
${WMBUS_COMMIT}" ]] || fail "wmbusmeters --version did not report 3.1.1 and the pinned commit."
ok "Runtime smoke test: --version reported 3.1.1 and ${WMBUS_COMMIT}."

drivers_out="$(docker_wmbusmeters_run --printdriver=sontex868)"
[[ "${drivers_out}" == *"name=sontex868"* ]] \
    || fail "Driver sontex868 is not available in the image."
[[ "${drivers_out}" == *"meter_type=HeatCostAllocationMeter"* ]] \
    || fail "Driver sontex868 has an unexpected meter type."
[[ "${drivers_out}" == *"history_17"* ]] \
    || fail "Driver sontex868 is missing its monthly history fields."
ok "Runtime smoke test: driver sontex868 is listed."
smoke="PASS"

# Documented values come from the project driver test of the public upstream
# telegram. The telegram itself stays NOKEY. Host jq checks the JSON object.
jq_json_true() {
    printf '%s\n' "${decode_json}" | jq -e "$1" >/dev/null
}

# Upstream 3.1.1 documents a single hex telegram on the command line:
# wmbusmeters --format=json HEX NAME DRIVER ID NOKEY
decode_out="$(docker_wmbusmeters_run --silent --format=json "${WMBUS_PUBLIC_TELEGRAM}" MyHeatCoster sontex868 27282728 NOKEY)"
decode_json="$(printf '%s\n' "${decode_out}" | tail -n 1)"
jq_json_true 'type == "object"' || fail "Public telegram output is not a JSON object."
jq_json_true '.driver == "sontex868"' || fail "Public telegram driver is not sontex868."
jq_json_true '.current_consumption_hca == 119' || fail "Public telegram current HCA is not 119."
jq_json_true '.set_date == "01.07."' || fail "Public telegram set_date is not 01.07."
jq_json_true '.consumption_at_set_date_hca == 102' || fail "Public telegram set-date HCA is not 102."
jq_json_true '.set_year_code_counter == 127' || fail "Public telegram year code is not 127."
# shellcheck disable=SC2016 # jq evaluates this literal filter; the shell must not expand $
jq_json_true '
    ([keys[] | select(test("^history_[0-9]{2}_hca$"))] | length) == 17
    and ([keys[] | select(test("^history_[0-9]{2}_date$"))] | length) == 17
    and (has("history_18_hca") | not)
    and (has("history_18_date") | not)
' || fail "Public telegram history does not contain exactly 17 HCA values and dates."

history_dates=(
    "2019-06-01" "2019-07-01" "2019-08-01" "2019-09-01"
    "2019-10-01" "2019-11-01" "2019-12-01" "2020-01-01"
    "2020-02-01" "2020-03-01" "2020-04-01" "2020-05-01"
    "2020-06-01" "2020-07-01" "2020-08-01" "2020-09-01"
    "2020-10-01"
)
for history_index in 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17; do
    history_date="${history_dates[$((10#${history_index} - 1))]}"
    jq_json_true ".history_${history_index}_hca == 0" \
        || fail "Public telegram history_${history_index}_hca is not 0."
    jq_json_true ".history_${history_index}_date == \"${history_date}\"" \
        || fail "Public telegram history_${history_index}_date is not ${history_date}."
    jq_json_true "(.history_${history_index}_hca | type) == \"number\"" \
        || fail "Public telegram history_${history_index}_hca is not a number."
    jq_json_true "(.history_${history_index}_date | type) == \"string\"" \
        || fail "Public telegram history_${history_index}_date is not a string."
done

# shellcheck disable=SC2016 # jq evaluates this literal filter; the shell must not expand $
jq_json_true '
    [paths(scalars) as $p | getpath($p) | select(type == "string")
     | select(test("2127-07-01|2127-01-01"))] | length == 0
' || fail "Public telegram still contains a forbidden 2127 date."
ok "Driver decode test: public upstream telegram decoded."
decode="PASS"

warn "SJV telegram tests: NEOVĚŘENO. The five real sample telegrams are not in this repository."
sjv="NEOVĚŘENO"

print_footer "Image build: present. Runtime smoke test: ${smoke}. Driver decode test: ${decode}. SJV telegram tests: ${sjv}."
