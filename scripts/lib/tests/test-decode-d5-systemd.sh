#!/usr/bin/env bash
# Isolated checks for scripts/install-decode-d5-systemd.sh.
# Stubs install and systemctl. Writes only under .test-tmp.
# Never talks to production systemd and never installs units on the host.
# shellcheck disable=SC2016

DECODE_D5_SYSTEMD_INSTALLER="${REPO_ROOT}/scripts/install-decode-d5-systemd.sh"

decode_d5_systemd_link_host_cmds() {
    local dest="$1" cmd src
    for cmd in awk base64 bash cat chmod cmp cp date dirname env find findmnt \
        flock grep head id ln mkdir mktemp mv readlink rm sh sort stat tr uname whoami; do
        src="$(command -v "${cmd}" || true)"
        [[ "${src}" == /* ]] || continue
        ln -s -- "${src}" "${dest}/${cmd}"
    done
}

decode_d5_systemd_write_stubs() {
    local dest="$1"
    cat > "${dest}/install" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
log="${STUB_INSTALL_LOG:?}"
printf '%s\n' "$*" >> "${log}"
real="${STUB_INSTALL_REAL:?}"
exec "${real}" "$@"
EOF
    cat > "${dest}/systemctl" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
log="${STUB_SYSTEMCTL_LOG:?}"
printf '%s\n' "$*" >> "${log}"
case "${1:-}" in
    daemon-reload)
        [[ $# -eq 1 ]] || exit 1
        exit 0
        ;;
    *)
        printf '%s\n' "refusing systemctl $*" >&2
        exit 1
        ;;
esac
EOF
    cat > "${dest}/systemd-detect-virt" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
virt="${STUB_SYSTEMD_DETECT_VIRT:-lxc}"
if [[ "${1:-}" != "--container" || $# -ne 1 ]]; then
    printf '%s\n' "refusing systemd-detect-virt $*" >&2
    exit 1
fi
printf '%s\n' "${virt}"
if [[ "${virt}" == "none" || -z "${virt}" ]]; then
    exit 1
fi
exit 0
EOF
    chmod 0755 "${dest}/install" "${dest}/systemctl" "${dest}/systemd-detect-virt"
}

decode_d5_systemd_write_os_release() {
    local dest="$1" os_id="$2"
    printf 'ID=%s\n' "${os_id}" > "${dest}"
    chmod 0644 "${dest}"
}

decode_d5_systemd_run() {
    local test_base="$1" stub_path="$2" install_log="$3" systemctl_log="$4"
    shift 4
    t_run env NO_COLOR=1 \
        SJV_TEST_BASE_DIR="${test_base}" \
        SJV_TEST_OS_RELEASE="${DECODE_D5_SYSTEMD_OS_RELEASE}" \
        PATH="${stub_path}" \
        STUB_INSTALL_LOG="${install_log}" \
        STUB_SYSTEMCTL_LOG="${systemctl_log}" \
        STUB_INSTALL_REAL="${DECODE_D5_SYSTEMD_INSTALL_REAL}" \
        STUB_SYSTEMD_DETECT_VIRT="${STUB_SYSTEMD_DETECT_VIRT:-lxc}" \
        "$@" \
        "${DECODE_D5_SYSTEMD_INSTALLER}"
}

test_decode_d5_systemd_install() {
    print_section "Decode D5 systemd unit installation"
    local parent="${TEST_TMP_ROOT}/d5sys.${T_RUN_DIR##*/}"
    local test_base="${parent}/base"
    local stub_dir="${parent}/bin"
    local unit_dir src_dir install_log systemctl_log os_release
    local url_dest d5_dest
    local installer="${DECODE_D5_SYSTEMD_INSTALLER}"
    local real_install=""

    t_check "install-decode-d5-systemd.sh exists and is executable" test -x "${installer}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${installer}" --help
    t_check "install-decode-d5-systemd.sh --help exits 0" test "${T_RC}" -eq 0
    t_check "install-decode-d5-systemd.sh --help names both units and daemon-reload" \
        bash -c '[[ "$1" == *"sjv-decode-d5-url.service"* && "$1" == *"sjv-decode-d5.service"* && "$1" == *"daemon-reload"* ]]' _ "${T_OUT}"

    real_install="$(command -v install || true)"
    t_check "a real install command is available for the stub wrapper" test -n "${real_install}"
    DECODE_D5_SYSTEMD_INSTALL_REAL="${real_install}"

    mkdir -m 700 "${parent}"
    mkdir -m 700 "${test_base}"
    mkdir -m 700 "${stub_dir}"
    unit_dir="${test_base}/etc/systemd/system"
    src_dir="${parent}/src"
    install_log="${parent}/install.log"
    systemctl_log="${parent}/systemctl.log"
    mkdir -p "${test_base}/etc/systemd/system"
    chmod 0755 "${test_base}/etc" "${test_base}/etc/systemd" "${unit_dir}"
    mkdir -m 700 "${src_dir}"
    os_release="${parent}/os-release"
    DECODE_D5_SYSTEMD_OS_RELEASE="${os_release}"
    STUB_SYSTEMD_DETECT_VIRT=lxc
    decode_d5_systemd_write_os_release "${os_release}" debian
    decode_d5_systemd_link_host_cmds "${stub_dir}"
    decode_d5_systemd_write_stubs "${stub_dir}"
    : > "${install_log}"
    : > "${systemctl_log}"
    url_dest="${unit_dir}/sjv-decode-d5-url.service"
    d5_dest="${unit_dir}/sjv-decode-d5.service"

    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "Debian with an LXC container is allowed" test "${T_RC}" -eq 0
    t_check "Debian with a regular os-release file is allowed" test "${T_RC}" -eq 0
    t_check "the installer copies both D5 units" \
        bash -c '(( $1 == 0 )) && [[ -f "$2" && -f "$3" && ! -L "$2" && ! -L "$3" ]]' \
        _ "${T_RC}" "${url_dest}" "${d5_dest}"
    t_check "installed D5 units keep mode 0644" \
        bash -c '[[ "$(stat -c %a "$1")" == 644 && "$(stat -c %a "$2")" == 644 ]]' \
        _ "${url_dest}" "${d5_dest}"
    t_check "the installer calls install for both unit files" \
        bash -c 'log="$(cat "$1")"; [[ "$log" == *"sjv-decode-d5-url.service"* && "$log" == *"sjv-decode-d5.service"* && "$log" == *"-m 0644"* ]]' \
        _ "${install_log}"
    t_check "the installer calls systemctl daemon-reload" \
        bash -c '[[ "$(cat "$1")" == "daemon-reload" ]]' _ "${systemctl_log}"
    t_check "the installer never calls enable, start or restart" \
        bash -c 'log="$(cat "$1")
$(cat "$2")"
[[ "$log" != *"enable"* && "$log" != *" start"* && "$log" != *"restart"* && "$log" != *"start "* ]]' \
        _ "${install_log}" "${systemctl_log}"
    t_check "the installer writes units only under the test directory" \
        bash -c '[[ "$1" == *"$2/etc/systemd/system/sjv-decode-d5-url.service"* && "$1" == *"$2/etc/systemd/system/sjv-decode-d5.service"* ]]' \
        _ "$(cat "${install_log}")" "${test_base}"

    : > "${install_log}"
    : > "${systemctl_log}"
    STUB_SYSTEMD_DETECT_VIRT=none
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "Debian without an LXC container is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"LXC"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "Debian without LXC does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"

    : > "${install_log}"
    : > "${systemctl_log}"
    STUB_SYSTEMD_DETECT_VIRT=docker
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "another container virtualization type is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"lxc"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "another virtualization type does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"
    STUB_SYSTEMD_DETECT_VIRT=lxc

    mkdir -m 700 "${parent}/etc" "${parent}/usr"
    mkdir -m 700 "${parent}/usr/lib"
    decode_d5_systemd_write_os_release "${parent}/usr/lib/os-release" debian
    ln -s ../usr/lib/os-release "${parent}/etc/os-release"
    DECODE_D5_SYSTEMD_OS_RELEASE="${parent}/etc/os-release"
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "Debian with the standard os-release symlink is allowed" test "${T_RC}" -eq 0
    t_check "the standard os-release symlink still reloads systemd" \
        bash -c '[[ "$(cat "$1")" == "daemon-reload" ]]' _ "${systemctl_log}"
    t_check "the standard os-release symlink still copies both D5 units" \
        bash -c '[[ -f "$1" && -f "$2" && ! -L "$1" && ! -L "$2" ]]' \
        _ "${url_dest}" "${d5_dest}"

    rm -f -- "${url_dest}" "${d5_dest}"
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_write_os_release "${parent}/other-os-release" debian
    rm -f -- "${parent}/etc/os-release"
    ln -s "${parent}/other-os-release" "${parent}/etc/os-release"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "an os-release symlink to an unexpected path is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"unexpected path"* || "$2" == *"symlink"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "an unexpected os-release symlink does not install units" \
        bash -c '[[ ! -e "$1" && ! -e "$2" && ! -s "$3" ]]' \
        _ "${url_dest}" "${d5_dest}" "${install_log}"
    t_check "an unexpected os-release symlink does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"

    rm -f -- "${parent}/etc/os-release"
    ln -s "${parent}/missing-os-release" "${parent}/etc/os-release"
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "a dangling os-release symlink is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"dangling"* || "$2" == *"missing"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a dangling os-release symlink does not install units" \
        bash -c '[[ ! -e "$1" && ! -e "$2" && ! -s "$3" ]]' \
        _ "${url_dest}" "${d5_dest}" "${install_log}"
    t_check "a dangling os-release symlink does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"

    rm -f -- "${parent}/etc/os-release"
    DECODE_D5_SYSTEMD_OS_RELEASE="${parent}/etc/os-release"
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "a missing os-release file is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"missing"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a missing os-release file does not install units" \
        bash -c '[[ ! -e "$1" && ! -e "$2" && ! -s "$3" ]]' \
        _ "${url_dest}" "${d5_dest}" "${install_log}"
    t_check "a missing os-release file does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"

    DECODE_D5_SYSTEMD_OS_RELEASE="${os_release}"
    decode_d5_systemd_write_os_release "${os_release}" ubuntu
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "an os-release file whose ID is not debian is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Debian"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a non-Debian os-release file does not install units" \
        bash -c '[[ ! -e "$1" && ! -e "$2" && ! -s "$3" ]]' \
        _ "${url_dest}" "${d5_dest}" "${install_log}"
    t_check "a non-Debian os-release file does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"
    decode_d5_systemd_write_os_release "${os_release}" debian

    rm -f -- "${url_dest}" "${d5_dest}"
    ln -s /etc "${parent}/os-release-dir-escape"
    DECODE_D5_SYSTEMD_OS_RELEASE="${parent}/os-release-dir-escape/os-release"
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "an os-release parent directory symlink outside TEST_TMP_ROOT is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"TEST_TMP_ROOT"* || "$2" == *"must stay under"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "an escaped os-release parent directory does not install units" \
        bash -c '[[ ! -e "$1" && ! -e "$2" && ! -s "$3" ]]' \
        _ "${url_dest}" "${d5_dest}" "${install_log}"
    t_check "an escaped os-release parent directory does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"
    rm -f -- "${parent}/os-release-dir-escape"
    DECODE_D5_SYSTEMD_OS_RELEASE="${os_release}"

    rm -f -- "${parent}/etc/os-release"
    rmdir -- "${parent}/etc"
    ln -s /etc "${parent}/etc"
    DECODE_D5_SYSTEMD_OS_RELEASE="${parent}/etc/os-release"
    : > "${install_log}"
    : > "${systemctl_log}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "an os-release symlink parent directory outside TEST_TMP_ROOT is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"TEST_TMP_ROOT"* || "$2" == *"must stay under"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "an escaped os-release symlink parent does not install units" \
        bash -c '[[ ! -e "$1" && ! -e "$2" && ! -s "$3" ]]' \
        _ "${url_dest}" "${d5_dest}" "${install_log}"
    t_check "an escaped os-release symlink parent does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"
    rm -f -- "${parent}/etc"
    mkdir -m 700 "${parent}/etc"
    DECODE_D5_SYSTEMD_OS_RELEASE="${os_release}"

    : > "${install_log}"
    : > "${systemctl_log}"
    rm -f -- "${src_dir}/sjv-decode-d5-url.service" "${src_dir}/sjv-decode-d5.service"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}" \
        SJV_TEST_D5_SYSTEMD_SRC="${src_dir}"
    t_check "missing source unit files are refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"missing"* || "$2" == *"not a regular file"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "missing source files do not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"

    cp -- "${REPO_ROOT}/ops/systemd/sjv-decode-d5-url.service" "${src_dir}/sjv-decode-d5-url.service"
    ln -s "${REPO_ROOT}/ops/systemd/sjv-decode-d5.service" "${src_dir}/sjv-decode-d5.service"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}" \
        SJV_TEST_D5_SYSTEMD_SRC="${src_dir}"
    t_check "a symlink source unit file is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"symlink"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "an invalid source unit does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"
    rm -f -- "${src_dir}/sjv-decode-d5.service"

    printf '%s\n' "not a unit" > "${src_dir}/sjv-decode-d5.service"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}" \
        SJV_TEST_D5_SYSTEMD_SRC="${src_dir}"
    t_check "an invalid source unit file is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"not a systemd unit file"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "an invalid source unit still does not call daemon-reload" \
        bash -c '[[ ! -s "$1" ]]' _ "${systemctl_log}"

    rm -f -- "${url_dest}"
    ln -s "${parent}/missing-unit" "${url_dest}"
    decode_d5_systemd_run "${test_base}" "${stub_dir}" "${install_log}" "${systemctl_log}"
    t_check "an existing destination symlink is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"symlink"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a destination symlink is left in place" test -L "${url_dest}"
    rm -f -- "${url_dest}"

    rm -f -- "${src_dir}/sjv-decode-d5-url.service" "${src_dir}/sjv-decode-d5.service"
    rm -f -- "${d5_dest}" "${install_log}" "${systemctl_log}" "${os_release}" \
        "${parent}/etc/os-release" "${parent}/usr/lib/os-release" \
        "${parent}/other-os-release" "${parent}/missing-os-release" \
        "${parent}/os-release-dir-escape" \
        "${stub_dir}/install" "${stub_dir}/systemctl" "${stub_dir}/systemd-detect-virt"
    rm -f -- "${stub_dir}"/*
    rmdir -- "${src_dir}" "${stub_dir}" "${unit_dir}" \
        "${test_base}/etc/systemd" "${test_base}/etc" "${test_base}" \
        "${parent}/etc" "${parent}/usr/lib" "${parent}/usr" "${parent}"
}

run_decode_d5_systemd_tests() {
    print_header "Decode D5 systemd unit installation"
    test_decode_d5_systemd_install
}
