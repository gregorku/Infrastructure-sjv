#!/usr/bin/env bash
# Isolated checks for scripts/write-decode-d5-url.sh.
# Uses only a test .env under .test-tmp and a stub docker on PATH.
# No production Docker socket, database, .env, app-kek or /docker-data.
# shellcheck disable=SC2016

DECODE_D5_URL_SH="${REPO_ROOT}/scripts/write-decode-d5-url.sh"

decode_d5_url_write_env() {
    local file="$1"
    shift
    local -A cfg=()
    local key
    fixture_valid_env cfg
    for pair in "$@"; do
        cfg["${pair%%=*}"]="${pair#*=}"
    done
    umask 077
    : > "${file}"
    for key in "${!cfg[@]}"; do
        printf '%s=%s\n' "${key}" "${cfg[${key}]}" >> "${file}"
    done
    chmod 600 "${file}"
}

decode_d5_url_stub_docker() {
    local stub_dir="$1"
    mkdir -m 700 "${stub_dir}"
    cat > "${stub_dir}/docker" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
log="${STUB_DOCKER_LOG:?}"
printf '%s\n' "$*" >> "${log}"
exists="${STUB_DOCKER_EXISTS:-1}"
running="${STUB_DOCKER_RUNNING:-true}"
net="${STUB_DOCKER_NET:-1}"
networks="${STUB_DOCKER_NETWORKS:-sjv-internal}"
ip="${STUB_DOCKER_IP-172.30.11.8}"
ipam="${STUB_DOCKER_IPAM:-}"
ipam_present="${STUB_DOCKER_IPAM_PRESENT:-}"
subnet="${STUB_DOCKER_SUBNET:-172.30.11.0/24}"
gateway="${STUB_DOCKER_GATEWAY:-172.30.11.1}"
template_error="${STUB_DOCKER_TEMPLATE_ERROR:-0}"
inspect_fail="${STUB_DOCKER_INSPECT_FAIL:-0}"
fail_after_output="${STUB_DOCKER_FAIL_AFTER_OUTPUT:-0}"

if [[ "${1:-}" == inspect && "${2:-}" == sjv-postgresql && $# -eq 2 ]]; then
    [[ "${exists}" == 1 ]] || exit 1
    exit 0
fi
if [[ "${1:-}" == inspect && "${2:-}" == -f && "${4:-}" == sjv-postgresql ]]; then
    [[ "${exists}" == 1 ]] || exit 1
    if [[ "${inspect_fail}" == 1 ]]; then
        printf '%s\n' "Error: No such object: sjv-postgresql" >&2
        exit 1
    fi
    if [[ "${template_error}" == 1 && "${3}" == *IPAMConfig* ]]; then
        printf '%s\n' "Template parsing error: template: :1:23: executing \"\" at <.IPAMConfig>: range can't iterate over *network.EndpointIPAMConfig" >&2
        exit 1
    fi
    case "${3}" in
        *State.Running*)
            printf '%s\n' "${running}"
            ;;
        *'println $name'*)
            printf '%s\n' "${networks}"
            ;;
        *SecondaryIPAddresses*)
            printf '%s\n' "Template parsing error: template: :1:10: executing \"\" at <.NetworkSettings.SecondaryIPAddresses>: can't evaluate field SecondaryIPAddresses in type *network.Settings" >&2
            exit 1
            ;;
        *'if .IPAMConfig'*)
            if [[ -n "${ipam_present}" ]]; then
                printf '%s\n' "${ipam_present}"
            elif [[ -n "${ipam}" ]]; then
                printf '%s\n' present
            else
                printf '%s\n' absent
            fi
            ;;
        *IPv4Address*|*IPAMConfig*)
            [[ -z "${ipam}" ]] || printf '%s\n' "${ipam}"
            ;;
        *IPAddress*)
            printf '%s\n' "${ip}"
            ;;
        *)
            exit 1
            ;;
    esac
    if [[ "${fail_after_output}" == 1 ]]; then
        exit 1
    fi
    exit 0
fi
if [[ "${1:-}" == network && "${2:-}" == inspect && "${3:-}" == sjv-internal && $# -eq 3 ]]; then
    [[ "${net}" == 1 ]] || exit 1
    exit 0
fi
if [[ "${1:-}" == network && "${2:-}" == inspect && "${3:-}" == -f && "${5:-}" == sjv-internal ]]; then
    [[ "${net}" == 1 ]] || exit 1
    case "${4}" in
        *Subnet*)
            printf '%s\n' "${subnet}"
            ;;
        *Gateway*)
            printf '%s\n' "${gateway}"
            ;;
        *)
            exit 1
            ;;
    esac
    if [[ "${fail_after_output}" == 1 ]]; then
        exit 1
    fi
    exit 0
fi
exit 1
EOF
    chmod 0755 "${stub_dir}/docker"
}

decode_d5_url_run() {
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" PATH="${stub_dir}:${PATH}" \
        STUB_DOCKER_LOG="${docker_log}" \
        STUB_DOCKER_EXISTS="${STUB_DOCKER_EXISTS:-1}" \
        STUB_DOCKER_RUNNING="${STUB_DOCKER_RUNNING:-true}" \
        STUB_DOCKER_NET="${STUB_DOCKER_NET:-1}" \
        STUB_DOCKER_NETWORKS="${STUB_DOCKER_NETWORKS:-sjv-internal}" \
        STUB_DOCKER_IP="${STUB_DOCKER_IP-172.30.11.8}" \
        STUB_DOCKER_IPAM="${STUB_DOCKER_IPAM:-}" \
        STUB_DOCKER_IPAM_PRESENT="${STUB_DOCKER_IPAM_PRESENT:-}" \
        STUB_DOCKER_TEMPLATE_ERROR="${STUB_DOCKER_TEMPLATE_ERROR:-0}" \
        STUB_DOCKER_INSPECT_FAIL="${STUB_DOCKER_INSPECT_FAIL:-0}" \
        STUB_DOCKER_FAIL_AFTER_OUTPUT="${STUB_DOCKER_FAIL_AFTER_OUTPUT:-0}" \
        STUB_DOCKER_SUBNET="${STUB_DOCKER_SUBNET:-172.30.11.0/24}" \
        STUB_DOCKER_GATEWAY="${STUB_DOCKER_GATEWAY:-172.30.11.1}" \
        "${DECODE_D5_URL_SH}"
}

decode_d5_url_reset_stub() {
    STUB_DOCKER_EXISTS=1
    STUB_DOCKER_RUNNING=true
    STUB_DOCKER_NET=1
    STUB_DOCKER_NETWORKS=sjv-internal
    STUB_DOCKER_IP=172.30.11.8
    STUB_DOCKER_IPAM=""
    STUB_DOCKER_IPAM_PRESENT=""
    STUB_DOCKER_TEMPLATE_ERROR=0
    STUB_DOCKER_INSPECT_FAIL=0
    STUB_DOCKER_FAIL_AFTER_OUTPUT=0
    STUB_DOCKER_SUBNET=172.30.11.0/24
    STUB_DOCKER_GATEWAY=172.30.11.1
}

# Builds a private PATH of the named commands. Missing names are omitted.
decode_d5_url_make_path() {
    local dest="$1" cmd src
    shift
    mkdir -m 700 "${dest}"
    for cmd in "$@"; do
        src="$(command -v "${cmd}" || true)"
        [[ -n "${src}" ]] || continue
        ln -s "${src}" "${dest}/${cmd}"
    done
}

decode_d5_url_run_path() {
    local run_path="$1"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" PATH="${run_path}" \
        STUB_DOCKER_LOG="${docker_log}" \
        STUB_DOCKER_EXISTS="${STUB_DOCKER_EXISTS:-1}" \
        STUB_DOCKER_RUNNING="${STUB_DOCKER_RUNNING:-true}" \
        STUB_DOCKER_NET="${STUB_DOCKER_NET:-1}" \
        STUB_DOCKER_NETWORKS="${STUB_DOCKER_NETWORKS:-sjv-internal}" \
        STUB_DOCKER_IP="${STUB_DOCKER_IP-172.30.11.8}" \
        STUB_DOCKER_IPAM="${STUB_DOCKER_IPAM:-}" \
        STUB_DOCKER_IPAM_PRESENT="${STUB_DOCKER_IPAM_PRESENT:-}" \
        STUB_DOCKER_TEMPLATE_ERROR="${STUB_DOCKER_TEMPLATE_ERROR:-0}" \
        STUB_DOCKER_INSPECT_FAIL="${STUB_DOCKER_INSPECT_FAIL:-0}" \
        STUB_DOCKER_FAIL_AFTER_OUTPUT="${STUB_DOCKER_FAIL_AFTER_OUTPUT:-0}" \
        STUB_DOCKER_SUBNET="${STUB_DOCKER_SUBNET:-172.30.11.0/24}" \
        STUB_DOCKER_GATEWAY="${STUB_DOCKER_GATEWAY:-172.30.11.1}" \
        "${DECODE_D5_URL_SH}"
}

# Calls the endpoint helper in the same command-substitution context as the
# URL writer. fail() is replaced with a version that only prints and returns
# 1, so a helper that continues after failure would leak an IPv4 and exit 0.
decode_d5_url_ipv4_with_returning_fail() {
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" PATH="${stub_dir}:${PATH}" \
        STUB_DOCKER_LOG="${docker_log}" \
        STUB_DOCKER_EXISTS="${STUB_DOCKER_EXISTS:-1}" \
        STUB_DOCKER_RUNNING="${STUB_DOCKER_RUNNING:-true}" \
        STUB_DOCKER_NET="${STUB_DOCKER_NET:-1}" \
        STUB_DOCKER_NETWORKS="${STUB_DOCKER_NETWORKS:-sjv-internal}" \
        STUB_DOCKER_IP="${STUB_DOCKER_IP-172.30.11.8}" \
        STUB_DOCKER_IPAM="${STUB_DOCKER_IPAM:-}" \
        STUB_DOCKER_IPAM_PRESENT="${STUB_DOCKER_IPAM_PRESENT:-}" \
        STUB_DOCKER_TEMPLATE_ERROR="${STUB_DOCKER_TEMPLATE_ERROR:-0}" \
        STUB_DOCKER_INSPECT_FAIL="${STUB_DOCKER_INSPECT_FAIL:-0}" \
        STUB_DOCKER_FAIL_AFTER_OUTPUT="${STUB_DOCKER_FAIL_AFTER_OUTPUT:-0}" \
        STUB_DOCKER_SUBNET="${STUB_DOCKER_SUBNET:-172.30.11.0/24}" \
        STUB_DOCKER_GATEWAY="${STUB_DOCKER_GATEWAY:-172.30.11.1}" \
        bash --noprofile --norc -c '
            set +e
            source "$1/scripts/config.sh"
            source "$1/scripts/lib/logging.sh"
            source "$1/scripts/lib/common.sh"
            source "$1/scripts/lib/env/env.sh"
            source "$1/scripts/lib/deploy/docker.sh"
            fail() { error "$*"; return 1; }
            ip=""
            if ! ip="$(docker_postgres_decode_d5_ipv4)"; then
                exit 1
            fi
            printf "%s\n" "${ip}"
            exit 0
        ' _ "${REPO_ROOT}"
}

# Calls both inspect wrappers in command substitution under if !, with fail()
# that only prints and returns 1. A wrapper that printed captured output and
# returned 0 after a failed inspect would leak the IPv4 or subnet.
decode_d5_url_wrappers_fail_after_output() {
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" PATH="${stub_dir}:${PATH}" \
        STUB_DOCKER_LOG="${docker_log}" \
        STUB_DOCKER_EXISTS="${STUB_DOCKER_EXISTS:-1}" \
        STUB_DOCKER_RUNNING="${STUB_DOCKER_RUNNING:-true}" \
        STUB_DOCKER_NET="${STUB_DOCKER_NET:-1}" \
        STUB_DOCKER_NETWORKS="${STUB_DOCKER_NETWORKS:-sjv-internal}" \
        STUB_DOCKER_IP="${STUB_DOCKER_IP-172.30.11.8}" \
        STUB_DOCKER_IPAM="${STUB_DOCKER_IPAM:-}" \
        STUB_DOCKER_IPAM_PRESENT="${STUB_DOCKER_IPAM_PRESENT:-}" \
        STUB_DOCKER_TEMPLATE_ERROR="${STUB_DOCKER_TEMPLATE_ERROR:-0}" \
        STUB_DOCKER_INSPECT_FAIL="${STUB_DOCKER_INSPECT_FAIL:-0}" \
        STUB_DOCKER_FAIL_AFTER_OUTPUT="${STUB_DOCKER_FAIL_AFTER_OUTPUT:-0}" \
        STUB_DOCKER_SUBNET="${STUB_DOCKER_SUBNET:-172.30.11.0/24}" \
        STUB_DOCKER_GATEWAY="${STUB_DOCKER_GATEWAY:-172.30.11.1}" \
        bash --noprofile --norc -c '
            set +e
            source "$1/scripts/config.sh"
            source "$1/scripts/lib/logging.sh"
            source "$1/scripts/lib/common.sh"
            source "$1/scripts/lib/env/env.sh"
            source "$1/scripts/lib/deploy/docker.sh"
            fail() { error "$*"; return 1; }
            inspect_out=""
            network_out=""
            inspect_rc=0
            network_rc=0
            if ! inspect_out="$(docker_postgres_decode_d5_inspect_format "{{with index .NetworkSettings.Networks \"sjv-internal\"}}{{.IPAddress}}{{end}}")"; then
                inspect_rc=1
            fi
            if ! network_out="$(docker_postgres_decode_d5_network_format "{{range .IPAM.Config}}{{.Subnet}}{{end}}")"; then
                network_rc=1
            fi
            printf "inspect_rc=%s\n" "${inspect_rc}"
            printf "network_rc=%s\n" "${network_rc}"
            printf "inspect_out=%s\n" "${inspect_out}"
            printf "network_out=%s\n" "${network_out}"
            if [[ "${inspect_rc}" -eq 0 || "${network_rc}" -eq 0 ]]; then
                exit 0
            fi
            if [[ -n "${inspect_out}" || -n "${network_out}" ]]; then
                exit 0
            fi
            exit 1
        ' _ "${REPO_ROOT}"
}

decode_d5_url_verify_unit() {
    local unit="$1" out rc=0
    if ! command -v systemd-analyze >/dev/null 2>&1; then
        t_skip "systemd-analyze is not available for ${unit##*/}"
        return 0
    fi
    set +e
    out="$(systemd-analyze verify "${unit}" 2>&1)"
    rc=$?
    set -e
    if (( rc == 0 )); then
        t_pass "systemd-analyze verify ${unit##*/}"
        return 0
    fi
    if [[ "${out}" == *"Unknown key"* || "${out}" == *"Failed to parse"* \
        || "${out}" == *"Invalid"* || "${out}" == *"bad unit file setting"* ]]; then
        t_fail "systemd-analyze verify ${unit##*/}: ${out}"
        return 0
    fi
    t_skip "systemd-analyze verify ${unit##*/} needs host units or identities: ${out}"
}

test_decode_d5_url() {
    print_section "Decode D5 database URL file"
    local secret url_file env_file before after mode owner state_dir saved_owner
    local url_parent="${TEST_TMP_ROOT}/d5url.${T_RUN_DIR##*/}"
    local test_base="${url_parent}/base"
    local stub_dir="${url_parent}/bin"
    local docker_log="${url_parent}/docker.argv"
    local d5_unit="${REPO_ROOT}/ops/systemd/sjv-decode-d5.service"
    local url_unit="${REPO_ROOT}/ops/systemd/sjv-decode-d5-url.service"
    local nodocker_dir="${url_parent}/nodocker-bin"
    local noawk_dir="${url_parent}/noawk-bin"
    local nodocker_path="" noawk_path=""
    local -a url_cmds=(
        bash env awk base64 cmp cp date dirname find findmnt flock head install
        mktemp sort stat tr chmod mv rm cat grep ln mkdir
    )

    t_check "write-decode-d5-url.sh exists and is executable" test -x "${DECODE_D5_URL_SH}"
    t_check "install-decode-d5-runtime.sh exists and is executable" \
        test -x "${REPO_ROOT}/scripts/install-decode-d5-runtime.sh"
    t_check "install-decode-d5-systemd.sh exists and is executable" \
        test -x "${REPO_ROOT}/scripts/install-decode-d5-systemd.sh"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_URL_SH}" --help
    t_check "write-decode-d5-url.sh --help exits 0" test "${T_RC}" -eq 0
    t_check "write-decode-d5-url.sh --help names the URL file constant" \
        t_contains "${T_OUT}" "database.url"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_URL_SH}" --help extra
    t_check "--help with another argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"--help takes no additional arguments"* ]]' _ "${T_RC}" "${T_OUT}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_URL_SH}" 172.21.0.4
    t_check "a host argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"accepts no arguments"* ]]' _ "${T_RC}" "${T_OUT}"

    mkdir -m 700 "${url_parent}"
    mkdir -m 700 "${test_base}"
    mkdir -m 700 "${test_base}/stacks" "${test_base}/stacks/infrastructure-sjv"
    decode_d5_url_stub_docker "${stub_dir}"
    : > "${docker_log}"
    chmod 600 "${docker_log}"
    decode_d5_url_reset_stub
    env_file="${test_base}/stacks/infrastructure-sjv/.env"
    url_file="${test_base}/sjv-decode-d5/database.url"

    decode_d5_url_write_env "${env_file}"
    secret="$(awk -F= '/^PG_DECODE_D5_PASSWORD=/ { print substr($0, index($0, "=") + 1) }' "${env_file}")"
    decode_d5_url_run
    t_check "the URL file is created" bash -c '(( $1 == 0 )) && [[ -f "$2" && ! -L "$2" ]]' _ "${T_RC}" "${url_file}"
    t_check "a successful write does not print the password" t_no_secret_in "${T_OUT}" "${secret}"
    t_check "a successful write does not print the URL" \
        bash -c '[[ "$1" != *"postgresql://"* ]]' _ "${T_OUT}"
    t_check "a successful write keeps the password out of Docker argv" \
        t_no_secret_in "$(cat "${docker_log}")" "${secret}"
    mode="$(stat -c %a "${url_file}")"
    owner="$(stat -c %u "${url_file}")"
    t_check "the URL file mode is 600" test "${mode}" = 600
    t_check "the URL file owner is the creating user in test mode" test "${owner}" = "$(id -u)"
    t_check "the URL file contains the D5 login and the discovered endpoint" \
        bash -c 'grep -q "^postgresql://sjv_decode_d5:" "$1" && grep -q "@172.30.11.8:5432/sjv$" "$1"' _ "${url_file}"
    t_check "a successful write inspects only the fixed container and network" \
        bash -c 'log="$(cat "$1")"; [[ "$log" == *"inspect sjv-postgresql"* && "$log" == *"network inspect sjv-internal"* && "$log" != *"172.21.0.4"* && "$log" != *"172.21.0.5"* ]]' \
        _ "${docker_log}"
    t_check "a successful path returns one discovered IPv4" \
        bash -c '(( $1 == 0 )) && grep -q "@172.30.11.8:5432/sjv$" "$2"' _ "${T_RC}" "${url_file}"
    t_check "unsupported SecondaryIPAddresses is not inspected" \
        bash -c 'log="$(cat "$1")"; [[ "$log" != *"SecondaryIPAddresses"* ]]' _ "${docker_log}"

    before="$(sha256sum < "${url_file}")"
    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_PASSWORD=
    decode_d5_url_run
    t_check "a missing password is refused" \
        bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a missing password does not print a secret" t_no_secret_in "${T_OUT}" "${secret}"
    t_check "a missing password removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_write_env "${env_file}"
    decode_d5_url_run
    t_check "the URL file is restored after the missing-password check" test "${T_RC}" -eq 0
    before="$(sha256sum < "${url_file}")"
    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_PASSWORD=set_pg_decode_d5_password
    decode_d5_url_run
    t_check "a password placeholder is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a password placeholder removes the previous URL file" test ! -e "${url_file}"
    t_check "a password placeholder does not print the previous secret" \
        t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_write_env "${env_file}"
    decode_d5_url_run
    t_check "the URL file is restored after the placeholder check" test "${T_RC}" -eq 0
    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_USER=sjv_worker
    decode_d5_url_run
    t_check "an incorrect D5 user is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "an incorrect D5 user removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_write_env "${env_file}"
    secret="$(awk -F= '/^PG_DECODE_D5_PASSWORD=/ { print substr($0, index($0, "=") + 1) }' "${env_file}")"
    decode_d5_url_reset_stub
    STUB_DOCKER_IP=172.30.11.9
    decode_d5_url_run
    t_check "a second successful write replaces the URL file" test "${T_RC}" -eq 0
    after="$(sha256sum < "${url_file}")"
    t_check "atomic replacement changes the URL file content" test "${before}" != "${after}"
    t_check "the replaced URL file stays a regular 600 file" \
        bash -c '[[ -f "$1" && ! -L "$1" && "$(stat -c %a "$1")" == 600 ]]' _ "${url_file}"
    t_check "the replacement write records the newly discovered IPv4" \
        bash -c 'grep -q "@172.30.11.9:5432/sjv$" "$1" && ! grep -q "172.21.0.4" "$1" && ! grep -q "172.21.0.5" "$1"' \
        _ "${url_file}"
    t_check "the replacement write does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "a repeated preparation run succeeds" \
        bash -c '(( $1 == 0 )) && [[ -f "$2" && ! -L "$2" && "$(stat -c %a "$2")" == 600 ]]' \
        _ "${T_RC}" "${url_file}"
    t_check "a repeated preparation keeps the discovered endpoint" \
        bash -c 'grep -q "@172.30.11.8:5432/sjv$" "$1"' _ "${url_file}"
    t_check "a repeated preparation does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_make_path "${nodocker_dir}" "${url_cmds[@]}"
    nodocker_path="${nodocker_dir}"
    decode_d5_url_run_path "${nodocker_path}"
    t_check "a missing Docker command is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Required command not found: docker"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a missing Docker command removes the previous URL file" test ! -e "${url_file}"
    t_check "a missing Docker command does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_run
    t_check "the URL file is restored after the missing-Docker check" test "${T_RC}" -eq 0
    decode_d5_url_make_path "${noawk_dir}" bash env base64 cmp cp date dirname find findmnt flock \
        head install mktemp sort stat tr chmod mv rm cat grep ln mkdir
    noawk_path="${noawk_dir}"
    decode_d5_url_run_path "${noawk_path}"
    t_check "an environment check failure is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Required command not found: awk"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "an environment check failure removes the previous URL file" test ! -e "${url_file}"
    t_check "an environment check failure does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    t_skip "runtime mount failure cannot be isolated: SJV_TEST_BASE_DIR must already exist and BACKUP_BASE_DIR is the same test path"

    decode_d5_url_run
    t_check "the URL file is restored after the environment-check failure" test "${T_RC}" -eq 0

    rm -f -- "${url_file}"
    ln -s "${test_base}/sjv-decode-d5/missing-target" "${url_file}"
    decode_d5_url_run
    t_check "a symlink URL path is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"symlink"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a refused symlink leaves the symlink in place" test -L "${url_file}"
    rm -f -- "${url_file}"

    decode_d5_url_write_env "${env_file}"
    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file can be created again after the symlink check" test "${T_RC}" -eq 0

    decode_d5_url_reset_stub
    STUB_DOCKER_EXISTS=0
    decode_d5_url_run
    t_check "a missing PostgreSQL container is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"does not exist"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a missing container removes the previous URL file" test ! -e "${url_file}"
    t_check "a missing container does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the missing-container check" test "${T_RC}" -eq 0
    STUB_DOCKER_RUNNING=false
    decode_d5_url_run
    t_check "a stopped PostgreSQL container is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"is not running"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a stopped container removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the stopped-container check" test "${T_RC}" -eq 0
    STUB_DOCKER_NET=0
    decode_d5_url_run
    t_check "a missing sjv-internal network is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"sjv-internal is missing"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a missing sjv-internal attachment drops the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the missing-network check" test "${T_RC}" -eq 0
    STUB_DOCKER_NETWORKS=$'sjv-internal\nsjv-proxy'
    decode_d5_url_run
    t_check "an extra container network is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "an extra container attachment drops the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the extra-network check" test "${T_RC}" -eq 0
    STUB_DOCKER_IP=$'172.30.11.8\n172.30.11.9'
    decode_d5_url_run
    t_check "more than one IPv4 address is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"ambiguous"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "an ambiguous IPv4 address removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the multi-address check" test "${T_RC}" -eq 0
    STUB_DOCKER_IPAM_PRESENT=present
    STUB_DOCKER_IPAM=172.30.11.8
    decode_d5_url_run
    t_check "a matching IPAMConfig IPv4 is accepted" \
        bash -c '(( $1 == 0 )) && grep -q "@172.30.11.8:5432/sjv$" "$2"' _ "${T_RC}" "${url_file}"
    t_check "a matching IPAMConfig write does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the matching IPAMConfig check" test "${T_RC}" -eq 0
    STUB_DOCKER_IPAM_PRESENT=present
    STUB_DOCKER_IPAM=172.30.11.9
    decode_d5_url_run
    t_check "an IPAMConfig IPv4 that differs from the assigned address is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"does not match"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a mismatched IPAMConfig IPv4 removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the mismatched IPAMConfig check" test "${T_RC}" -eq 0
    STUB_DOCKER_IPAM_PRESENT=absent
    decode_d5_url_run
    t_check "a missing IPAMConfig is accepted for unpinned assignment" \
        bash -c '(( $1 == 0 )) && grep -q "@172.30.11.8:5432/sjv$" "$2"' _ "${T_RC}" "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the missing IPAMConfig check" test "${T_RC}" -eq 0
    STUB_DOCKER_IPAM_PRESENT=present
    STUB_DOCKER_IPAM=""
    decode_d5_url_run
    t_check "a present IPAMConfig without an IPv4 address is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"IPAMConfig"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a present IPAMConfig without an IPv4 address removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the incomplete IPAMConfig check" test "${T_RC}" -eq 0
    STUB_DOCKER_IPAM_PRESENT=present
    STUB_DOCKER_IPAM=not-an-ip
    decode_d5_url_run
    t_check "an invalid IPAMConfig IPv4 is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"IPAMConfig"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "an invalid IPAMConfig IPv4 removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the invalid IPAMConfig check" test "${T_RC}" -eq 0
    STUB_DOCKER_TEMPLATE_ERROR=1
    decode_d5_url_run
    t_check "a Docker inspect template error is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Docker inspect of sjv-postgresql failed"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a Docker inspect template error removes the previous URL file" test ! -e "${url_file}"
    t_check "a Docker inspect template error is not treated as success" \
        bash -c '(( $2 != 0 )) && [[ "$1" != *"D5 database URL file is ready"* ]]' _ "${T_OUT}" "${T_RC}"
    t_check "a nested inspect helper error reaches the writer" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"IPv4 discovery failed"* || "$2" == *"Docker inspect of sjv-postgresql failed"* ]]' \
        _ "${T_RC}" "${T_OUT}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the template-error check" test "${T_RC}" -eq 0
    STUB_DOCKER_INSPECT_FAIL=1
    decode_d5_url_run
    t_check "a Docker inspect error during endpoint discovery is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Docker inspect of sjv-postgresql failed"* || "$2" == *"IPv4 discovery failed"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a Docker inspect error makes the writer exit non-zero" test "${T_RC}" -ne 0
    t_check "a Docker inspect error does not print writer success" \
        bash -c '[[ "$1" != *"D5 database URL file is ready"* ]]' _ "${T_OUT}"
    t_check "a Docker inspect error removes the previous URL file and leaves no new file" \
        test ! -e "${url_file}"
    t_check "a Docker inspect error does not print the password" t_no_secret_in "${T_OUT}" "${secret}"
    t_check "a Docker inspect error does not print the URL" \
        bash -c '[[ "$1" != *"postgresql://"* ]]' _ "${T_OUT}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the inspect-error check" test "${T_RC}" -eq 0
    : > "${docker_log}"
    STUB_DOCKER_INSPECT_FAIL=1
    decode_d5_url_ipv4_with_returning_fail
    t_check "a returning fail() still makes endpoint discovery exit non-zero" \
        test "${T_RC}" -ne 0
    t_check "a returning fail() does not leak a discovered IPv4" \
        bash -c '[[ "$1" != *"172.30.11.8"* && "$1" != *"172.21.0.4"* && "$1" != *"172.21.0.5"* ]]' \
        _ "${T_OUT}"
    t_check "a returning fail() uses only the stub Docker command" \
        bash -c 'log="$(cat "$1")"; [[ "$log" == *"inspect"* && "$log" != *"172.21.0.4"* ]]' \
        _ "${docker_log}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the returning-fail check" test "${T_RC}" -eq 0
    decode_d5_url_reset_stub
    STUB_DOCKER_FAIL_AFTER_OUTPUT=1
    decode_d5_url_wrappers_fail_after_output
    t_check "inspect wrappers return non-zero after Docker prints output and then fails" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"inspect_rc=1"* && "$2" == *"network_rc=1"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "inspect wrappers do not return partial Docker output as a valid IPv4" \
        bash -c '[[ "$1" == *"inspect_out="* && "$1" != *"inspect_out=172.30.11.8"* && "$1" != *"network_out=172.30.11.0/24"* ]]' \
        _ "${T_OUT}"
    decode_d5_url_run
    t_check "a Docker inspect that prints IPv4 and then fails does not create database.url" \
        bash -c '(( $1 != 0 )) && [[ ! -e "$2" ]]' _ "${T_RC}" "${url_file}"
    t_check "a Docker inspect that prints IPv4 and then fails does not print the password or URL" \
        bash -c '[[ "$1" != *"$2"* && "$1" != *"postgresql://"* ]]' _ "${T_OUT}" "${secret}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the fail-after-output check" test "${T_RC}" -eq 0
    STUB_DOCKER_IP=172.30.11.999
    decode_d5_url_run
    t_check "an invalid discovered IPv4 is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"invalid"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "an invalid discovered IPv4 removes the previous URL file" test ! -e "${url_file}"

    decode_d5_url_reset_stub
    decode_d5_url_run
    t_check "the URL file is restored after the invalid-address check" test "${T_RC}" -eq 0
    STUB_DOCKER_IP=""
    decode_d5_url_run
    t_check "an empty discovered IPv4 is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "an empty discovered IPv4 removes the previous URL file" test ! -e "${url_file}"
    t_check "an empty discovered IPv4 does not fall back to a historical address" \
        bash -c '[[ "$1" != *"172.21.0.4"* && "$1" != *"172.21.0.5"* ]]' _ "${T_OUT}"

    decode_d5_url_reset_stub
    STUB_DOCKER_IP=172.30.11.8
    decode_d5_url_run
    t_check "a valid discovered IPv4 creates the URL file" \
        bash -c '(( $1 == 0 )) && grep -q "@172.30.11.8:5432/sjv$" "$2"' _ "${T_RC}" "${url_file}"
    t_check "the discovered URL write keeps the password out of output and Docker argv" \
        bash -c '[[ "$1" != *"$3"* && "$2" != *"$3"* && "$1" != *"postgresql://"* ]]' \
        _ "${T_OUT}" "$(cat "${docker_log}")" "${secret}"

    t_check "a failed URL preparation is required before D5 can start" \
        bash -c '[[ "$(cat "$1")" == *"Requires="*"sjv-decode-d5-url.service"* && "$(cat "$1")" == *"After="*"sjv-decode-d5-url.service"* ]]' \
        _ "${d5_unit}"
    t_check "repeated D5 starts re-run URL preparation" \
        bash -c '[[ "$(cat "$1")" == *"RemainAfterExit=no"* && "$(cat "$2")" == *"RemainAfterExit=no"* ]]' \
        _ "${d5_unit}" "${url_unit}"
    t_check "D5 itself still has no Docker socket" \
        bash -c '[[ "$(cat "$1")" == *"/run/docker.sock"* && "$(cat "$1")" == *"User=sjv-decode-d5"* ]]' \
        _ "${d5_unit}"
    t_check "URL preparation stays root-only and runs the Git checkout script" \
        bash -c '[[ "$(cat "$1")" == *"User=root"* && "$(cat "$1")" == *"ExecStart=/incus-dir/git/Infrastructure-sjv/scripts/write-decode-d5-url.sh"* ]]' \
        _ "${url_unit}"
    decode_d5_url_verify_unit "${url_unit}"
    decode_d5_url_verify_unit "${d5_unit}"

    before="$(sha256sum < "${url_file}")"
    state_dir="${test_base}/sjv-decode-d5"

    chmod 0755 "${state_dir}"
    decode_d5_url_run
    t_check "a wrong directory mode is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"mode is not 700"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a wrong directory mode keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${url_file}")"
    chmod 0700 "${state_dir}"

    if [[ "$(id -u)" -eq 0 ]]; then
        saved_owner="$(stat -c '%u:%g' "${state_dir}")"
        chown 65534:65534 "${state_dir}"
        decode_d5_url_run
        t_check "a wrong directory owner is refused" \
            bash -c '(( $1 != 0 )) && [[ "$2" == *"owner is not the current user"* ]]' _ "${T_RC}" "${T_OUT}"
        t_check "a wrong directory owner keeps the previous URL file" \
            test "${before}" = "$(sha256sum < "${url_file}")"
        chown "${saved_owner}" "${state_dir}"
    else
        t_skip "wrong directory owner check needs root to change ownership"
    fi

    mv -- "${state_dir}" "${state_dir}.real"
    ln -s "${state_dir}.real" "${state_dir}"
    decode_d5_url_run
    t_check "a symlink URL directory is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"symlink"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a symlink URL directory keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${state_dir}.real/database.url")"
    rm -f -- "${state_dir}"
    mv -- "${state_dir}.real" "${state_dir}"

    rm -f -- "${url_file}" "${env_file}" "${docker_log}" "${stub_dir}/docker"
    rm -f -- "${nodocker_dir}"/* "${noawk_dir}"/*
    rmdir -- "${nodocker_dir}" "${noawk_dir}" "${stub_dir}" \
        "${test_base}/sjv-decode-d5" "${test_base}/stacks/infrastructure-sjv" \
        "${test_base}/stacks" "${test_base}" "${url_parent}"
}

test_decode_d5_runtime_dirs() {
    print_section "Decode D5 runtime directories"
    local runtime_parent="${TEST_TMP_ROOT}/d5rt.${T_RUN_DIR##*/}"
    local test_base="${runtime_parent}/base"
    local runtime_dir venv_dir saved_owner
    local installer="${REPO_ROOT}/scripts/install-decode-d5-runtime.sh"

    mkdir -m 700 "${runtime_parent}"
    mkdir -m 700 "${test_base}"
    runtime_dir="${test_base}/opt-sjv-decode-d5"
    venv_dir="${runtime_dir}/venv"

    mkdir -m 0755 "${runtime_dir}"
    chmod 0775 "${runtime_dir}"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" "${installer}"
    t_check "a group-writable runtime directory is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"writable by group or others"* ]]' _ "${T_RC}" "${T_OUT}"
    chmod 0755 "${runtime_dir}"

    if [[ "$(id -u)" -eq 0 ]]; then
        saved_owner="$(stat -c '%u:%g' "${runtime_dir}")"
        chown 65534:65534 "${runtime_dir}"
        t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" "${installer}"
        t_check "a runtime directory owned by another account is refused" \
            bash -c '(( $1 != 0 )) && [[ "$2" == *"owner is not the required account"* ]]' _ "${T_RC}" "${T_OUT}"
        chown "${saved_owner}" "${runtime_dir}"
    else
        t_skip "runtime directory owner check needs root to change ownership"
    fi

    mkdir -m 0755 "${test_base}/venv-target"
    ln -s "${test_base}/venv-target" "${venv_dir}"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" "${installer}"
    t_check "a symlink venv is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"symlink"* ]]' _ "${T_RC}" "${T_OUT}"
    rm -f -- "${venv_dir}"
    rmdir -- "${test_base}/venv-target" "${runtime_dir}" "${test_base}" "${runtime_parent}"
}

run_decode_d5_url_tests() {
    print_header "Decode D5 database URL file"
    test_decode_d5_url
    test_decode_d5_runtime_dirs
}
