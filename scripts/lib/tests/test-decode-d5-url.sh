#!/usr/bin/env bash
# Isolated checks for scripts/write-decode-d5-url.sh.
# Uses only a test .env under .test-tmp. No production database, app-kek
# or running service is contacted.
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

decode_d5_url_run() {
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_base}" "${DECODE_D5_URL_SH}"
}

test_decode_d5_url() {
    print_section "Decode D5 database URL file"
    local secret url_file env_file before after mode owner state_dir saved_owner
    local url_parent="${TEST_TMP_ROOT}/d5url.${T_RUN_DIR##*/}"
    local test_base="${url_parent}/base"

    t_check "write-decode-d5-url.sh exists and is executable" test -x "${DECODE_D5_URL_SH}"
    t_check "install-decode-d5-runtime.sh exists and is executable" \
        test -x "${REPO_ROOT}/scripts/install-decode-d5-runtime.sh"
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
    env_file="${test_base}/stacks/infrastructure-sjv/.env"
    url_file="${test_base}/sjv-decode-d5/database.url"

    decode_d5_url_write_env "${env_file}"
    secret="$(awk -F= '/^PG_DECODE_D5_PASSWORD=/ { print substr($0, index($0, "=") + 1) }' "${env_file}")"
    decode_d5_url_run
    t_check "the URL file is created" bash -c '(( $1 == 0 )) && [[ -f "$2" && ! -L "$2" ]]' _ "${T_RC}" "${url_file}"
    t_check "a successful write does not print the password" t_no_secret_in "${T_OUT}" "${secret}"
    t_check "a successful write does not print the URL" \
        bash -c '[[ "$1" != *"postgresql://"* ]]' _ "${T_OUT}"
    mode="$(stat -c %a "${url_file}")"
    owner="$(stat -c %u "${url_file}")"
    t_check "the URL file mode is 600" test "${mode}" = 600
    t_check "the URL file owner is the creating user in test mode" test "${owner}" = "$(id -u)"
    t_check "the URL file contains the D5 login and configured endpoint" \
        bash -c 'grep -q "^postgresql://sjv_decode_d5:" "$1" && grep -q "@172.30.11.4:5432/sjv$" "$1"' _ "${url_file}"

    before="$(sha256sum < "${url_file}")"
    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_PASSWORD=
    decode_d5_url_run
    t_check "a missing password is refused" \
        bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a missing password does not print a secret" t_no_secret_in "${T_OUT}" "${secret}"
    after="$(sha256sum < "${url_file}")"
    t_check "a missing password keeps the previous URL file" test "${before}" = "${after}"

    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_PASSWORD=set_pg_decode_d5_password
    decode_d5_url_run
    t_check "a password placeholder is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a password placeholder keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${url_file}")"
    t_check "a password placeholder does not print the previous secret" \
        t_no_secret_in "${T_OUT}" "${secret}"

    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_USER=sjv_worker
    decode_d5_url_run
    t_check "an incorrect D5 user is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "an incorrect D5 user keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${url_file}")"

    decode_d5_url_write_env "${env_file}"
    secret="$(awk -F= '/^PG_DECODE_D5_PASSWORD=/ { print substr($0, index($0, "=") + 1) }' "${env_file}")"
    decode_d5_url_run
    t_check "a second successful write replaces the URL file" test "${T_RC}" -eq 0
    after="$(sha256sum < "${url_file}")"
    t_check "atomic replacement changes the URL file content" test "${before}" != "${after}"
    t_check "the replaced URL file stays a regular 600 file" \
        bash -c '[[ -f "$1" && ! -L "$1" && "$(stat -c %a "$1")" == 600 ]]' _ "${url_file}"
    t_check "the replacement write does not print the password" t_no_secret_in "${T_OUT}" "${secret}"

    before="$(sha256sum < "${url_file}")"
    rm -f -- "${url_file}"
    ln -s "${test_base}/sjv-decode-d5/missing-target" "${url_file}"
    decode_d5_url_run
    t_check "a symlink URL path is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"symlink"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a refused symlink leaves the symlink in place" test -L "${url_file}"
    rm -f -- "${url_file}"

    decode_d5_url_write_env "${env_file}"
    decode_d5_url_run
    t_check "the URL file can be created again after the symlink check" test "${T_RC}" -eq 0
    before="$(cat "${url_file}")"
    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_HOST=set_pg_decode_d5_host
    decode_d5_url_run
    t_check "a host placeholder is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a failed host check keeps the previous URL file" \
        test "${before}" = "$(cat "${url_file}")"

    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_HOST=172.30.11.5
    decode_d5_url_run
    t_check "a valid IPv4 host is accepted" test "${T_RC}" -eq 0
    t_check "the URL file records the valid IPv4 host" \
        bash -c 'grep -q "@172.30.11.5:5432/sjv$" "$1"' _ "${url_file}"

    before="$(sha256sum < "${url_file}")"
    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_HOST=172.30.11.999
    decode_d5_url_run
    t_check "an invalid IPv4 host is refused" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "an invalid IPv4 host keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${url_file}")"

    decode_d5_url_write_env "${env_file}" PG_DECODE_D5_HOST=sjv-postgresql
    decode_d5_url_run
    t_check "a hostname is refused as the D5 host" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a hostname keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${url_file}")"

    decode_d5_url_write_env "${env_file}" "PG_DECODE_D5_HOST=postgresql://172.30.11.4:5432/sjv"
    decode_d5_url_run
    t_check "a URL is refused as the D5 host" bash -c '(( $1 != 0 ))' _ "${T_RC}"
    t_check "a URL host keeps the previous URL file" \
        test "${before}" = "$(sha256sum < "${url_file}")"

    decode_d5_url_write_env "${env_file}"
    decode_d5_url_run
    t_check "the URL file is ready before the directory checks" test "${T_RC}" -eq 0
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

    rm -f -- "${url_file}" "${env_file}"
    rmdir -- "${test_base}/sjv-decode-d5" "${test_base}/stacks/infrastructure-sjv" \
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
