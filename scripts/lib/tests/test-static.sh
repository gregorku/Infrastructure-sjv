#!/usr/bin/env bash
# Static checks of the repository: syntax, forbidden constructs, secrets
# hygiene and consistency between .env.example and ENV_POLICY.
# shellcheck disable=SC2016,SC2034
# SC2016: detector samples are literal text. SC2034: arrays are passed by name.

# Shell files checked by these tests. This file is excluded from the
# pattern scan because it necessarily contains the forbidden patterns.
static_shell_files() {
    find "${REPO_ROOT}/scripts" "${REPO_ROOT}/postgresql" "${REPO_ROOT}/app" -type f -name '*.sh' -print | sort
}

# Exact relative paths of the disposable IT harnesses (general Docker allowlist only).
STATIC_ISOLATED_SCHEMA_REL='app/backend/tests/isolated-schema-test.sh'
STATIC_ISOLATED_MQTT_REL='app/backend/tests/isolated-mqtt-collector-test.sh'
STATIC_ISOLATED_BACKEND_UNIT_REL='app/backend/tests/isolated-backend-unit-test.sh'

# Prints non-comment lines matching an extended regex as file:line: text.
# The regex is passed through the environment because awk -v would
# interpret its backslashes.
static_grep_code() {
    local regex="$1" file
    shift
    for file in "$@"; do
        [[ "${file}" == */lib/tests/test-static.sh ]] && continue
        STATIC_RE="${regex}" awk -v f="${file#"${REPO_ROOT}"/}" '
            /^[[:space:]]*#/ { next }
            $0 ~ ENVIRON["STATIC_RE"] { printf "%s:%d: %s\n", f, NR, $0 }
        ' "${file}"
    done
}

# Same detector as static_grep_code, but the hit prefix is an explicit relative label.
# Used by canaries so temp files exercise the real allowlist filters.
static_grep_code_labeled() {
    local label="$1" regex="$2" file="$3"
    STATIC_RE="${regex}" awk -v f="${label}" '
        /^[[:space:]]*#/ { next }
        $0 ~ ENVIRON["STATIC_RE"] { printf "%s:%d: %s\n", f, NR, $0 }
    ' "${file}"
}

# Shared filters used by static_test_forbidden and Docker canaries (must stay identical).

# General "any docker command" allowlist: production helper + exact IT harness paths.
static_docker_filter_general() {
    grep -v '^scripts/lib/deploy/docker.sh:' \
        | grep -v "^${STATIC_ISOLATED_SCHEMA_REL}:" \
        | grep -v "^${STATIC_ISOLATED_MQTT_REL}:" \
        | grep -v "^${STATIC_ISOLATED_BACKEND_UNIT_REL}:" \
        || true
}

# Never-allowed Docker ops: scanned in every shell file, including the IT harness.
# Plain `docker run` and `network rm` are intentionally absent — the labeled
# disposable schema harness and the pinned mosquitto_passwd helper need them.
static_docker_never_ops_re() {
    printf '%s\n' '--privileged|docker[[:space:]]+system([[:space:]]|$)|docker[[:space:]]+volume([[:space:]]|$)|compose[[:space:]]+down([[:space:]]|$)|compose[[:space:]]+rm([[:space:]]|$)'
}

static_docker_filter_never_ops() {
    cat
}

# Production-destructive ops: forbidden outside docker.sh / fake-docker / IT harness.
# The exact N4 restore helper may use docker run only. The match is command-shaped
# so a test assertion that only mentions the command text is not treated as an invocation.
# Command position includes if/elif/while/until, optional !, and && / ||.
static_docker_prod_destructive_re() {
    printf '%s\n' 'network[[:space:]]+rm|network[[:space:]]+remove|(^[[:space:]]*|&&[[:space:]]*|\|\|[[:space:]]*|[;&|(][[:space:]]*|\$\([[:space:]]*|then[[:space:]]+|do[[:space:]]+|if[[:space:]]+(![[:space:]]+)?|elif[[:space:]]+|while[[:space:]]+|until[[:space:]]+)docker[[:space:]]+run'
}

# Keep N4 network rm/remove hits. Drop only exact-path N4 docker-run hits.
static_docker_filter_n4_allowed_run() {
    awk '
        index($0, "scripts/lib/restore/n4.sh:") == 1 {
            line = $0
            sub(/^scripts\/lib\/restore\/n4\.sh:[0-9]+: /, "", line)
            if (line ~ /network[[:space:]]+rm/ || line ~ /network[[:space:]]+remove/) {
                print
            }
            next
        }
        { print }
    '
}

static_docker_filter_prod_destructive() {
    grep -v '^scripts/lib/deploy/docker.sh:' \
        | grep -v "^${STATIC_ISOLATED_SCHEMA_REL}:" \
        | grep -v "^${STATIC_ISOLATED_MQTT_REL}:" \
        | grep -v "^${STATIC_ISOLATED_BACKEND_UNIT_REL}:" \
        | grep -v '^scripts/lib/tests/fixtures/dynsec/fake-docker-passwd.sh:' \
        | static_docker_filter_n4_allowed_run \
        || true
}

# Dedicated docker.sh allowlist: print unexpected docker invocation lines.
# Shared by static_test_forbidden and canaries — keep patterns identical.
static_docker_sh_unexpected_invocations() {
    local file="$1" line
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ "${line}" =~ ^[[:space:]]*# ]] && continue
        [[ "${line}" =~ ^[[:space:]]*(timeout[[:space:]].*[[:space:]])?docker[[:space:]] ]] || continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+network[[:space:]]+inspect([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+network[[:space:]]+ls([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+network[[:space:]]+create([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+inspect([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+exec([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+restart([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+compose([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*timeout[[:space:]].*[[:space:]]docker[[:space:]]+exec[[:space:]] ]] && continue
        # Dynsec bootstrap: digest-pinned, network-none mosquitto_passwd -U only.
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+run[[:space:]]+--rm[[:space:]]*(\\[[:space:]]*)?$ ]] && continue
        # N2 restore test: fixed inspect/run/stop/rm against live read-only
        # checks and disposable sjv-n2-* containers only.
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+image[[:space:]]+inspect([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+info([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+build([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+port([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+logs([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+stop([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+rm([[:space:]]|$) ]] && continue
        [[ "${line}" =~ ^[[:space:]]*docker[[:space:]]+run[[:space:]]+-d[[:space:]]*(\\[[:space:]]*)?$ ]] && continue
        printf '%s\n' "${line}"
    done < "${file}"
}

static_test_syntax() {
    print_section "Syntax (bash -n)"
    local file failed=0
    while IFS= read -r file; do
        if ! bash -n "${file}" 2>/dev/null; then
            t_fail "bash -n ${file#"${REPO_ROOT}"/}"
            failed=1
        fi
    done < <(static_shell_files)
    (( failed == 1 )) || t_pass "bash -n: all $(static_shell_files | wc -l) shell files parse"
}

static_test_headers() {
    print_section "Script headers and permissions"
    local file bad=()
    while IFS= read -r file; do
        [[ "$(head -n 1 "${file}")" == '#!/usr/bin/env bash' ]] || bad+=("${file#"${REPO_ROOT}"/}")
    done < <(static_shell_files)
    t_check "every shell file starts with #!/usr/bin/env bash" test "${#bad[@]}" -eq 0
    (( ${#bad[@]} == 0 )) || printf '    %s\n' "${bad[@]}"

    bad=()
    for file in "${REPO_ROOT}"/scripts/*.sh; do
        [[ "${file}" == */config.sh ]] && continue
        head -n 5 "${file}" | grep -qx 'set -Eeuo pipefail' || bad+=("${file##*/}: no set -Eeuo pipefail")
        [[ -x "${file}" ]] || bad+=("${file##*/}: not executable")
        grep -q '^log_install_err_trap$' "${file}" || [[ "${file}" == */test.sh || "${file}" == */shellcheck.sh ]] \
            || bad+=("${file##*/}: no error trap")
    done
    t_check "entry scripts use strict mode, error trap and are executable" test "${#bad[@]}" -eq 0
    (( ${#bad[@]} == 0 )) || printf '    %s\n' "${bad[@]}"
}

static_test_forbidden() {
    print_section "Forbidden constructs"
    local -a files
    mapfile -t files < <(static_shell_files)
    # Command names are matched only in command position, so the same words
    # inside messages and test descriptions do not count.
    local cmd_pos='(^[[:space:]]*|[;&|(][[:space:]]*|\$\([[:space:]]*|then[[:space:]]+|do[[:space:]]+)'
    local -a checks=(
        'eval|(^|[^A-Za-z0-9_])eval([[:space:]]|$)'
        'shell tracing (set -x)|set[[:space:]]+-[A-Za-z]*x|set[[:space:]]+-o[[:space:]]+xtrace'
        'download piped into a shell|(curl|wget)[^|]*\|[[:space:]]*(sudo[[:space:]]+)?(ba)?sh'
        'world-writable or recursive chmod|chmod[[:space:]]+(-R|[0-7]{2,3}[2367]([[:space:]]|$)|a\+w|o\+w)'
        "sudo|${cmd_pos}sudo([[:space:]]|\$)"
        "Docker commands outside scripts/lib/deploy/docker.sh|${cmd_pos}docker([[:space:]]|\$)"
        "external infrastructure commands|${cmd_pos}(zfs|zpool|incus|nixos-rebuild|restic|rest-server|wg|wg-quick|nft|iptables|systemctl)([[:space:]]|\$)"
        'secret variable printed|(echo|printf|info|ok|warn|error|fail)[^#]*\$\{?[A-Z_]*(PASSWORD|SECRET|TOKEN)'
        'source of an .env file|(source|\.)[[:space:]]+[^[:space:]]*\.env([[:space:]]|"|$)'
    )
    # One offending sample per check, in the same order; each must be detected.
    local -a samples=(
        'eval "${cmd}"'
        'set -x'
        'curl -fsSL https://example.org/x | sudo bash'
        'chmod 0777 "${dir}"'
        'sudo true'
        'docker compose up -d'
        'if true; then zfs create pool/x; fi'
        'printf "%s\n" "${PG_API_PASSWORD}"'
        'source "${STACK_DIR}/.env"'
    )
    local canary="${T_RUN_DIR}/canary.sh" i
    local entry label regex hits
    for i in "${!checks[@]}"; do
        regex="${checks[${i}]#*|}"
        printf '%s\n' "${samples[${i}]}" > "${canary}"
        if [[ -n "$(static_grep_code "${regex}" "${canary}")" ]]; then
            t_pass "detector works: ${checks[${i}]%%|*}"
        else
            t_fail "detector misses its sample: ${checks[${i}]%%|*}"
        fi
    done
    rm -f "${canary}"

    local docker_cmd_re="${cmd_pos}docker([[:space:]]|\$)"
    local docker_never_ops_re docker_prod_destructive_re
    docker_never_ops_re="$(static_docker_never_ops_re)"
    docker_prod_destructive_re="$(static_docker_prod_destructive_re)"

    for entry in "${checks[@]}"; do
        label="${entry%%|*}"
        regex="${entry#*|}"
        hits="$(static_grep_code "${regex}" "${files[@]}")"
        if [[ "${label}" == Docker\ commands* ]]; then
            hits="$(printf '%s\n' "${hits}" | static_docker_filter_general)"
        fi
        if [[ "${label}" == external\ infrastructure* ]]; then
            hits="$(printf '%s\n' "${hits}" | grep -v '^scripts/install-decode-d5-systemd.sh:' || true)"
        fi
        if [[ -z "${hits}" ]]; then
            t_pass "no ${label}"
        else
            t_fail "found ${label}"
            printf '    %s\n' "${hits}"
        fi
    done

    hits="$(static_docker_sh_unexpected_invocations "${REPO_ROOT}/scripts/lib/deploy/docker.sh")"
    if [[ -z "${hits}" ]]; then
        t_pass "docker.sh only uses inspect, create, exec, restart, compose, mosquitto_passwd run, N2 restore helpers and the fixed wmbusmeters build"
    else
        t_fail "docker.sh has an unexpected docker invocation"
        printf '    %s\n' "${hits}"
    fi

    # Never-allowed ops: no path exemptions (IT harness included).
    hits="$(static_grep_code "${docker_never_ops_re}" "${files[@]}" | static_docker_filter_never_ops)"
    if [[ -z "${hits}" ]]; then
        t_pass "no never-allowed Docker operations (privileged/system/volume/compose down)"
    else
        t_fail "found a never-allowed Docker operation"
        printf '    %s\n' "${hits}"
    fi

    # Production-destructive ops: docker run / network rm outside helper, fixture, IT harness.
    # The exact N4 helper may keep docker run; network rm/remove there still fail.
    hits="$(static_grep_code "${docker_prod_destructive_re}" "${files[@]}" | static_docker_filter_prod_destructive)"
    if [[ -z "${hits}" ]]; then
        t_pass "no production-destructive Docker run/network-rm outside allowlisted helpers"
    else
        t_fail "found a production-destructive Docker operation"
        printf '    %s\n' "${hits}"
    fi

    hits="$(static_grep_code 'rm[[:space:]]+-[A-Za-z]*r[A-Za-z]*f|rm[[:space:]]+-[A-Za-z]*f[A-Za-z]*r' "${files[@]}" | grep -v '^scripts/test.sh:' | grep -v "^${STATIC_ISOLATED_SCHEMA_REL}:" | grep -v "^${STATIC_ISOLATED_MQTT_REL}:" || true)"
    if [[ -z "${hits}" ]]; then
        t_pass "recursive rm only in the guarded test cleanup"
    else
        t_fail "recursive rm outside scripts/test.sh"
        printf '    %s\n' "${hits}"
    fi

    static_test_isolated_schema_guards
    static_test_docker_allowlist_canaries "${docker_cmd_re}" "${docker_never_ops_re}" "${docker_prod_destructive_re}"
}

# Behavioral + static guards for isolated-schema-test.sh (no eval; lock FD close; nullglob).
static_test_isolated_schema_guards() {
    print_section "Isolated schema harness static guards"
    local schema="${REPO_ROOT}/app/backend/tests/isolated-schema-test.sh"
    local hits

    hits="$(static_grep_code '(^|[^A-Za-z0-9_])eval([[:space:]]|$)' "${schema}")"
    t_check "isolated-schema-test.sh has no eval" test -z "${hits}"
    t_check "isolated-schema-test.sh closes lock FD without eval" \
        grep -Fq 'exec {lock_wfd}>&-' "${schema}"
    t_check "isolated-schema-test.sh restores nullglob via shopt -q" \
        bash -c 'grep -q "shopt -q nullglob" "$1" && grep -q "shopt -u nullglob" "$1" && grep -q "nullglob_was_set" "$1" && ! grep -q "shopt -p nullglob" "$1"' _ "${schema}"

    # Coproc FD close: {name}>&- must end the holder and release the flock.
    t_run bash -c '
        set -Eeuo pipefail
        lock="$(mktemp "${TMPDIR:-/tmp}/sjv-lockfd.XXXXXX")"
        chmod 600 "${lock}"
        coproc HOLDER {
            python3 -c "
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
sys.stdout.write(\"OK\n\")
sys.stdout.flush()
sys.stdin.read()
fcntl.flock(fd, fcntl.LOCK_UN)
os.close(fd)
" "${lock}"
        }
        read -r reply <&"${HOLDER[0]}"
        [[ "${reply}" == OK ]]
        lock_wfd="${HOLDER[1]}"
        exec {lock_wfd}>&-
        wait "${HOLDER_PID}"
        # Second exclusive lock must succeed after release.
        python3 -c "
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
fcntl.flock(fd, fcntl.LOCK_UN)
os.close(fd)
" "${lock}"
        rm -f -- "${lock}"
    '
    t_check "bash {fd}>&- closes coproc stdin and releases flock" test "${T_RC}" -eq 0

    # Nullglob restore idiom matching remove_secret_files_from_test_root.
    t_run bash -c '
        set -Eeuo pipefail
        root="$(mktemp -d "${TMPDIR:-/tmp}/sjv-alembic-itest.XXXXXX")"
        outside="$(mktemp -d "${TMPDIR:-/tmp}/sjv-secret-outside.XXXXXX")"
        printf x > "${root}/secret-a"
        printf x > "${outside}/secret-leak"
        chmod 600 "${root}/secret-a" "${outside}/secret-leak"
        # Case 1: nullglob was off.
        shopt -u nullglob
        nullglob_was_set=0
        shopt -q nullglob && nullglob_was_set=1
        shopt -s nullglob
        for f in "${root}"/secret-*; do chmod 600 -- "${f}"; rm -f -- "${f}"; done
        # Simulate cleanup error path still restoring nullglob.
        false || true
        if [[ "${nullglob_was_set}" -eq 1 ]]; then shopt -s nullglob; else shopt -u nullglob; fi
        shopt -q nullglob && exit 11
        # Case 2: nullglob was on.
        shopt -s nullglob
        nullglob_was_set=0
        shopt -q nullglob && nullglob_was_set=1
        shopt -s nullglob
        # Force a failing rm path then restore.
        rc=0
        if ! rm -f -- "${root}/missing-optional"; then rc=1; fi
        if [[ "${nullglob_was_set}" -eq 1 ]]; then shopt -s nullglob; else shopt -u nullglob; fi
        shopt -q nullglob || exit 12
        # Outside secrets untouched; owned secret removed.
        [[ -f "${outside}/secret-leak" ]] || exit 13
        [[ ! -e "${root}/secret-a" ]] || exit 14
        rm -f -- "${outside}/secret-leak"
        rmdir -- "${outside}" "${root}"
    '
    t_check "nullglob restore keeps prior off/on state and scoped deletes" test "${T_RC}" -eq 0
}

# Canaries for Docker allowlists — call the same filters as static_test_forbidden.
# Temp trees live only under T_RUN_DIR.
static_test_docker_allowlist_canaries() {
    local docker_cmd_re="$1" docker_never_ops_re="$2" docker_prod_destructive_re="$3"
    local canary_dir exact_it exact_mqtt exact_backend_unit other_app scripts_evil never_in_it relocated
    local n4_helper unauthorized_n4 n4_network_rm n4_network_remove n4_privileged n4_mention
    local n4_if n4_elif n4_while n4_until n4_and n4_or
    local docker_sh_ok docker_sh_bad hits

    print_section "Docker allowlist canaries"
    canary_dir="$(mktemp -d "${T_RUN_DIR}/docker-canary.XXXXXX")"
    exact_it="${canary_dir}/${STATIC_ISOLATED_SCHEMA_REL}"
    exact_mqtt="${canary_dir}/${STATIC_ISOLATED_MQTT_REL}"
    exact_backend_unit="${canary_dir}/${STATIC_ISOLATED_BACKEND_UNIT_REL}"
    other_app="${canary_dir}/app/backend/foo.sh"
    scripts_evil="${canary_dir}/scripts/lib/evil-docker.sh"
    never_in_it="${canary_dir}/never-ops-in-it.sh"
    relocated="${canary_dir}/relocated.sh"
    n4_helper="${canary_dir}/scripts/lib/restore/n4.sh"
    unauthorized_n4="${canary_dir}/scripts/lib/restore/n4-other.sh"
    n4_network_rm="${canary_dir}/n4-network-rm.sh"
    n4_network_remove="${canary_dir}/n4-network-remove.sh"
    n4_privileged="${canary_dir}/n4-privileged.sh"
    n4_mention="${canary_dir}/n4-mention.sh"
    n4_if="${canary_dir}/n4-if.sh"
    n4_elif="${canary_dir}/n4-elif.sh"
    n4_while="${canary_dir}/n4-while.sh"
    n4_until="${canary_dir}/n4-until.sh"
    n4_and="${canary_dir}/n4-and.sh"
    n4_or="${canary_dir}/n4-or.sh"
    docker_sh_ok="${canary_dir}/docker-sh-allowed.sh"
    docker_sh_bad="${canary_dir}/docker-sh-forbidden.sh"
    mkdir -p \
        "$(dirname "${exact_it}")" \
        "$(dirname "${exact_mqtt}")" \
        "$(dirname "${exact_backend_unit}")" \
        "$(dirname "${other_app}")" \
        "$(dirname "${scripts_evil}")" \
        "$(dirname "${n4_helper}")"

    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --name x image' > "${exact_it}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --name x image' > "${exact_mqtt}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --name x image' > "${exact_backend_unit}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker compose up -d' > "${other_app}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run --rm image' > "${scripts_evil}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --privileged image' > "${never_in_it}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --name x image' > "${relocated}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --name x image' > "${n4_helper}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run -d --name x image' > "${unauthorized_n4}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker network rm sjv-n4-net' > "${n4_network_rm}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker network remove sjv-n4-net' > "${n4_network_remove}"
    printf '%s\n' '#!/usr/bin/env bash' 'docker run --privileged image' > "${n4_privileged}"
    printf '%s\n' '#!/usr/bin/env bash' 'if [[ "${body}" != *"docker run -d"* ]]; then' '    :' 'fi' > "${n4_mention}"
    printf '%s\n' '#!/usr/bin/env bash' 'if ! docker run --rm image; then' '    :' 'fi' > "${n4_if}"
    printf '%s\n' '#!/usr/bin/env bash' 'if false; then' '    :' 'elif docker run --rm image; then' '    :' 'fi' > "${n4_elif}"
    printf '%s\n' '#!/usr/bin/env bash' 'while docker run --rm image; do' '    break' 'done' > "${n4_while}"
    printf '%s\n' '#!/usr/bin/env bash' 'until docker run --rm image; do' '    break' 'done' > "${n4_until}"
    printf '%s\n' '#!/usr/bin/env bash' 'true && docker run --rm image' > "${n4_and}"
    printf '%s\n' '#!/usr/bin/env bash' 'false || docker run --rm image' > "${n4_or}"
    # Lines matching the dedicated docker.sh allowlist (same patterns as production).
    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'docker network inspect "$1" >/dev/null 2>&1' \
        'docker compose version >/dev/null 2>&1' \
        'timeout -k 1 "${seconds}" docker exec "$@"' \
        'docker run --rm' \
        > "${docker_sh_ok}"
    # docker run without the approved --rm continuation form must fail the dedicated check.
    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'docker run -d --name x image' \
        > "${docker_sh_bad}"

    # 1. Exact IT path: general Docker allowlist must drop the hit.
    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_SCHEMA_REL}" "${docker_cmd_re}" "${exact_it}" \
        | static_docker_filter_general)"
    t_check "canary: docker in exact isolated-schema path passes general check" test -z "${hits}"

    # 2. Other app/backend path still fails general check.
    hits="$(static_grep_code_labeled "app/backend/foo.sh" "${docker_cmd_re}" "${other_app}" \
        | static_docker_filter_general)"
    t_check "canary: docker in app/backend/foo.sh fails general check" test -n "${hits}"

    # 3. Unallowed scripts/ path fails general check.
    hits="$(static_grep_code_labeled "scripts/lib/evil-docker.sh" "${docker_cmd_re}" "${scripts_evil}" \
        | static_docker_filter_general)"
    t_check "canary: docker in unallowed scripts/ path fails general check" test -n "${hits}"

    # 4. docker compose up -d outside allowlist fails (same general filter).
    hits="$(static_grep_code_labeled "app/backend/foo.sh" "${docker_cmd_re}" "${other_app}" \
        | static_docker_filter_general)"
    t_check "canary: docker compose up -d outside allowlist fails" test -n "${hits}"

    # 5. Never-allowed op inside the exact IT path is NOT exempted.
    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_SCHEMA_REL}" "${docker_never_ops_re}" "${never_in_it}" \
        | static_docker_filter_never_ops)"
    t_check "canary: never-allowed Docker op in isolated-schema-test.sh still fails" test -n "${hits}"

    # Legitimate IT docker run must not be treated as never-allowed.
    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_SCHEMA_REL}" "${docker_never_ops_re}" "${exact_it}" \
        | static_docker_filter_never_ops)"
    t_check "canary: plain docker run in IT harness is not a never-allowed op" test -z "${hits}"

    # Prod-destructive still allows docker run under the exact IT path.
    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_SCHEMA_REL}" "${docker_prod_destructive_re}" "${exact_it}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run under exact IT path passes prod-destructive filter" test -z "${hits}"

    # Prod-destructive still flags docker run under unallowed scripts/.
    hits="$(static_grep_code_labeled "scripts/lib/evil-docker.sh" "${docker_prod_destructive_re}" "${scripts_evil}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run outside allowlist fails prod-destructive check" test -n "${hits}"

    # 6. Basename / relocated path must not satisfy the exact-path allowlist.
    hits="$(static_grep_code_labeled "app/backend/isolated-schema-test.sh" "${docker_cmd_re}" "${relocated}" \
        | static_docker_filter_general)"
    t_check "canary: wrong directory with same basename fails general check" test -n "${hits}"

    hits="$(static_grep_code_labeled "app/backend/tests/isolated-schema-test-extra.sh" "${docker_cmd_re}" "${relocated}" \
        | static_docker_filter_general)"
    t_check "canary: renamed sibling under tests/ fails general check" test -n "${hits}"

    # MQTT harness: same exact-path rule as the schema harness.
    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_MQTT_REL}" "${docker_cmd_re}" "${exact_mqtt}" \
        | static_docker_filter_general)"
    t_check "canary: docker in exact isolated-mqtt path passes general check" test -z "${hits}"

    hits="$(static_grep_code_labeled "app/backend/isolated-mqtt-collector-test.sh" "${docker_cmd_re}" "${relocated}" \
        | static_docker_filter_general)"
    t_check "canary: relocated isolated-mqtt content fails general check" test -n "${hits}"

    hits="$(static_grep_code_labeled "app/backend/tests/isolated-mqtt-collector-test-extra.sh" "${docker_cmd_re}" "${relocated}" \
        | static_docker_filter_general)"
    t_check "canary: renamed isolated-mqtt sibling fails general check" test -n "${hits}"

    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_MQTT_REL}" "${docker_prod_destructive_re}" "${exact_mqtt}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run under exact MQTT path passes prod-destructive filter" test -z "${hits}"

    hits="$(static_grep_code_labeled "app/backend/foo.sh" "${docker_prod_destructive_re}" "${relocated}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run outside allowlist fails prod-destructive check for app path" test -n "${hits}"

    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_MQTT_REL}" "${docker_never_ops_re}" "${never_in_it}" \
        | static_docker_filter_never_ops)"
    t_check "canary: never-allowed Docker op in isolated-mqtt harness still fails" test -n "${hits}"

    # Backend unit harness: same exact-path rule as the other isolated harnesses.
    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_BACKEND_UNIT_REL}" "${docker_cmd_re}" "${exact_backend_unit}" \
        | static_docker_filter_general)"
    t_check "canary: docker in exact isolated-backend-unit path passes general check" test -z "${hits}"

    hits="$(static_grep_code_labeled "app/backend/isolated-backend-unit-test.sh" "${docker_cmd_re}" "${relocated}" \
        | static_docker_filter_general)"
    t_check "canary: relocated isolated-backend-unit content fails general check" test -n "${hits}"

    hits="$(static_grep_code_labeled "app/backend/tests/isolated-backend-unit-test-extra.sh" "${docker_cmd_re}" "${relocated}" \
        | static_docker_filter_general)"
    t_check "canary: renamed isolated-backend-unit sibling fails general check" test -n "${hits}"

    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_BACKEND_UNIT_REL}" "${docker_prod_destructive_re}" "${exact_backend_unit}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run under exact backend-unit path passes prod-destructive filter" test -z "${hits}"

    hits="$(static_grep_code_labeled "${STATIC_ISOLATED_BACKEND_UNIT_REL}" "${docker_never_ops_re}" "${never_in_it}" \
        | static_docker_filter_never_ops)"
    t_check "canary: never-allowed Docker op in isolated-backend-unit harness still fails" test -n "${hits}"

    # 7. Never-allowed ops under docker.sh remain subject to never-ops (no blanket skip).
    hits="$(static_grep_code_labeled "scripts/lib/deploy/docker.sh" "${docker_never_ops_re}" "${never_in_it}" \
        | static_docker_filter_never_ops)"
    t_check "canary: never-allowed op labeled as docker.sh still fails never-ops check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4.sh" "${docker_prod_destructive_re}" "${n4_helper}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run -d in the exact N4 helper path passes prod-destructive filter" test -z "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${unauthorized_n4}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run -d in an unauthorized restore file fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4.sh" "${docker_prod_destructive_re}" "${n4_network_rm}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker network rm in the N4 helper fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4.sh" "${docker_prod_destructive_re}" "${n4_network_remove}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker network remove in the N4 helper fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4.sh" "${docker_never_ops_re}" "${n4_privileged}" \
        | static_docker_filter_never_ops)"
    t_check "canary: docker run --privileged in the N4 helper fails never-ops check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_mention}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: docker run mention outside command position is not an invocation" test -z "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_if}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: unauthorized if ! docker run fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_elif}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: unauthorized elif docker run fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_while}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: unauthorized while docker run fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_until}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: unauthorized until docker run fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_and}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: unauthorized docker run after && fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4-other.sh" "${docker_prod_destructive_re}" "${n4_or}" \
        | static_docker_filter_prod_destructive)"
    t_check "canary: unauthorized docker run after || fails prod-destructive check" test -n "${hits}"

    hits="$(static_grep_code_labeled "scripts/lib/restore/n4.sh" "${docker_never_ops_re}" "${never_in_it}" \
        | static_docker_filter_never_ops)"
    t_check "canary: never-allowed Docker op labeled as the N4 helper still fails" test -n "${hits}"

    # Dedicated docker.sh invocation allowlist (same function as static_test_forbidden).
    hits="$(static_docker_sh_unexpected_invocations "${docker_sh_ok}")"
    t_check "canary: known allowed docker.sh invocations pass dedicated check" test -z "${hits}"

    hits="$(static_docker_sh_unexpected_invocations "${docker_sh_bad}")"
    t_check "canary: disallowed docker.sh invocation fails dedicated check" test -n "${hits}"

    find "${canary_dir}" -depth -mindepth 1 -delete
    rmdir -- "${canary_dir}"
}

static_test_repository() {
    print_section "Repository hygiene"
    t_check "no runtime .env in the checkout" test ! -e "${REPO_ROOT}/.env"
    local pattern missing=()
    for pattern in '.env' '.env.bak-*' '.env.tmp.*' '.env.lock' '.test-tmp/' '*.pem' '*.key' 'acme.json' 'app-kek' 'restic-key-password' 'restic-rest-server.crt' 'dynamic-security.json'; do
        grep -qxF -- "${pattern}" "${REPO_ROOT}/.gitignore" || missing+=("${pattern}")
    done
    t_check ".gitignore covers runtime secrets and test output" test "${#missing[@]}" -eq 0
    (( ${#missing[@]} == 0 )) || printf '    missing: %s\n' "${missing[@]}"

    local found
    found="$(find "${REPO_ROOT}" -path "${REPO_ROOT}/.git" -prune -o -path "${TEST_TMP_ROOT}" -prune -o \
        -type f \( -name '.env' -o -name '.env.bak-*' -o -name '*.pem' -o -name '*.key' -o -name 'acme.json' -o -name 'app-kek' -o -name 'dynamic-security.json' -o -name 'mosquitto.sqlite3' \) -print)"
    t_check "no secret-like files in the checkout" test -z "${found}"
    [[ -z "${found}" ]] || printf '    %s\n' "${found}"

    found="$(find "${REPO_ROOT}/docs" -type f -name '*[A-Z]*' -print)"
    t_check "documentation file names are lowercase" test -z "${found}"
    [[ -z "${found}" ]] || printf '    %s\n' "${found}"

    found="$(grep -nE ':latest([^A-Za-z0-9_]|$)' "${REPO_ROOT}/.env.example" "${REPO_ROOT}/scripts/config.sh" || true)"
    t_check "no latest tag in .env.example or config.sh" test -z "${found}"
    [[ -z "${found}" ]] || printf '    %s\n' "${found}"

    # Production DNS zone must not appear in templates, Compose, scripts, or app
    # code. Operational docs may name the official SJV_DOMAIN / MQTT_HOSTNAME
    # values; the only config source remains runtime .env (MQTT_HOSTNAME).
    local public_domain="serve"
    public_domain+="ftp.org"
    local path
    found=""
    while IFS= read -r path; do
        found+="${path}"$'\n'
    done < <(
        grep -RInFi --exclude-dir=.git --exclude-dir=.test-tmp \
            --exclude-dir=docs \
            --exclude='INSTALLATION.md' \
            --exclude='README.md' \
            -- "${public_domain}" "${REPO_ROOT}" 2>/dev/null || true
    )
    found="${found%"$'\n'"}"
    t_check "config and code contain no real public domain" test -z "${found}"
    [[ -z "${found}" ]] || printf '    %s\n' "${found}"
}

static_test_env_example() {
    print_section ".env.example and ENV_POLICY"
    t_expect_ok ".env.example parses without unsafe values" env_parse_file "${ENV_EXAMPLE_FILE}" STATIC_EXAMPLE
    t_expect_ok ".env.example and ENV_POLICY list the same keys" env_check_example_policy "${ENV_EXAMPLE_FILE}"

    local -A example=()
    env_parse_file "${ENV_EXAMPLE_FILE}" example
    local key bad=()
    for key in "${!example[@]}"; do
        if env_is_sensitive "${key}" && [[ -n "${example[${key}]}" ]] && ! env_is_placeholder "${example[${key}]}"; then
            bad+=("${key}")
        fi
    done
    t_check ".env.example contains no secret values" test "${#bad[@]}" -eq 0
    (( ${#bad[@]} == 0 )) || printf '    %s\n' "${bad[@]}"

    t_check "SJV_DOMAIN is user-managed" test "${ENV_POLICY[SJV_DOMAIN]}" = user
    t_check "MQTT_HOSTNAME is user-managed" test "${ENV_POLICY[MQTT_HOSTNAME]}" = user
    t_check "SJV_DOMAIN in .env.example is the documentation hostname" test "${example[SJV_DOMAIN]}" = example.com
    t_check "MQTT_HOSTNAME in .env.example is the documentation hostname" test "${example[MQTT_HOSTNAME]}" = mqtt.example.com
    t_check "example.com is a documentation hostname" env_is_documentation_hostname example.com
    t_check "mqtt.example.com is a documentation hostname" env_is_documentation_hostname mqtt.example.com
    local reserved="10.10.10.0/24 10.100.101.0/24 10.110.110.0/24 10.120.120.0/24 172.17.0.0/16"
    t_check "reserved subnets are the current VPS ranges" test "${RESERVED_SUBNETS[*]}" = "${reserved}"
    t_check "the example proxy subnet is 172.20.0.0/24" test "${example[DOCKER_PROXY_SUBNET]}" = "172.20.0.0/24" -a "${example[DOCKER_PROXY_GATEWAY]}" = "172.20.0.1"
    t_check "the example internal subnet is 172.21.0.0/24" test "${example[DOCKER_INTERNAL_SUBNET]}" = "172.21.0.0/24" -a "${example[DOCKER_INTERNAL_GATEWAY]}" = "172.21.0.1"
    t_check "the example mqtt subnet is 172.22.0.0/24" test "${example[DOCKER_MQTT_SUBNET]}" = "172.22.0.0/24" -a "${example[DOCKER_MQTT_GATEWAY]}" = "172.22.0.1"
    t_check "the example egress subnet is 172.23.0.0/24" test "${example[DOCKER_EGRESS_SUBNET]}" = "172.23.0.0/24" -a "${example[DOCKER_EGRESS_GATEWAY]}" = "172.23.0.1"
    t_check "the example mqtt admin subnet is 172.24.0.0/24" test "${example[DOCKER_MQTT_ADMIN_SUBNET]}" = "172.24.0.0/24" -a "${example[DOCKER_MQTT_ADMIN_GATEWAY]}" = "172.24.0.1"

    local -A sample=()
    env_parse_file "${ENV_EXAMPLE_FILE}" sample
    if env_validate sample; then
        t_fail ".env.example as-is is rejected by the validator"
    else
        t_pass ".env.example as-is is rejected by the validator"
    fi

    local key
    for key in "${!ENV_POLICY[@]}"; do
        if [[ "${ENV_POLICY[${key}]}" == generated ]]; then
            sample[${key}]="$(env_generate_secret)"
        fi
    done
    sample[TRAEFIK_ACME_EMAIL]="admin@example.net"
    if env_validate sample; then
        t_fail "documentation hostnames are rejected when the rest of .env.example is complete"
    else
        local joined
        joined="$(printf '%s\n' "${ENV_ERRORS[@]}")"
        if [[ "${joined}" == *"SJV_DOMAIN is a documentation placeholder (example.com)"* \
            && "${joined}" == *"MQTT_HOSTNAME is a documentation placeholder (mqtt.example.com)"* ]]; then
            t_pass "documentation hostnames are rejected when the rest of .env.example is complete"
        else
            t_fail "documentation hostnames are rejected when the rest of .env.example is complete"
            printf '    %s\n' "${joined}"
        fi
    fi
}

declare -gA STATIC_EXAMPLE=()

static_test_tool_packages() {
    print_section "Test tool packages"
    local test_sh="${REPO_ROOT}/scripts/test.sh"
    local shellcheck_sh="${REPO_ROOT}/scripts/shellcheck.sh"
    local common_sh="${REPO_ROOT}/scripts/lib/common.sh"
    t_check "a missing python3 names the python3 package" \
        grep -q 'Install the python3 package: apt-get install python3 shellcheck' "${test_sh}"
    t_check "standalone shellcheck names only the shellcheck package" \
        grep -q 'Install the shellcheck package: apt-get install shellcheck.' "${shellcheck_sh}"
    t_check "standalone shellcheck does not ask for python3" \
        bash -c '! grep -q python3 "$1"' _ "${shellcheck_sh}"
    t_check "test.sh repeats the shellcheck package name" \
        grep -q 'Install the shellcheck package: apt-get install python3 shellcheck' "${test_sh}"
    t_check "a missing shellcheck still exits 3" \
        grep -qx '    exit 3' "${shellcheck_sh}"
    t_check "production environment check does not require python3 or shellcheck" \
        bash -c '! grep -Eq "python3|shellcheck" "$1"' _ "${common_sh}"
}

# General docker run allowlist for docker.sh. Direct docker run is allowed
# only inside these fixed helpers.
static_docker_run_allowlist() {
    printf '%s\n' \
        docker_mosquitto_passwd_u \
        docker_mqtt_users \
        docker_n2_restore_backup \
        docker_n2_start_restore \
        docker_n2_start_dump \
        docker_n4_restic \
        docker_n4_restore_backup \
        docker_n4_start_restore \
        docker_n4_start_dump \
        docker_wmbusmeters_run
}

# Prints docker run commands that sit outside the general allowlist.
static_docker_run_outside_allowlist() {
    local file="$1"
    local approved=""
    local fn
    while IFS= read -r fn; do
        approved+=" ${fn}"
    done < <(static_docker_run_allowlist)
    approved+=" "
    awk -v approved="${approved}" '
        /^[A-Za-z_][A-Za-z0-9_]*\(\)/ {
            fn=$0
            sub(/\(\).*/, "", fn)
            in_fn=1
            current=fn
        }
        in_fn && /^}/ { in_fn=0; current="" }
        /^[[:space:]]*docker[[:space:]]+run([[:space:]]|$)/ {
            if (!in_fn || index(approved, " " current " ") == 0) {
                print NR ":" $0
            }
        }
    ' "${file}"
}

# N4 docker run may appear only inside the four approved N4 helpers, and each
# of those helpers must start the container with docker run -d. Direct
# docker run in other approved helpers is checked by the general allowlist.
static_n4_docker_run_scope_ok() {
    local file="$1"
    local approved=" docker_n4_restic docker_n4_restore_backup docker_n4_start_restore docker_n4_start_dump "
    local fn_re='^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)\(\)'
    local end_re='^}[[:space:]]*$'
    local run_re='^[[:space:]]*docker[[:space:]]+run([[:space:]]|$)'
    local run_d_re='^[[:space:]]*docker[[:space:]]+run[[:space:]]+-d([[:space:]]|$)'
    local current="" line="" fn=""
    local -A has_run_d=()

    [[ -f "${file}" && ! -L "${file}" ]] || return 1
    while IFS= read -r line || [[ -n "${line}" ]]; do
        if [[ "${line}" =~ ${fn_re} ]]; then
            current="${BASH_REMATCH[1]}"
        elif [[ "${line}" =~ ${end_re} ]]; then
            current=""
        elif [[ "${line}" =~ ${run_re} ]]; then
            if [[ -z "${current}" ]]; then
                return 1
            fi
            if [[ "${current}" == docker_n4_* ]]; then
                if [[ "${approved}" != *" ${current} "* ]]; then
                    return 1
                fi
                if [[ "${line}" =~ ${run_d_re} ]]; then
                    has_run_d["${current}"]=1
                fi
            fi
        fi
    done < "${file}"
    for fn in docker_n4_restic docker_n4_restore_backup docker_n4_start_restore docker_n4_start_dump; do
        [[ -n "${has_run_d[${fn}]+set}" ]] || return 1
    done
    return 0
}

# Exactly one real docker build command, and only inside docker_build_wmbusmeters.
# Comments and diagnostic strings that merely mention docker build are ignored.
static_docker_build_scope_ok() {
    local file="$1"
    local fn_re='^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)\(\)'
    local end_re='^}[[:space:]]*$'
    local build_re='^[[:space:]]*docker[[:space:]]+build([[:space:]]|$)'
    local current="" line="" count=0 inside=0

    [[ -f "${file}" && ! -L "${file}" ]] || return 1
    while IFS= read -r line || [[ -n "${line}" ]]; do
        if [[ "${line}" =~ ${fn_re} ]]; then
            current="${BASH_REMATCH[1]}"
        elif [[ "${line}" =~ ${end_re} ]]; then
            current=""
        elif [[ "${line}" =~ ${build_re} ]]; then
            count=$((count + 1))
            if [[ "${current}" == "docker_build_wmbusmeters" ]]; then
                inside=$((inside + 1))
            fi
        fi
    done < "${file}"
    [[ "${count}" -eq 1 && "${inside}" -eq 1 ]]
}

static_test_backup_init() {
    print_section "Backup repository initialization"
    local docker_sh="${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    local init_sh="${REPO_ROOT}/scripts/init-backup.sh"
    local deploy_sh="${REPO_ROOT}/scripts/deploy.sh"
    local body hits n4_scope_dir
    body="$(awk '/^docker_compose_init_backup\(\)/,/^}/' "${docker_sh}")"
    t_check "repository initialization is one fixed compose run" \
        bash -c '[[ "$1" == *"run --build --rm --no-deps sjv-backup init-repository"* ]] && [[ "$(printf "%s\n" "$1" | grep -c "sjv-backup init-repository")" -eq 1 ]]' _ "${body}"
    t_check "the initialization helper accepts no caller arguments" \
        bash -c '! printf "%s\n" "$1" | grep -Eq "\\\$[@*]|\\\$\\{?[0-9]"' _ "${body}"
    t_check "compose up remains the only general compose operation" \
        bash -c 'awk "/^docker_compose\\(\\)/,/^}/" "$1" | grep -q "up) ;;" && ! awk "/^docker_compose\\(\\)/,/^}/" "$1" | grep -q "run)"' _ "${docker_sh}"
    # docker run is allowed only inside the fixed helpers on the general allowlist.
    hits="$(static_docker_run_outside_allowlist "${docker_sh}")"
    t_check "docker.sh does not gain a general docker run" test -z "${hits}"
    t_check "N4 ownership checks both restore labels before removal" \
        bash -c 'own="$(awk "/^docker_n4_ownership\\(\\)/,/^}/" "$1")"; rm="$(awk "/^docker_n4_remove_owned\\(\\)/,/^}/" "$1")"; [[ "$own" == *"N4_LABEL_KEY"* && "$own" == *"N4_RUN_LABEL_KEY"* && "$rm" == *"docker_n4_ownership"* ]]' _ "${docker_sh}"
    t_check "N4 docker run stays inside the approved N4 helpers" \
        static_n4_docker_run_scope_ok "${docker_sh}"
    n4_scope_dir="${T_RUN_DIR}/n4-docker-scope"
    mkdir -p "${n4_scope_dir}"
    cat > "${n4_scope_dir}/other-n4.sh" <<'EOF'
docker_n4_restic() {
    docker run -d --name restic
}
docker_n4_restore_backup() {
    docker run -d --name restore
}
docker_n4_start_restore() {
    docker run -d --name start-restore
}
docker_n4_start_dump() {
    docker run -d --name start-dump
}
docker_n4_ownership() {
    docker run -d --name ownership
}
EOF
    if static_n4_docker_run_scope_ok "${n4_scope_dir}/other-n4.sh"; then
        t_fail "docker run in another N4 function is refused"
    else
        t_pass "docker run in another N4 function is refused"
    fi
    cat > "${n4_scope_dir}/outside.sh" <<'EOF'
docker_n4_restic() {
    docker run -d --name restic
}
docker_n4_restore_backup() {
    docker run -d --name restore
}
docker_n4_start_restore() {
    docker run -d --name start-restore
}
docker_n4_start_dump() {
    docker run -d --name start-dump
}
docker run -d --name outside
EOF
    if static_n4_docker_run_scope_ok "${n4_scope_dir}/outside.sh"; then
        t_fail "docker run outside the approved N4 helpers is refused"
    else
        t_pass "docker run outside the approved N4 helpers is refused"
    fi
    cat > "${n4_scope_dir}/missing-run.sh" <<'EOF'
docker_n4_restic() {
    docker run -d --name restic
}
docker_n4_restore_backup() {
    docker run -d --name restore
}
docker_n4_start_restore() {
    docker inspect sjv-n4-restore
}
docker_n4_start_dump() {
    docker run -d --name start-dump
}
EOF
    if static_n4_docker_run_scope_ok "${n4_scope_dir}/missing-run.sh"; then
        t_fail "an approved N4 helper without docker run -d is refused"
    else
        t_pass "an approved N4 helper without docker run -d is refused"
    fi
    cat > "${n4_scope_dir}/renamed.sh" <<'EOF'
docker_n4_restic_helper() {
    docker run -d --name restic
}
docker_n4_restore_backup() {
    docker run -d --name restore
}
docker_n4_start_restore() {
    docker run -d --name start-restore
}
docker_n4_start_dump() {
    docker run -d --name start-dump
}
EOF
    if static_n4_docker_run_scope_ok "${n4_scope_dir}/renamed.sh"; then
        t_fail "renaming an approved N4 helper does not bypass the docker run check"
    else
        t_pass "renaming an approved N4 helper does not bypass the docker run check"
    fi
    cat > "${n4_scope_dir}/relocated.sh" <<'EOF'
docker_n4_restic() {
    docker inspect sjv-n4-restic
}
docker_n4_restore_backup() {
    docker run -d --name restore
}
docker_n4_start_restore() {
    docker run -d --name start-restore
}
docker_n4_start_dump() {
    docker run -d --name start-dump
}
  docker_n4_relocated() {
    docker run -d --name relocated
  }
EOF
    if static_n4_docker_run_scope_ok "${n4_scope_dir}/relocated.sh"; then
        t_fail "relocating docker run into another function is refused"
    else
        t_pass "relocating docker run into another function is refused"
    fi
    t_check "mosquitto_passwd helper pins network-none read-only -U" \
        bash -c 'awk "/^docker_mosquitto_passwd_u\\(\\)/,/^}/" "$1" | grep -q "mosquitto_passwd" && awk "/^docker_mosquitto_passwd_u\\(\\)/,/^}/" "$1" | grep -q -- "--network none" && awk "/^docker_mosquitto_passwd_u\\(\\)/,/^}/" "$1" | grep -q -- "-H sha512-pbkdf2"' _ "${docker_sh}"
    t_check "mosquitto_passwd helper requires the exact approved digest pin" \
        bash -c 'awk "/^docker_mosquitto_passwd_u\\(\\)/,/^}/" "$1" | grep -Fq "docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98" && awk "/^docker_mosquitto_passwd_u\\(\\)/,/^}/" "$1" | grep -q "approved_image" && ! awk "/^docker_mosquitto_passwd_u\\(\\)/,/^}/" "$1" | grep -F "eclipse-mosquitto:2.1.2-alpine@sha256:*"' _ "${docker_sh}"
    t_check "init-backup.sh calls only the fixed helper" \
        bash -c 'grep -q "^docker_compose_init_backup$" "$1" && ! grep -Eq "^[[:space:]]*docker([[:space:]]|$)" "$1"' _ "${init_sh}"
    t_check "deploy.sh starts backup without PostgreSQL" \
        bash -c '[[ "$(grep -c "^docker_compose " "$1")" -eq 1 ]] && grep -qx "docker_compose up -d traefik crowdsec sjv-backup" "$1"' _ "${deploy_sh}"
    t_check "deploy.sh does not build or start wmbusmeters" \
        bash -c '! grep -Eq "wmbusmeters|--build|docker_build_wmbusmeters" "$1"' _ "${deploy_sh}"
    t_check "docker build stays inside docker_build_wmbusmeters" \
        static_docker_build_scope_ok "${docker_sh}"
    t_check "docker_build_wmbusmeters accepts no caller arguments" \
        bash -c 'awk "/^docker_build_wmbusmeters\\(\\)/,/^}/" "$1" | grep -q "accepts no arguments" && ! awk "/^docker_build_wmbusmeters\\(\\)/,/^}/" "$1" | grep -Eq "\\\$[@*]|\\\$\\{?[0-9]"' _ "${docker_sh}"
    t_check "docker_build_wmbusmeters pins the runtime context, digest and tag" \
        bash -c 'body="$(awk "/^docker_build_wmbusmeters\\(\\)/,/^}/" "$1")"; [[ "$body" == *"\${STACK_DIR}/wmbusmeters"* ]] && [[ "$body" == *"infrastructure-sjv/wmbusmeters:3.1.1-sontex868"* ]] && [[ "$body" == *"BASE_IMAGE="* ]] && [[ "$body" == *"--pull=false"* ]]' _ "${docker_sh}"
    t_check "new wmbusmeters scripts contain no direct Docker command" \
        bash -c '! grep -Eq "^[[:space:]]*docker([[:space:]]|$)" "$1" && ! grep -Eq "^[[:space:]]*docker([[:space:]]|$)" "$2" && grep -q "docker_build_wmbusmeters" "$1" && grep -q "docker_wmbusmeters_run" "$2"' \
        _ "${REPO_ROOT}/scripts/build-wmbusmeters.sh" "${REPO_ROOT}/scripts/test-wmbusmeters.sh"
    t_check "wmbusmeters run helper keeps the one-shot isolation flags" \
        bash -c 'body="$(awk "/^docker_wmbusmeters_run\\(\\)/,/^}/" "$1")"; [[ "$body" == *"--network none"* ]] && [[ "$body" == *"--read-only"* ]] && [[ "$body" == *"--cap-drop ALL"* ]] && [[ "$body" == *"no-new-privileges:true"* ]] && [[ "$body" == *"infrastructure-sjv/wmbusmeters:3.1.1-sontex868"* ]]' _ "${docker_sh}"
    hits="$(grep -nE '(^|[[:space:]])(forget|prune|--insecure-tls)([[:space:]]|$)' "${init_sh}" "${docker_sh}" || true)"
    t_check "initialization does not forget, prune or disable TLS" test -z "${hits}"
}

# Collapses continued shell lines so later checks see one docker exec command.
static_collapse_shell_continuations() {
    awk '
        {
            line = $0
            sub(/[[:space:]]*\\$/, "", line)
            if (cont != "") {
                cont = cont " " line
            } else {
                cont = line
            }
            if ($0 ~ /\\$/) {
                next
            }
            print cont
            cont = ""
        }
        END {
            if (cont != "") {
                print cont
            }
        }
    '
}

static_provision_password_helper_properties() {
    local docker_sh="$1"
    local body pipeline docker_argv
    body="$(awk '/^docker_postgres_set_provision_password\(\)/,/^}/' "${docker_sh}" | grep -v '^[[:space:]]*#')"
    pipeline="$(printf '%s\n' "${body}" | static_collapse_shell_continuations | awk '/docker exec / { print; exit }')"
    [[ -n "${pipeline}" ]] || return 1
    # The printf that feeds stdin is on the same continued pipeline. Inspect
    # only the docker exec argv, otherwise ${first}/${second} on stdin look
    # like process arguments.
    [[ "${pipeline}" == *'| docker exec '* ]] || return 1
    docker_argv="docker exec ${pipeline#*| docker exec }"
    [[ "${docker_argv}" == "docker exec -i "* ]] || return 1
    [[ "${docker_argv}" != *" -t"* && "${docker_argv}" != *" -it"* && "${docker_argv}" != *" -ti"* ]] || return 1
    [[ "${docker_argv}" == *" sjv-postgresql "* ]] || return 1
    [[ "${docker_argv}" == *"psql -d \"\${db}\" -U \"\${user}\""* ]] || return 1
    [[ "${docker_argv}" == *"-c '\\password sjv_provision'"* ]] || return 1
    [[ "${docker_argv}" != *"\${first}"* && "${docker_argv}" != *"\${second}"* ]] || return 1
    [[ "${docker_argv}" != *"PASSWORD"* && "${docker_argv}" != *"PGPASSWORD"* ]] || return 1
    [[ "${docker_argv}" != *provision_secret* ]] || return 1
    [[ "${body}" != *'^[A-Za-z0-9_-]+$'* ]] || return 1
    [[ "${body}" != *'${1}'* && "${body}" != *'$@'* && "${body}" != *'$*'* ]] || return 1
    [[ "${body}" == *"IFS= read -r first"* && "${body}" == *"IFS= read -r second"* ]] || return 1
    [[ "${body}" == *'printf '\''%s\n%s\n'\'' "${first}" "${second}"'* ]] || return 1
    [[ "${body}" == *'| docker exec -i '* ]] || return 1
    return 0
}

static_provision_password_script_properties() {
    local script="$1"
    local body help_block
    body="$(grep -v '^[[:space:]]*#' "${script}")"
    help_block="$(awk '/^case "\$\{1:-\}" in$/,/^esac$/' "${script}")"
    [[ "${body}" == *"env_load_runtime"* ]] || return 1
    [[ "${body}" == *'RUNTIME_ENV[PG_PROVISION_PASSWORD]'* ]] || return 1
    [[ "${body}" != *"ENV_GENERATED_SECRET_RE"* && "${body}" != *"ENV_MIN_GENERATED_LENGTH"* ]] || return 1
    [[ "${help_block}" == *'[[ $# -eq 1 ]] || fail "--help takes no additional arguments."'* ]] || return 1
    printf '%s\n' "${body}" | awk '
        /env_load_runtime/ { loaded = 1 }
        /provision_secret=/ { if (!loaded) exit 1 }
        /docker_postgres_set_provision_password/ { called = 1 }
        END { exit !(loaded && called) }
    ' || return 1
    printf '%s\n' "${body}" | grep -Eq '^[[:space:]]*docker([[:space:]]|$)' && return 1
    printf '%s\n' "${body}" | grep -Eq '(echo|info|ok|warn|error|fail).*provision_secret' && return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_set_provision_password[[:space:]]+"\$@"' || return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_provision_role_state[[:space:]]+"\$@"' || return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_set_provision_password[[:space:]]+.*provision_secret' && return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_provision_role_state[[:space:]]+.*provision_secret' && return 1
    return 0
}

static_test_provision_password() {
    print_section "Provision role password"
    local docker_sh="${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    local script="${REPO_ROOT}/scripts/set-provision-password.sh"
    local exec_body allow_body

    t_check "set-provision-password.sh exists and is executable" test -x "${script}"
    t_check "set-provision-password.sh keeps format validation in env_load_runtime" \
        static_provision_password_script_properties "${script}"
    t_check "password helper forwards two stdin lines and keeps the secret out of argv" \
        static_provision_password_helper_properties "${docker_sh}"

    exec_body="$(awk '/^docker_postgres_exec\(\)/,/^}/' "${docker_sh}")"
    allow_body="$(awk '/^docker_require_service\(\)/,/^}/' "${docker_sh}")"
    t_check "general postgres exec still refuses extra psql arguments" \
        bash -c 'printf "%s\n" "$1" | grep -q "Refusing psql arguments" && ! printf "%s\n" "$1" | grep -q "\\\\password"' _ "${exec_body}"
    t_check "postgresql stays off the general container allow-list" \
        bash -c '[[ "$1" == *"sjv-traefik|sjv-crowdsec|sjv-backup"* && "$1" != *"sjv-postgresql"* ]]' _ "${allow_body}"

    local canary_dir="${T_RUN_DIR}/provision-password-static"
    mkdir -p "${canary_dir}"
    cat > "${canary_dir}/helper-argv.sh" <<'EOF'
docker_postgres_set_provision_password() {
    IFS= read -r first
    IFS= read -r second
    docker exec -i -u postgres sjv-postgresql \
        psql -d "${db}" -U "${user}" -c '\password sjv_provision' "${first}"
}
EOF
    if static_provision_password_helper_properties "${canary_dir}/helper-argv.sh"; then
        t_fail "a password helper that puts the secret in argv is refused"
    else
        t_pass "a password helper that puts the secret in argv is refused"
    fi
    cat > "${canary_dir}/helper-format.sh" <<'EOF'
docker_postgres_set_provision_password() {
    IFS= read -r first
    IFS= read -r second
    [[ "${first}" =~ ^[A-Za-z0-9_-]+$ ]] || fail "bad"
    printf '%s\n%s\n' "${first}" "${second}" \
        | docker exec -i -u postgres sjv-postgresql \
            psql -d "${db}" -U "${user}" -c '\password sjv_provision'
}
EOF
    if static_provision_password_helper_properties "${canary_dir}/helper-format.sh"; then
        t_fail "a password helper with its own format regex is refused"
    else
        t_pass "a password helper with its own format regex is refused"
    fi
    cat > "${canary_dir}/script-help.sh" <<'EOF'
case "${1:-}" in
    --help|-h)
        usage
        exit 0
        ;;
esac
env_load_runtime
provision_secret="${RUNTIME_ENV[PG_PROVISION_PASSWORD]-}"
docker_postgres_set_provision_password "$@"
EOF
    if static_provision_password_script_properties "${canary_dir}/script-help.sh"; then
        t_fail "a help handler that ignores extra arguments is refused"
    else
        t_pass "a help handler that ignores extra arguments is refused"
    fi
}

static_decode_d5_password_helper_properties() {
    local docker_sh="$1"
    local body pipeline docker_argv
    body="$(awk '/^docker_postgres_set_decode_d5_password\(\)/,/^}/' "${docker_sh}" | grep -v '^[[:space:]]*#')"
    pipeline="$(printf '%s\n' "${body}" | static_collapse_shell_continuations | awk '/docker exec / { print; exit }')"
    [[ -n "${pipeline}" ]] || return 1
    [[ "${pipeline}" == *'| docker exec '* ]] || return 1
    docker_argv="docker exec ${pipeline#*| docker exec }"
    [[ "${docker_argv}" == "docker exec -i "* ]] || return 1
    [[ "${docker_argv}" != *" -t"* && "${docker_argv}" != *" -it"* && "${docker_argv}" != *" -ti"* ]] || return 1
    [[ "${docker_argv}" == *" sjv-postgresql "* ]] || return 1
    [[ "${docker_argv}" == *"psql -d \"\${db}\" -U \"\${user}\""* ]] || return 1
    [[ "${docker_argv}" == *"-c '\\password sjv_decode_d5'"* ]] || return 1
    [[ "${docker_argv}" != *"\${first}"* && "${docker_argv}" != *"\${second}"* ]] || return 1
    [[ "${docker_argv}" != *"PASSWORD"* && "${docker_argv}" != *"PGPASSWORD"* ]] || return 1
    [[ "${docker_argv}" != *decode_d5_secret* ]] || return 1
    [[ "${body}" != *'^[A-Za-z0-9_-]+$'* ]] || return 1
    [[ "${body}" != *'${1}'* && "${body}" != *'$@'* && "${body}" != *'$*'* ]] || return 1
    [[ "${body}" == *"IFS= read -r first"* && "${body}" == *"IFS= read -r second"* ]] || return 1
    [[ "${body}" == *'printf '\''%s\n%s\n'\'' "${first}" "${second}"'* ]] || return 1
    [[ "${body}" == *'| docker exec -i '* ]] || return 1
    return 0
}

static_decode_d5_role_state_helper_properties() {
    local docker_sh="$1"
    local body
    body="$(awk '/^docker_postgres_decode_d5_role_state\(\)/,/^}/' "${docker_sh}" | grep -v '^[[:space:]]*#')"
    [[ "${body}" == *"sjv-postgresql"* ]] || return 1
    [[ "${body}" == *"sjv_decode_d5"* ]] || return 1
    [[ "${body}" == *"rolcanlogin"* && "${body}" == *"NOT rolsuper"* ]] || return 1
    [[ "${body}" == *"NOT rolcreatedb"* && "${body}" == *"NOT rolcreaterole"* ]] || return 1
    [[ "${body}" == *"NOT rolinherit"* && "${body}" == *"NOT rolbypassrls"* ]] || return 1
    [[ "${body}" == *"member.rolname = 'sjv_decode_d5'"* ]] || return 1
    [[ "${body}" == *"granted.rolname = 'sjv_decode_d5'"* ]] || return 1
    [[ "${body}" == *"rolpassword IS NOT NULL"* ]] || return 1
    [[ "${body}" != *'${1}'* && "${body}" != *'$@'* && "${body}" != *'$*'* ]] || return 1
    [[ "${body}" != *" -t"* && "${body}" != *" -it"* && "${body}" != *" -ti"* ]] || return 1
    return 0
}

static_decode_d5_password_script_properties() {
    local script="$1"
    local body help_block
    body="$(grep -v '^[[:space:]]*#' "${script}")"
    help_block="$(awk '/^case "\$\{1:-\}" in$/,/^esac$/' "${script}")"
    [[ "${body}" == *"env_load_runtime"* ]] || return 1
    [[ "${body}" == *'RUNTIME_ENV[PG_DECODE_D5_PASSWORD]'* ]] || return 1
    [[ "${body}" != *"ENV_GENERATED_SECRET_RE"* && "${body}" != *"ENV_MIN_GENERATED_LENGTH"* ]] || return 1
    [[ "${help_block}" == *'[[ $# -eq 1 ]] || fail "--help takes no additional arguments."'* ]] || return 1
    printf '%s\n' "${body}" | awk '
        /env_load_runtime/ { loaded = 1 }
        /decode_d5_secret=/ { if (!loaded) exit 1 }
        /docker_postgres_set_decode_d5_password/ { called = 1 }
        END { exit !(loaded && called) }
    ' || return 1
    printf '%s\n' "${body}" | grep -Eq '^[[:space:]]*docker([[:space:]]|$)' && return 1
    printf '%s\n' "${body}" | grep -Eq '(echo|info|ok|warn|error|fail).*decode_d5_secret' && return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_set_decode_d5_password[[:space:]]+"\$@"' || return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_decode_d5_role_state[[:space:]]+"\$@"' || return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_set_decode_d5_password[[:space:]]+.*decode_d5_secret' && return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_postgres_decode_d5_role_state[[:space:]]+.*decode_d5_secret' && return 1
    return 0
}

static_test_decode_d5_password() {
    print_section "Decode D5 role password"
    local docker_sh="${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    local script="${REPO_ROOT}/scripts/set-decode-d5-password.sh"
    local exec_body allow_body
    local migration_pre="${REPO_ROOT}/app/backend/alembic/versions/0042_pre.sql"
    local migration_post="${REPO_ROOT}/app/backend/alembic/versions/0042_post.sql"
    local migration_py="${REPO_ROOT}/app/backend/alembic/versions/0042_decode_d5_role.py"

    t_check "set-decode-d5-password.sh exists and is executable" test -x "${script}"
    t_check "set-decode-d5-password.sh keeps format validation in env_load_runtime" \
        static_decode_d5_password_script_properties "${script}"
    t_check "D5 password helper forwards two stdin lines and keeps the secret out of argv" \
        static_decode_d5_password_helper_properties "${docker_sh}"
    t_check "D5 role-state helper checks 0042 attributes and both membership directions" \
        static_decode_d5_role_state_helper_properties "${docker_sh}"
    t_check "migration 0042 still creates sjv_decode_d5 without a password" \
        bash -c '! grep -Eq "PASSWORD '\''|PASSWORD \\\\|\\\\password|PG_DECODE_D5_PASSWORD" "$1" "$2" "$3" "$4" "$5" "$6"' \
        _ "${migration_pre}" "${migration_post}" "${migration_py}" \
          "${REPO_ROOT}/app/backend/alembic/versions/0043_pre.sql" \
          "${REPO_ROOT}/app/backend/alembic/versions/0043_post.sql" \
          "${REPO_ROOT}/app/backend/alembic/versions/0043_decode_d5_allowlist.py"

    exec_body="$(awk '/^docker_postgres_exec\(\)/,/^}/' "${docker_sh}")"
    allow_body="$(awk '/^docker_require_service\(\)/,/^}/' "${docker_sh}")"
    t_check "general postgres exec still refuses extra psql arguments" \
        bash -c 'printf "%s\n" "$1" | grep -q "Refusing psql arguments" && ! printf "%s\n" "$1" | grep -q "\\\\password"' _ "${exec_body}"
    t_check "postgresql stays off the general container allow-list" \
        bash -c '[[ "$1" == *"sjv-traefik|sjv-crowdsec|sjv-backup"* && "$1" != *"sjv-postgresql"* ]]' _ "${allow_body}"

    local canary_dir="${T_RUN_DIR}/decode-d5-password-static"
    mkdir -p "${canary_dir}"
    cat > "${canary_dir}/helper-argv.sh" <<'EOF'
docker_postgres_set_decode_d5_password() {
    IFS= read -r first
    IFS= read -r second
    docker exec -i -u postgres sjv-postgresql \
        psql -d "${db}" -U "${user}" -c '\password sjv_decode_d5' "${first}"
}
EOF
    if static_decode_d5_password_helper_properties "${canary_dir}/helper-argv.sh"; then
        t_fail "a D5 password helper that puts the secret in argv is refused"
    else
        t_pass "a D5 password helper that puts the secret in argv is refused"
    fi
    cat > "${canary_dir}/helper-format.sh" <<'EOF'
docker_postgres_set_decode_d5_password() {
    IFS= read -r first
    IFS= read -r second
    [[ "${first}" =~ ^[A-Za-z0-9_-]+$ ]] || fail "bad"
    printf '%s\n%s\n' "${first}" "${second}" \
        | docker exec -i -u postgres sjv-postgresql \
            psql -d "${db}" -U "${user}" -c '\password sjv_decode_d5'
}
EOF
    if static_decode_d5_password_helper_properties "${canary_dir}/helper-format.sh"; then
        t_fail "a D5 password helper with its own format regex is refused"
    else
        t_pass "a D5 password helper with its own format regex is refused"
    fi
    cat > "${canary_dir}/script-help.sh" <<'EOF'
case "${1:-}" in
    --help|-h)
        usage
        exit 0
        ;;
esac
env_load_runtime
decode_d5_secret="${RUNTIME_ENV[PG_DECODE_D5_PASSWORD]-}"
docker_postgres_set_decode_d5_password "$@"
EOF
    if static_decode_d5_password_script_properties "${canary_dir}/script-help.sh"; then
        t_fail "a D5 help handler that ignores extra arguments is refused"
    else
        t_pass "a D5 help handler that ignores extra arguments is refused"
    fi
}

static_collector_deploy_script_properties() {
    local file="$1" body
    [[ -f "${file}" && ! -L "${file}" ]] || return 1
    body="$(cat "${file}")"
    printf '%s\n' "${body}" | grep -q '^docker_build_collector$' || return 1
    printf '%s\n' "${body}" | grep -q '^docker_compose_up_collector$' || return 1
    printf '%s\n' "${body}" | grep -q 'app/collector/Dockerfile' || return 1
    printf '%s\n' "${body}" | grep -q '/docker-data/stacks/infrastructure-sjv' || return 1
    printf '%s\n' "${body}" | grep -q 'cmp -s' || return 1
    printf '%s\n' "${body}" | grep -q 'collector_compare_build_sources' || return 1
    printf '%s\n' "${body}" | grep -Eq '^[[:space:]]*docker([[:space:]]|$)' && return 1
    printf '%s\n' "${body}" | grep -Eq 'compose[[:space:]]+down|compose[[:space:]]+rm' && return 1
    printf '%s\n' "${body}" | grep -Eq 'docker[[:space:]]+(volume|network|system)' && return 1
    printf '%s\n' "${body}" | grep -Eq 'docker_restart|docker_compose[[:space:]]' && return 1
    printf '%s\n' "${body}" | grep -Eq 'deploy\.sh|mqtt-users\.sh|update-env\.sh' && return 1
    printf '%s\n' "${body}" | grep -Eq 'sjv-postgresql|sjv-mosquitto' && return 1
    printf '%s\n' "${body}" | grep -Eq '(PASSWORD|SECRET|TOKEN)=' && return 1
    awk '
        /^docker_build_collector$/ { build=NR }
        /^docker_compose_up_collector$/ { up=NR }
        END { exit !(build > 0 && up > build) }
    ' "${file}" || return 1
    return 0
}

static_collector_helper_fail() {
    printf '    collector helper check failed: %s\n' "$1"
    return 1
}

static_collector_helper_properties() {
    local file="$1" allow_body build_body up_body assert_body deps_body
    [[ -f "${file}" && ! -L "${file}" ]] || static_collector_helper_fail "helper file is missing" || return 1
    allow_body="$(awk '/^docker_require_service\(\)/,/^}/' "${file}")"
    [[ "${allow_body}" == *"sjv-traefik|sjv-crowdsec|sjv-backup"* ]] \
        || static_collector_helper_fail "general allow-list is not traefik/crowdsec/backup" || return 1
    [[ "${allow_body}" != *"sjv-collector"* ]] \
        || static_collector_helper_fail "sjv-collector is on the general allow-list" || return 1
    [[ "${allow_body}" != *"sjv-postgresql"* ]] \
        || static_collector_helper_fail "sjv-postgresql is on the general allow-list" || return 1
    [[ "${allow_body}" != *"sjv-mosquitto"* ]] \
        || static_collector_helper_fail "sjv-mosquitto is on the general allow-list" || return 1
    build_body="$(awk '/^docker_build_collector\(\)/,/^}/' "${file}")"
    up_body="$(awk '/^docker_compose_up_collector\(\)/,/^}/' "${file}")"
    assert_body="$(awk '/^docker_collector_assert_compose\(\)/,/^}/' "${file}")"
    deps_body="$(awk '/^docker_collector_require_dependencies\(\)/,/^}/' "${file}")"
    [[ -n "${build_body}" && -n "${up_body}" ]] \
        || static_collector_helper_fail "build and start helpers are not separate" || return 1
    printf '%s\n' "${build_body}" | grep -q 'accepts no arguments' \
        || static_collector_helper_fail "docker_build_collector does not refuse arguments" || return 1
    printf '%s\n' "${up_body}" | grep -q 'accepts no arguments' \
        || static_collector_helper_fail "docker_compose_up_collector does not refuse arguments" || return 1
    if printf '%s\n' "${build_body}" | grep -Eq '\$[@*]|\$\{?[0-9]'; then
        static_collector_helper_fail "docker_build_collector forwards caller arguments"
        return 1
    fi
    if printf '%s\n' "${up_body}" | grep -Eq '\$[@*]|\$\{?[0-9]'; then
        static_collector_helper_fail "docker_compose_up_collector forwards caller arguments"
        return 1
    fi
    printf '%s\n' "${build_body}" | grep -q -- '--project-name "${STACK_NAME}"' \
        || static_collector_helper_fail "build helper does not pin STACK_NAME" || return 1
    printf '%s\n' "${up_body}" | grep -q -- '--project-name "${STACK_NAME}"' \
        || static_collector_helper_fail "start helper does not pin STACK_NAME" || return 1
    printf '%s\n' "${build_body}" | grep -q -- '--project-directory "${STACK_DIR}"' \
        || static_collector_helper_fail "build helper does not pin STACK_DIR" || return 1
    printf '%s\n' "${up_body}" | grep -q -- '--project-directory "${STACK_DIR}"' \
        || static_collector_helper_fail "start helper does not pin STACK_DIR" || return 1
    printf '%s\n' "${build_body}" | grep -q 'TRAEFIK_PROXY_ADDRESS' \
        || static_collector_helper_fail "build helper does not pass TRAEFIK_PROXY_ADDRESS" || return 1
    printf '%s\n' "${up_body}" | grep -q 'TRAEFIK_PROXY_ADDRESS' \
        || static_collector_helper_fail "start helper does not pass TRAEFIK_PROXY_ADDRESS" || return 1
    printf '%s\n' "${build_body}" | grep -q 'docker_read_proxy_address' \
        || static_collector_helper_fail "build helper does not read the proxy address" || return 1
    printf '%s\n' "${up_body}" | grep -q 'docker_read_proxy_address' \
        || static_collector_helper_fail "start helper does not read the proxy address" || return 1
    printf '%s\n' "${build_body}" | grep -q 'build sjv-collector' \
        || static_collector_helper_fail "build helper does not build sjv-collector" || return 1
    printf '%s\n' "${up_body}" | grep -q 'up -d --no-deps sjv-collector' \
        || static_collector_helper_fail "start helper does not use up -d --no-deps sjv-collector" || return 1
    if printf '%s\n' "${build_body}" | grep -q 'up -d'; then
        static_collector_helper_fail "build helper starts a container"
        return 1
    fi
    if printf '%s\n' "${up_body}" | grep -q 'build sjv-collector'; then
        static_collector_helper_fail "start helper builds the image"
        return 1
    fi
    printf '%s\n' "${build_body}" | grep -q 'Test mode refuses collector Docker operations' \
        || printf '%s\n' "${build_body}" | grep -q 'docker_collector_refuse_test_mode' \
        || static_collector_helper_fail "build helper does not refuse test mode" || return 1
    awk '/^docker_collector_refuse_test_mode\(\)/,/^}/' "${file}" \
        | grep -q 'Test mode refuses collector Docker operations' \
        || static_collector_helper_fail "test mode refusal helper is missing" || return 1
    awk '/^docker_require_collector_name\(\)/,/^}/' "${file}" \
        | grep -q 'SJV_COLLECTOR_CONTAINER' \
        || static_collector_helper_fail "collector name check is not pinned" || return 1
    grep -q 'SJV_COLLECTOR_CONTAINER="sjv-collector"' "${file}" \
        || static_collector_helper_fail "collector container is not sjv-collector" || return 1
    grep -q 'SJV_COLLECTOR_IMAGE="sjv-collector:local"' "${file}" \
        || static_collector_helper_fail "collector image is not sjv-collector:local" || return 1
    grep -q 'SJV_COLLECTOR_DOCKERFILE="app/collector/Dockerfile"' "${file}" \
        || static_collector_helper_fail "collector Dockerfile is not app/collector/Dockerfile" || return 1
    [[ -n "${assert_body}" ]] \
        || static_collector_helper_fail "compose assertion helper is missing" || return 1
    printf '%s\n' "${assert_body}" | grep -Eq 'SJV_COLLECTOR_DOCKERFILE|app/collector/Dockerfile' \
        || static_collector_helper_fail "compose assertion does not check the collector Dockerfile" || return 1
    printf '%s\n' "${assert_body}" | grep -Eq 'SJV_COLLECTOR_IMAGE|sjv-collector:local' \
        || static_collector_helper_fail "compose assertion does not check image sjv-collector:local" || return 1
    printf '%s\n' "${assert_body}" | grep -q '${STACK_DIR}' \
        || static_collector_helper_fail "compose assertion does not check the runtime STACK_DIR context" || return 1
    if printf '%s\n' "${deps_body}" | grep -q 'docker restart'; then
        static_collector_helper_fail "dependency helper restarts a container"
        return 1
    fi
    if printf '%s\n' "${deps_body}" | grep -q 'compose'; then
        static_collector_helper_fail "dependency helper starts Compose services"
        return 1
    fi
    awk '/^docker_compose\(\)/,/^}/' "${file}" | grep -q 'up) ;;' \
        || static_collector_helper_fail "general compose helper is not limited to up" || return 1
    if awk '/^docker_compose\(\)/,/^}/' "${file}" | grep -q 'build)'; then
        static_collector_helper_fail "general compose helper allows build"
        return 1
    fi
    return 0
}

static_test_collector_deploy() {
    print_section "Collector build and deploy"
    local docker_sh="${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    local script="${REPO_ROOT}/scripts/deploy-collector.sh"
    local canary_dir hits

    t_check "deploy-collector.sh exists and is executable" test -x "${script}"
    t_check "collector helpers stay fixed and do not widen the general allow-list" \
        static_collector_helper_properties "${docker_sh}"
    t_check "deploy-collector.sh builds before start and stays on the helpers" \
        static_collector_deploy_script_properties "${script}"
    t_check "deploy-collector.sh contains no direct Docker command" \
        bash -c '! grep -Eq "^[[:space:]]*docker([[:space:]]|$)" "$1"' _ "${script}"
    t_check "general postgres exec helper still refuses extra services" \
        bash -c 'awk "/^docker_require_service\\(\\)/,/^}/" "$1" | grep -q "sjv-traefik|sjv-crowdsec|sjv-backup" && ! awk "/^docker_require_service\\(\\)/,/^}/" "$1" | grep -q sjv-collector' _ "${docker_sh}"

    hits="$(awk '/^docker_build_collector\(\)/,/^}/' "${docker_sh}"; awk '/^docker_compose_up_collector\(\)/,/^}/' "${docker_sh}")"
    t_check "collector Compose start uses --no-deps and does not start PostgreSQL or Mosquitto" \
        bash -c '[[ "$1" == *"up -d --no-deps sjv-collector"* ]] && [[ "$1" != *"sjv-postgresql"* ]] && [[ "$1" != *"sjv-mosquitto"* ]] && [[ "$1" != *"compose down"* ]]' _ "${hits}"

    canary_dir="${T_RUN_DIR}/collector-deploy-static"
    mkdir -p "${canary_dir}"
    cat > "${canary_dir}/wide-allow.sh" <<'EOF'
docker_require_service() {
    case "$1" in
        sjv-traefik|sjv-crowdsec|sjv-backup|sjv-collector) ;;
        *) fail "Refusing to touch container ${1}." ;;
    esac
}
EOF
    if static_collector_helper_properties "${canary_dir}/wide-allow.sh"; then
        t_fail "a general allow-list that includes sjv-collector is refused"
    else
        t_pass "a general allow-list that includes sjv-collector is refused"
    fi
    cat > "${canary_dir}/script-down.sh" <<'EOF'
docker_build_collector
docker compose down
docker_compose_up_collector
EOF
    if static_collector_deploy_script_properties "${canary_dir}/script-down.sh"; then
        t_fail "a collector script that runs compose down is refused"
    else
        t_pass "a collector script that runs compose down is refused"
    fi
    cat > "${canary_dir}/script-deps.sh" <<'EOF'
docker_compose up -d sjv-postgresql sjv-mosquitto
docker_build_collector
docker_compose_up_collector
EOF
    if static_collector_deploy_script_properties "${canary_dir}/script-deps.sh"; then
        t_fail "a collector script that starts PostgreSQL or Mosquitto is refused"
    else
        t_pass "a collector script that starts PostgreSQL or Mosquitto is refused"
    fi

    static_test_collector_content_sync
}

# Extracts the collector source comparison helpers into an isolated file.
# Each source line is printed at most once.
static_collector_sync_functions_file() {
    local dest="$1"
    awk '
        BEGIN { emit=0 }
        /^COLLECTOR_REQUIRED=\(/ { emit=1 }
        /^COLLECTOR_DOCKERFILE_FILES=\(/ { emit=1 }
        /^COLLECTOR_SYNC_TREES=\(/ { emit=1 }
        /^usage\(\)/ { emit=0 }
        /^collector_require_regular_file\(\)/ { emit=1 }
        /^collector_check_runtime_stack\(\)/ { emit=0 }
        emit { print }
    ' "${REPO_ROOT}/scripts/deploy-collector.sh" > "${dest}"
}

static_collector_extracted_function_once() {
    local file="$1" fn="$2" count
    count="$(grep -c "^${fn}()" "${file}" || true)"
    [[ "${count}" -eq 1 ]]
}

static_collector_seed_sync_tree() {
    local root="$1"
    mkdir -p "${root}/compose" \
        "${root}/app/collector" \
        "${root}/app/backend/sjv_ingest" \
        "${root}/app/backend/sjv_collector"
    printf 'name: infrastructure-sjv\n' > "${root}/compose.yml"
    printf 'services: {}\n' > "${root}/compose/60-collector.yml"
    printf 'FROM scratch\n' > "${root}/app/collector/Dockerfile"
    printf '[project]\nname = "sjv"\n' > "${root}/app/backend/pyproject.toml"
    printf 'lock\n' > "${root}/app/backend/uv.lock"
    printf 'ingest\n' > "${root}/app/backend/sjv_ingest/__init__.py"
    printf 'collector\n' > "${root}/app/backend/sjv_collector/__init__.py"
}

static_collector_run_sync() {
    local fnfile="$1" git_root="$2" stack_root="$3"
    (
        # shellcheck disable=SC1090
        source "${fnfile}"
        collector_compare_build_sources "${git_root}" "${stack_root}"
    )
}

static_collector_sync_then_build() {
    local fnfile="$1" git_root="$2" stack_root="$3" marker="$4"
    (
        # shellcheck disable=SC1090
        source "${fnfile}"
        collector_compare_build_sources "${git_root}" "${stack_root}"
        printf 'build\n' > "${marker}"
    )
}

static_test_collector_content_sync() {
    print_section "Collector source content sync"
    local base="${T_RUN_DIR}/collector-content-sync"
    local fnfile="${base}/sync-fns.sh"
    local git_root stack_root marker
    mkdir -p "${base}"
    static_collector_sync_functions_file "${fnfile}"
    t_check "extracted collector sync helpers parse with bash -n" bash -n "${fnfile}"
    t_check "extracted COLLECTOR_REQUIRED is present" grep -q '^COLLECTOR_REQUIRED=(' "${fnfile}"
    t_check "extracted COLLECTOR_DOCKERFILE_FILES is present" grep -q '^COLLECTOR_DOCKERFILE_FILES=(' "${fnfile}"
    t_check "extracted COLLECTOR_SYNC_TREES is present" grep -q '^COLLECTOR_SYNC_TREES=(' "${fnfile}"
    t_check "collector_require_regular_file is extracted once" \
        static_collector_extracted_function_once "${fnfile}" collector_require_regular_file
    t_check "collector_list_rel_paths is extracted once" \
        static_collector_extracted_function_once "${fnfile}" collector_list_rel_paths
    t_check "collector_compare_regular_file is extracted once" \
        static_collector_extracted_function_once "${fnfile}" collector_compare_regular_file
    t_check "collector_compare_tree is extracted once" \
        static_collector_extracted_function_once "${fnfile}" collector_compare_tree
    t_check "collector_compare_build_sources is extracted once" \
        static_collector_extracted_function_once "${fnfile}" collector_compare_build_sources
    t_check "collector_check_runtime_stack is not extracted" \
        bash -c '! grep -q "^collector_check_runtime_stack()" "$1"' _ "${fnfile}"

    git_root="${base}/identical/git"
    stack_root="${base}/identical/stack"
    static_collector_seed_sync_tree "${git_root}"
    static_collector_seed_sync_tree "${stack_root}"
    t_expect_ok "identical collector source trees pass" \
        static_collector_run_sync "${fnfile}" "${git_root}" "${stack_root}"

    git_root="${base}/content/git"
    stack_root="${base}/content/stack"
    static_collector_seed_sync_tree "${git_root}"
    static_collector_seed_sync_tree "${stack_root}"
    printf 'changed-runtime\n' > "${stack_root}/app/backend/sjv_collector/__init__.py"
    t_expect_fail "same filename with different content is refused" \
        "app/backend/sjv_collector/__init__.py" \
        static_collector_run_sync "${fnfile}" "${git_root}" "${stack_root}"
    t_run static_collector_run_sync "${fnfile}" "${git_root}" "${stack_root}"
    t_check "content mismatch does not print file contents" \
        t_not_contains "${T_OUT}" "changed-runtime"

    git_root="${base}/missing/git"
    stack_root="${base}/missing/stack"
    static_collector_seed_sync_tree "${git_root}"
    static_collector_seed_sync_tree "${stack_root}"
    rm -f "${stack_root}/app/backend/sjv_ingest/__init__.py"
    t_expect_fail "a missing runtime file is refused" \
        "app/backend/sjv_ingest/__init__.py" \
        static_collector_run_sync "${fnfile}" "${git_root}" "${stack_root}"

    git_root="${base}/extra/git"
    stack_root="${base}/extra/stack"
    static_collector_seed_sync_tree "${git_root}"
    static_collector_seed_sync_tree "${stack_root}"
    printf 'extra\n' > "${stack_root}/app/collector/extra.txt"
    t_expect_fail "an extra runtime file is refused" \
        "app/collector/extra.txt" \
        static_collector_run_sync "${fnfile}" "${git_root}" "${stack_root}"

    git_root="${base}/symlink/git"
    stack_root="${base}/symlink/stack"
    static_collector_seed_sync_tree "${git_root}"
    static_collector_seed_sync_tree "${stack_root}"
    ln -s "__init__.py" "${git_root}/app/backend/sjv_ingest/alias.py"
    t_expect_fail "a symlink in the source tree is refused" \
        "app/backend/sjv_ingest/alias.py" \
        static_collector_run_sync "${fnfile}" "${git_root}" "${stack_root}"

    git_root="${base}/nobuild/git"
    stack_root="${base}/nobuild/stack"
    marker="${base}/nobuild/docker-build.marker"
    static_collector_seed_sync_tree "${git_root}"
    static_collector_seed_sync_tree "${stack_root}"
    printf 'stale\n' > "${stack_root}/app/backend/uv.lock"
    t_expect_fail "failed source sync does not start a Docker build" \
        "app/backend/uv.lock" \
        static_collector_sync_then_build "${fnfile}" "${git_root}" "${stack_root}" "${marker}"
    t_check "failed source sync leaves no Docker build marker" test ! -e "${marker}"

    t_check "deploy-collector.sh compares sources before docker_build_collector" \
        bash -c 'awk "
            /^collector_check_runtime_stack$/ { check=NR }
            /^docker_build_collector$/ { build=NR }
            END { exit !(check > 0 && build > check) }
        " "$1"' _ "${REPO_ROOT}/scripts/deploy-collector.sh"
}

static_test_decode_d5_runtime() {
    print_section "Decode D5 host runtime"
    local unit="${REPO_ROOT}/ops/systemd/sjv-decode-d5.service"
    local url_script="${REPO_ROOT}/scripts/write-decode-d5-url.sh"
    local runtime_script="${REPO_ROOT}/scripts/install-decode-d5-runtime.sh"
    local meter_key="${REPO_ROOT}/app/backend/sjv_keys/meter_key.py"
    local d5_py="${REPO_ROOT}/app/backend/sjv_decode/d5.py"
    local unit_body url_body runtime_body load_kek_body

    t_check "sjv-decode-d5.service exists" test -f "${unit}"
    unit_body="$(cat "${unit}")"
    t_check "D5 unit is oneshot and runs as sjv-decode-d5" \
        bash -c '[[ "$1" == *"Type=oneshot"* && "$1" == *"User=sjv-decode-d5"* && "$1" == *"Group=sjv-decode-d5"* && "$1" == *"SupplementaryGroups=sjv-decode-candidate"* ]]' \
        _ "${unit_body}"
    t_check "D5 unit loads the app-kek credential" \
        t_contains "${unit_body}" "LoadCredential=app-kek:/docker-data/infrastructure-sjv/secrets/app-kek"
    t_check "D5 unit starts the dedicated venv with the approved URL file" \
        bash -c '[[ "$1" == *"ExecStart=/opt/sjv-decode-d5/venv/bin/python -m sjv_decode.d5 --url-file /var/lib/sjv-decode-d5/database.url"* ]]' \
        _ "${unit_body}"
    t_check "D5 unit has no Install section and no database password environment" \
        bash -c '[[ "$1" != *"SJV_DATABASE_URL"* && "$1" != *"PG_DECODE_D5_PASSWORD"* && "$1" != *"APP_KEK_PATH"* && "$1" != *"EnvironmentFile="* ]] && ! printf "%s\n" "$1" | grep -Eq "^[[:space:]]*\\[Install\\][[:space:]]*$"' \
        _ "${unit_body}"
    t_check "D5 unit hides Docker, secrets and production decode paths" \
        bash -c '[[ "$1" == *"/run/docker.sock"* && "$1" == *"/docker-data/infrastructure-sjv/secrets"* && "$1" == *"/docker-data/infrastructure-sjv/decode "* && "$1" == *"/docker-data/infrastructure-sjv/decode-pin"* && "$1" == *"/docker-data/infrastructure-sjv/decode-helper"* ]]' \
        _ "${unit_body}"
    t_check "D5 unit keeps the offline directory and the candidate path read-only" \
        bash -c '[[ "$1" == *"ReadOnlyPaths="*"/docker-data/infrastructure-sjv/decode-offline"* && "$1" == *"/docker-data/infrastructure-sjv/decode-candidate"* && "$1" != *"ReadWritePaths="* ]]' \
        _ "${unit_body}"

    t_check "write-decode-d5-url.sh exists and is executable" test -x "${url_script}"
    url_body="$(grep -v '^[[:space:]]*#' "${url_script}")"
    t_check "URL writer loads runtime env and drops the password from RUNTIME_ENV" \
        bash -c '[[ "$1" == *"env_load_runtime"* && "$1" == *"unset '\''RUNTIME_ENV[PG_DECODE_D5_PASSWORD]'\''"* && "$1" == *"DECODE_D5_URL_FILE"* ]]' \
        _ "${url_body}"
    t_check "URL writer does not take host or password arguments" \
        bash -c '[[ "$1" == *"accepts no arguments"* && "$1" != *"SJV_DATABASE_URL"* && "$1" == *"chown sjv-decode-d5:sjv-decode-d5"* ]]' _ "${url_body}"
    t_check "URL writer refuses xtrace" t_contains "${url_body}" "Refusing to run with shell xtrace enabled."
    t_check "URL writer fail-closes on an existing production directory" \
        bash -c '[[ "$1" == *"owner is not root"* && "$1" == *"group is not sjv-decode-d5"* && "$1" == *"mode is not 750"* ]]' \
        _ "${url_body}"
    t_check "URL writer discovers the live PostgreSQL IPv4 and does not read a stored host" \
        bash -c '[[ "$1" == *"docker_postgres_decode_d5_ipv4"* && "$1" == *"DECODE_D5_PG_PORT"* && "$1" == *"decode_d5_url_invalidate"* && "$1" != *"RUNTIME_ENV[PG_DECODE_D5_HOST]"* && "$1" != *"RUNTIME_ENV[PG_DECODE_D5_PORT]"* ]]' \
        _ "${url_body}"
    t_check "URL writer checks the endpoint helper status before writing the file" \
        bash -c '[[ "$1" == *"if ! decode_d5_host=\"\$(docker_postgres_decode_d5_ipv4)\""* && "$1" == *"IPv4 discovery failed"* ]]' \
        _ "${url_body}"
    t_check "URL writer invalidates the previous file before environment, mounts and Docker" \
        bash -c 'prep="$(printf "%s\n" "$1" | grep -nF "decode_d5_url_prepare_dir" | tail -n 1 | cut -d: -f1)"; inv="$(printf "%s\n" "$1" | grep -nE "^[[:space:]]*decode_d5_url_invalidate$" | head -n 1 | cut -d: -f1)"; envc="$(printf "%s\n" "$1" | grep -nF "check_environment" | tail -n 1 | cut -d: -f1)"; mounts="$(printf "%s\n" "$1" | grep -nF "require_runtime_mounts" | tail -n 1 | cut -d: -f1)"; docker_cmd="$(printf "%s\n" "$1" | grep -nF "require_command docker" | tail -n 1 | cut -d: -f1)"; [[ -n "${prep}" && -n "${inv}" && -n "${envc}" && -n "${mounts}" && -n "${docker_cmd}" && "${prep}" -lt "${inv}" && "${inv}" -lt "${envc}" && "${inv}" -lt "${mounts}" && "${inv}" -lt "${docker_cmd}" ]]' \
        _ "${url_body}"
    t_check "D5 URL helper inspects only sjv-postgresql on sjv-internal" \
        bash -c 'body="$(awk "/^docker_postgres_decode_d5_ipv4\\(\\)/,/^}/" "$1")"; [[ "$body" == *"sjv-postgresql"* && "$body" == *"sjv-internal"* && "$body" == *"accepts no arguments"* && "$body" != *"172.21.0.4"* && "$body" != *"172.21.0.5"* && "$body" != *"${1}"* ]]' \
        _ "${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    t_check "D5 URL helper reads IPAMConfig as a struct and does not hide inspect errors" \
        bash -c 'body="$(awk "/^docker_postgres_decode_d5_inspect_format\\(\\)/,/^}/" "$1")$(awk "/^docker_postgres_decode_d5_ipv4\\(\\)/,/^}/" "$1")"; [[ "$body" == *".IPAMConfig.IPv4Address"* || "$body" == *"with .IPAMConfig"* ]] && [[ "$body" != *"range .IPAMConfig"* && "$body" != *"SecondaryIPAddresses"* && "$body" != *"2>/dev/null || true"* && "$body" == *"Docker inspect of sjv-postgresql failed"* ]]' \
        _ "${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    t_check "D5 URL helper returns immediately on inspect or validation failure" \
        bash -c 'body="$(awk "/^docker_postgres_decode_d5_ipv4\\(\\)/,/^}/" "$1")"; [[ "$body" == *"docker_postgres_decode_d5_inspect_format"* && "$body" == *"docker_postgres_decode_d5_network_format"* && "$body" == *"return 1"* && "$body" != *"|| fail"* && "$body" != *"SecondaryIPAddresses"* && "$body" != *"172.21.0.4"* && "$body" != *"172.21.0.5"* ]]' \
        _ "${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    t_check "D5 inspect wrappers return a failed Docker status before any printf" \
        bash -c '
            inspect="$(awk "/^docker_postgres_decode_d5_inspect_format\\(\\)/,/^}/" "$1")"
            network="$(awk "/^docker_postgres_decode_d5_network_format\\(\\)/,/^}/" "$1")"
            inspect_assign="$(printf "%s\n" "$inspect" | grep -nF "docker inspect -f" | head -n 1 | cut -d: -f1)"
            inspect_rc="$(printf "%s\n" "$inspect" | grep -nF "inspect_rc=\$?" | head -n 1 | cut -d: -f1)"
            inspect_fail="$(printf "%s\n" "$inspect" | grep -n "inspect_rc.*-ne 0" | head -n 1 | cut -d: -f1)"
            inspect_ret="$(printf "%s\n" "$inspect" | grep -nF "return 1" | tail -n 1 | cut -d: -f1)"
            inspect_print="$(printf "%s\n" "$inspect" | grep -nF "printf '\''%s'\''" | head -n 1 | cut -d: -f1)"
            network_assign="$(printf "%s\n" "$network" | grep -nF "docker network inspect -f" | head -n 1 | cut -d: -f1)"
            network_rc="$(printf "%s\n" "$network" | grep -nF "inspect_rc=\$?" | head -n 1 | cut -d: -f1)"
            network_fail="$(printf "%s\n" "$network" | grep -n "inspect_rc.*-ne 0" | head -n 1 | cut -d: -f1)"
            network_ret="$(printf "%s\n" "$network" | grep -nF "return 1" | tail -n 1 | cut -d: -f1)"
            network_print="$(printf "%s\n" "$network" | grep -nF "printf '\''%s'\''" | head -n 1 | cut -d: -f1)"
            [[ "$inspect" == *"sjv-postgresql"* && "$inspect" == *"accepts one format"* && "$inspect" != *"2>/dev/null"* && "$inspect" != *"fail "* ]] || exit 1
            [[ "$network" == *"sjv-internal"* && "$network" == *"accepts one format"* && "$network" != *"2>/dev/null"* && "$network" != *"fail "* ]] || exit 1
            [[ -n "$inspect_assign" && -n "$inspect_rc" && -n "$inspect_fail" && -n "$inspect_ret" && -n "$inspect_print" ]] || exit 1
            [[ -n "$network_assign" && -n "$network_rc" && -n "$network_fail" && -n "$network_ret" && -n "$network_print" ]] || exit 1
            [[ "$inspect_assign" -le "$inspect_rc" && "$inspect_rc" -le "$inspect_fail" && "$inspect_fail" -lt "$inspect_ret" && "$inspect_ret" -lt "$inspect_print" ]] || exit 1
            [[ "$network_assign" -le "$network_rc" && "$network_rc" -le "$network_fail" && "$network_fail" -lt "$network_ret" && "$network_ret" -lt "$network_print" ]] || exit 1
        ' _ "${REPO_ROOT}/scripts/lib/deploy/docker.sh"

    local url_unit="${REPO_ROOT}/ops/systemd/sjv-decode-d5-url.service"
    local url_unit_body
    t_check "sjv-decode-d5-url.service exists" test -f "${url_unit}"
    url_unit_body="$(cat "${url_unit}")"
    t_check "D5 URL unit is a root-only oneshot without Install" \
        bash -c '[[ "$1" == *"Type=oneshot"* && "$1" == *"User=root"* && "$1" == *"Group=root"* && "$1" == *"RemainAfterExit=no"* && "$1" == *"ExecStart=/incus-dir/git/Infrastructure-sjv/scripts/write-decode-d5-url.sh"* ]] && ! printf "%s\n" "$1" | grep -Eq "^[[:space:]]*\\[Install\\][[:space:]]*$"' \
        _ "${url_unit_body}"
    t_check "D5 URL unit can write only the URL directory" \
        bash -c '[[ "$1" == *"ReadWritePaths=/var/lib/sjv-decode-d5"* && "$1" != *"InaccessiblePaths="*"/run/docker.sock"* ]]' \
        _ "${url_unit_body}"
    t_check "D5 unit requires the URL preparation and starts only after it" \
        bash -c '[[ "$1" == *"Requires="*"sjv-decode-d5-url.service"* && "$1" == *"After="*"sjv-decode-d5-url.service"* && "$1" == *"RemainAfterExit=no"* && "$1" == *"/run/docker.sock"* ]]' \
        _ "${unit_body}"
    t_check "D5 URL unit has Unit and Service sections" \
        bash -c '[[ "$1" == *$'"'"'\n[Unit]\n'"'"'* && "$1" == *$'"'"'\n[Service]\n'"'"'* ]]' \
        _ $'\n'"${url_unit_body}"$'\n'
    t_check "D5 unit has Unit and Service sections" \
        bash -c '[[ "$1" == *$'"'"'\n[Unit]\n'"'"'* && "$1" == *$'"'"'\n[Service]\n'"'"'* ]]' \
        _ $'\n'"${unit_body}"$'\n'
    if command -v systemd-analyze >/dev/null 2>&1; then
        t_run systemd-analyze verify "${url_unit}"
        if [[ "${T_RC}" -eq 0 ]]; then
            t_pass "systemd-analyze verify sjv-decode-d5-url.service"
        elif [[ "${T_OUT}" == *"Unknown key"* || "${T_OUT}" == *"Failed to parse"* \
            || "${T_OUT}" == *"Invalid"* || "${T_OUT}" == *"bad unit file setting"* ]]; then
            t_fail "systemd-analyze verify sjv-decode-d5-url.service: ${T_OUT}"
        else
            t_skip "systemd-analyze verify sjv-decode-d5-url.service needs host units or identities"
        fi
        t_run systemd-analyze verify "${unit}"
        if [[ "${T_RC}" -eq 0 ]]; then
            t_pass "systemd-analyze verify sjv-decode-d5.service"
        elif [[ "${T_OUT}" == *"Unknown key"* || "${T_OUT}" == *"Failed to parse"* \
            || "${T_OUT}" == *"Invalid"* || "${T_OUT}" == *"bad unit file setting"* ]]; then
            t_fail "systemd-analyze verify sjv-decode-d5.service: ${T_OUT}"
        else
            t_skip "systemd-analyze verify sjv-decode-d5.service needs host units or identities"
        fi
    else
        t_skip "systemd-analyze is not available for D5 unit syntax validation"
    fi

    local systemd_script="${REPO_ROOT}/scripts/install-decode-d5-systemd.sh"
    local systemd_body
    t_check "install-decode-d5-systemd.sh exists and is executable" test -x "${systemd_script}"
    systemd_body="$(grep -v '^[[:space:]]*#' "${systemd_script}")"
    t_check "D5 systemd installer copies both units and only reloads systemd" \
        bash -c '[[ "$1" == *"sjv-decode-d5-url.service"* && "$1" == *"sjv-decode-d5.service"* && "$1" == *"install -o root -g root -m 0644"* && "$1" == *"systemctl daemon-reload"* && "$1" != *"systemctl enable"* && "$1" != *"systemctl start"* && "$1" != *"systemctl restart"* ]]' \
        _ "${systemd_body}"
    t_check "D5 systemd installer refuses Debian-only production use, root, and unsafe files" \
        bash -c '[[ "$1" == *"Debian Incus container"* && "$1" == *"is a symlink"* && "$1" == *"is not a regular file"* && "$1" == *"check_environment"* ]]' \
        _ "${systemd_body}"
    t_check "D5 systemd installer still refuses symlink source and destination unit files" \
        bash -c '[[ "$1" == *"Refusing to install it."* && "$1" == *"Refusing to replace it."* && "$1" == *"[[ ! -L \"\${path}\" ]]"* && "$1" == *"[[ ! -L \"\${DECODE_D5_SYSTEMD_SOURCE_DIR}\" ]]"* ]]' \
        _ "${systemd_body}"
    t_check "D5 systemd installer accepts only a verified Debian os-release target" \
        bash -c '[[ "$1" == *"/usr/lib/os-release"* && "$1" == *"readlink"* && "$1" == *"DECODE_D5_OS_RELEASE_SOURCE"* && "$1" == *"unexpected path"* && "$1" == *"dangling symlink"* && "$1" == *"SJV_TEST_OS_RELEASE"* && "$1" == *"TEST_TMP_ROOT"* && "$1" == *"pwd -P"* && "$1" == *"decode_d5_systemd_require_test_os_release_parent"* && "$1" != *"[[ ! -L \"\${os_release}\" ]]"* ]]' \
        _ "${systemd_body}"
    t_check "D5 systemd installer sources os-release only after the path is verified" \
        bash -c 'verify_line="$(printf "%s\n" "$1" | grep -nF "decode_d5_systemd_verified_os_release" | tail -n 1 | cut -d: -f1)"; source_line="$(printf "%s\n" "$1" | grep -nF "source \"\${DECODE_D5_OS_RELEASE_SOURCE}\"" | head -n 1 | cut -d: -f1)"; [[ -n "${verify_line}" && -n "${source_line}" && "${verify_line}" -lt "${source_line}" ]]' \
        _ "${systemd_body}"
    t_check "D5 systemd installer requires systemd-detect-virt --container = lxc" \
        bash -c '[[ "$1" == *"systemd-detect-virt --container"* && "$1" == *"lxc"* && "$1" == *"SJV_TEST_OS_RELEASE"* ]]' \
        _ "${systemd_body}"

    t_check "install-decode-d5-runtime.sh exists and is executable" test -x "${runtime_script}"
    runtime_body="$(grep -v '^[[:space:]]*#' "${runtime_script}")"
    t_check "D5 runtime install uses the locked d5 group and the dedicated venv" \
        bash -c '[[ "$1" == *"uv sync --frozen"* && "$1" == *"--only-group d5"* && "$1" == *"DECODE_D5_VENV"* && "$1" != *"pip install"* && "$1" != *"chown -R"* && "$1" != *"chmod -R"* ]]' \
        _ "${runtime_body}"
    t_check "D5 runtime install fail-closes on owner, writability and symlink checks" \
        bash -c '[[ "$1" == *"owner is not the required account"* && "$1" == *"writable by group or others"* && "$1" == *"is a symlink"* && "$1" == *"decode_d5_runtime_require_dir"* ]]' \
        _ "${runtime_body}"
    t_check "D5 runtime install refuses a symlink before creating the runtime directory" \
        bash -c 'symlink_line="$(printf "%s\n" "$1" | grep -nF "[[ ! -L \"\${DECODE_D5_RUNTIME_DIR}\" ]]" | head -n 1 | cut -d: -f1)"; install_line="$(printf "%s\n" "$1" | grep -nF "install -d -m 0755 \"\${DECODE_D5_RUNTIME_DIR}\"" | head -n 1 | cut -d: -f1)"; [[ -n "${symlink_line}" && -n "${install_line}" && "${symlink_line}" -lt "${install_line}" ]]' \
        _ "${runtime_body}"
    t_check "project root stores a regular .uv-version file with one X.Y.Z line" \
        bash -c 'file="$1"; line=""; extra=""; [[ -f "$file" && ! -L "$file" ]] || exit 1; { if ! IFS= read -r line; then [[ -n "$line" ]] || exit 1; fi; if IFS= read -r extra || [[ -n "$extra" ]]; then exit 1; fi; } < "$file"; [[ "$line" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]' \
        _ "${REPO_ROOT}/.uv-version"
    t_check "D5 runtime install reads the required uv version from .uv-version" \
        bash -c '[[ "$1" == *"UV_VERSION_FILE"* && "$1" == *"decode_d5_require_matching_uv"* && "$1" != *"uv self"* && "$1" != *"curl "* && "$1" != *"pip install"* ]]' \
        _ "${runtime_body}"
    t_check "D5 runtime install checks the uv version before uv sync" \
        bash -c 'version_line="$(printf "%s\n" "$1" | grep -nF "decode_d5_require_matching_uv" | head -n 1 | cut -d: -f1)"; sync_line="$(printf "%s\n" "$1" | grep -nF "uv sync --frozen" | head -n 1 | cut -d: -f1)"; [[ -n "${version_line}" && -n "${sync_line}" && "${version_line}" -lt "${sync_line}" ]]' \
        _ "${runtime_body}"
    t_check "scripts/config.sh points at .uv-version" \
        bash -c 'body="$(grep -v "^[[:space:]]*#" "$1")"; [[ "$body" == *"UV_VERSION_FILE"* && "$body" == *".uv-version"* ]]' \
        _ "${REPO_ROOT}/scripts/config.sh"

    load_kek_body="$(awk '/^def load_kek/,/^def load_d5_kek/' "${meter_key}")"
    t_check "production load_kek still defaults to APP_KEK_PATH" \
        t_contains "${load_kek_body}" "def load_kek(path=APP_KEK_PATH):"
    t_check "D5 still loads the KEK only through load_d5_kek" \
        bash -c 'grep -q "load_d5_kek" "$1" && ! grep -q "APP_KEK_PATH" "$1" && ! grep -Eq "(^|[^_])load_kek\\(" "$1"' \
        _ "${d5_py}"
}

run_static_tests() {
    print_header "Static checks"
    static_test_syntax
    static_test_headers
    static_test_forbidden
    static_test_repository
    static_test_env_example
    static_test_tool_packages
    static_test_backup_init
    static_test_provision_password
    static_test_decode_d5_password
    static_test_decode_d5_runtime
    static_test_collector_deploy
}
