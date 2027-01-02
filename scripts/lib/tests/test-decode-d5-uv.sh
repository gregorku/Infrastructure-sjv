#!/usr/bin/env bash
# Isolated checks for uv version enforcement in
# scripts/install-decode-d5-runtime.sh. Uses a stub uv on PATH. Never runs
# a real uv sync and never touches production runtime paths.
# shellcheck disable=SC2016

DECODE_D5_UV_INSTALLER="${REPO_ROOT}/scripts/install-decode-d5-runtime.sh"

decode_d5_uv_read_repo_version() {
    local line extra=""
    line=""
    extra=""
    {
        if ! IFS= read -r line; then
            [[ -n "${line}" ]] || return 1
        fi
        if IFS= read -r extra || [[ -n "${extra}" ]]; then
            return 1
        fi
    } < "${REPO_ROOT}/.uv-version"
    printf '%s\n' "${line}"
}

decode_d5_uv_link_host_cmds() {
    local dest="$1" cmd src
    for cmd in awk base64 bash cat chmod cmp cp date dirname env find findmnt \
        flock grep head id install ln mktemp python3 rm sh sort stat tr uname \
        whoami; do
        src="$(command -v "${cmd}" || true)"
        [[ "${src}" == /* ]] || continue
        ln -s -- "${src}" "${dest}/${cmd}"
    done
}

decode_d5_uv_write_stub() {
    local dest="$1"
    cat > "${dest}/uv" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "${1:-}" == "--version" || "${1:-}" == "-V" ]]; then
    printf 'uv %s\n' "${STUB_UV_VERSION:?}"
    exit 0
fi
printf '%s\n' "$*" >> "${STUB_UV_LOG:?}"
exit 0
EOF
    chmod 0755 "${dest}/uv"
}

decode_d5_uv_run_installer() {
    local test_base="$1" stub_path="$2" sync_log="$3"
    shift 3
    : > "${sync_log}"
    t_run env NO_COLOR=1 \
        SJV_TEST_BASE_DIR="${test_base}" \
        PATH="${stub_path}" \
        STUB_UV_LOG="${sync_log}" \
        "$@" \
        "${DECODE_D5_UV_INSTALLER}"
}

test_decode_d5_uv_version() {
    print_section "Decode D5 uv version"
    local parent="${TEST_TMP_ROOT}/d5uv.${T_RUN_DIR##*/}"
    local test_base="${parent}/base"
    local runtime_dir stub_dir sync_log required other
    local installer="${DECODE_D5_UV_INSTALLER}"

    mkdir -m 700 "${parent}"
    mkdir -m 700 "${test_base}"
    runtime_dir="${test_base}/opt-sjv-decode-d5"
    stub_dir="${parent}/bin"
    sync_log="${parent}/uv-sync.log"
    mkdir -m 0755 "${runtime_dir}"
    mkdir -m 700 "${stub_dir}"
    decode_d5_uv_link_host_cmds "${stub_dir}"
    decode_d5_uv_write_stub "${stub_dir}"

    t_check "project root contains the binding uv version file" \
        test -f "${REPO_ROOT}/.uv-version"
    t_check "binding uv version file is not a symlink" \
        test ! -L "${REPO_ROOT}/.uv-version"
    required=""
    if ! required="$(decode_d5_uv_read_repo_version)"; then
        required=""
    fi
    t_check "binding uv version file contains exactly one line" \
        test -n "${required}"
    t_check "binding uv version file contains one valid X.Y.Z version" \
        bash -c '[[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]' _ "${required}"
    if [[ "${required}" == "0.0.0" ]]; then
        other="0.0.1"
    else
        other="0.0.0"
    fi

    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${required}"
    t_check "uv ${required} is accepted before the test-mode install refusal" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Test mode cannot install the D5 runtime"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "accepted uv version does not run uv sync in test mode" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${other}"
    t_check "a different uv version is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"does not match the required version"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a different uv version does not run uv sync" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${required}" \
        SJV_TEST_UV_VERSION_FILE="${test_base}/missing.uv-version"
    t_check "a missing .uv-version is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Required uv version file is missing"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a missing .uv-version does not run uv sync" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    printf '%s\n' "latest" > "${test_base}/invalid.uv-version"
    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${required}" \
        SJV_TEST_UV_VERSION_FILE="${test_base}/invalid.uv-version"
    t_check "an invalid .uv-version is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"does not contain a valid uv version"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "an invalid .uv-version does not run uv sync" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    printf '%s\n%s\n' "${required}" "${other}" > "${test_base}/two.uv-version"
    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${required}" \
        SJV_TEST_UV_VERSION_FILE="${test_base}/two.uv-version"
    t_check "a .uv-version with two values is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"exactly one uv version"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a .uv-version with two values does not run uv sync" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    printf '%s\n\n' "${required}" > "${test_base}/blank.uv-version"
    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${required}" \
        SJV_TEST_UV_VERSION_FILE="${test_base}/blank.uv-version"
    t_check "a .uv-version with a trailing empty line is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"exactly one uv version"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a .uv-version with a trailing empty line does not run uv sync" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    rm -f -- "${stub_dir}/uv"
    decode_d5_uv_run_installer "${test_base}" "${stub_dir}" "${sync_log}" \
        STUB_UV_VERSION="${required}"
    t_check "a missing uv command is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Required command not found: uv"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a missing uv command does not run uv sync" \
        bash -c '[[ ! -s "$1" ]]' _ "${sync_log}"

    t_check "the D5 installer still exists after the uv version checks" test -x "${installer}"

    rm -f -- "${sync_log}" "${test_base}/invalid.uv-version" "${test_base}/two.uv-version" \
        "${test_base}/blank.uv-version"
    find "${stub_dir}" -depth -mindepth 1 -delete
    rmdir -- "${stub_dir}" "${runtime_dir}" "${test_base}" "${parent}"
}

run_decode_d5_uv_tests() {
    print_header "Decode D5 uv version"
    test_decode_d5_uv_version
}
