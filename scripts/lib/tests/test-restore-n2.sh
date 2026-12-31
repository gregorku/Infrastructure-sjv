#!/usr/bin/env bash
# Offline checks for the one-shot N2 restore test. These tests do not start
# Docker and do not restore a database.
# shellcheck disable=SC2016
# Child scripts below are single-quoted so this process does not expand them.

run_restore_n2_tests() {
    local script="${REPO_ROOT}/scripts/restore-test.sh"
    local docker_sh="${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    local lib="${REPO_ROOT}/scripts/lib/restore/n2.sh"
    local fixture="" repo="" archive_id="" wal_path="" root=""
    local body=""

    print_header "N2 restore test"

    t_check "restore-test.sh is a one-shot N2 test, not a production restore" \
        bash -c 'grep -q "One-shot N2 restore test" "$1" && ! grep -q -- "--replace-data" "$1" && ! grep -Eq "(^|[[:space:]])(expire|forget|prune)([[:space:]]|$)" "$1"' _ "${script}"
    t_check "restore-test.sh pins the approved backup label and WAL range" \
        bash -c 'grep -q "20261220-120257F" "$1" && grep -q "00000001000000000000001A" "$1" && grep -q "00000001000000000000001B" "$1"' _ "${lib}"
    t_check "restore-test.sh does not invoke docker directly" \
        bash -c '! grep -Eq "^[[:space:]]*docker([[:space:]]|$)" "$1"' _ "${script}"
    t_check "restore-test.sh keeps the live PGDATA and repository out of the work root" \
        bash -c 'grep -q "n2_work_root_safe" "$1" && grep -q "POSTGRES_DIR" "$1" && grep -q "BACKUP_LOCAL_DIR}/pgbackrest" "$1"' _ "${script}"
    t_check "N2 docker helpers mount the repository read-only and never the live PGDATA" \
        bash -c 'grep -q "/backup/pgbackrest:ro" "$1" && ! grep -q "POSTGRES_DIR}:/var/lib/postgresql" "$1" && grep -q "archive_mode=off" "$1" && grep -q -- "--type=immediate" "$1" && grep -q -- "--set=20261220-120257F" "$1"' _ "${docker_sh}"
    t_check "postgresql stays off the general container allow-list" \
        bash -c 'awk "/^docker_require_service\\(\\)/,/^}/" "$1" | grep -q "sjv-traefik|sjv-crowdsec|sjv-backup" && ! awk "/^docker_require_service\\(\\)/,/^}/" "$1" | grep -q "sjv-postgresql"' _ "${docker_sh}"

    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${script}" --help
    t_check "restore-test.sh help exits 0" test "${T_RC}" -eq 0
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${script}" --bogus
    t_check "restore-test.sh rejects an unknown option" \
        bash -c '[[ "$1" -ne 0 ]] && [[ "$2" == *"Unknown option"* ]]' _ "${T_RC}" "${T_OUT}"

    t_check "a valid N2 run id is accepted" n2_run_id_valid "20261220T120257Z-42"
    if n2_run_id_valid "../x"; then
        t_fail "an unsafe N2 run id is refused"
    else
        t_pass "an unsafe N2 run id is refused"
    fi
    t_check "restore container name stays on the run id" \
        test "$(n2_container_name restore "20261220T120257Z-42")" = "sjv-n2-restore-20261220T120257Z-42"
    t_check "dump container name stays on the run id" \
        test "$(n2_container_name dump "20261220T120257Z-42")" = "sjv-n2-dump-20261220T120257Z-42"
    if n2_container_name_valid "sjv-postgresql" "20261220T120257Z-42"; then
        t_fail "a foreign container name is refused"
    else
        t_pass "a foreign container name is refused"
    fi

    root="$(n2_work_root "20261220T120257Z-42")"
    t_check "the work root uses the project prefix under /tmp" \
        test "${root}" = "/tmp/sjv-n2-restore-20261220T120257Z-42"
    if n2_work_root_safe "${root}" "20261220T120257Z-42" "${root}" /docker-zaloha/backups/infrastructure-sjv/pgbackrest; then
        t_fail "the work root cannot be the live PGDATA"
    else
        t_pass "the work root cannot be the live PGDATA"
    fi
    if n2_work_root_safe "/docker-data/tmp/sjv-n2-restore-20261220T120257Z-42" "20261220T120257Z-42" \
        /docker-data/infrastructure-sjv/postgresql /docker-zaloha/backups/infrastructure-sjv/pgbackrest; then
        t_fail "the work root cannot sit under /docker-data"
    else
        t_pass "the work root cannot sit under /docker-data"
    fi
    if n2_work_root_safe "/docker-zaloha/tmp/sjv-n2-restore-20261220T120257Z-42" "20261220T120257Z-42" \
        /docker-data/infrastructure-sjv/postgresql /docker-zaloha/backups/infrastructure-sjv/pgbackrest; then
        t_fail "the work root cannot sit under /docker-zaloha"
    else
        t_pass "the work root cannot sit under /docker-zaloha"
    fi
    t_check "the approved /tmp work root is accepted" \
        n2_work_root_safe "${root}" "20261220T120257Z-42" \
            /docker-data/infrastructure-sjv/postgresql \
            /docker-zaloha/backups/infrastructure-sjv/pgbackrest

    fixture="${T_RUN_DIR}/n2-fixture"
    repo="${fixture}/pgbackrest"
    mkdir -p "${repo}/archive/sjv/19-1/0000000100000000" \
        "${repo}/backup/sjv/20261220-120257F" \
        "${fixture}/preparations"
    printf '%s\n' '[db]' 'db-id=1' 'db-version="19"' 'db-system-id=1' \
        > "${repo}/archive/sjv/archive.info"
    printf '%s\n' \
        'backup-label="20261220-120257F"' \
        'backup-type="full"' \
        'backup-archive-start="00000001000000000000001A"' \
        'backup-archive-stop="00000001000000000000001B"' \
        > "${repo}/backup/sjv/20261220-120257F/backup.manifest"
    printf 'wal\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.gz"
    printf 'wal\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001B-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.gz"
    printf '%s\n' '{"status":"ready","dump_file":"sjv-20261220T120257Z.dump"}' \
        > "${fixture}/preparations/manifest.json"

    archive_id="$(n2_archive_id "${repo}/archive/sjv/archive.info")"
    t_check "archive identity resolves to 19-1" test "${archive_id}" = "19-1"
    t_check "manifest label matches the approved backup" \
        test "$(n2_ini_field "${repo}/backup/sjv/20261220-120257F/backup.manifest" backup-label)" = "20261220-120257F"
    t_check "manifest WAL start matches the approved range" \
        test "$(n2_ini_field "${repo}/backup/sjv/20261220-120257F/backup.manifest" backup-archive-start)" = "00000001000000000000001A"
    wal_path="$(n2_wal_object "${repo}" "19-1" "00000001000000000000001A")"
    t_check "the start WAL segment is found once" test -f "${wal_path}"
    t_check "the stop WAL segment is found once" \
        n2_wal_object "${repo}" "19-1" "00000001000000000000001B"
    printf 'history\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001A.00000028.backup"
    wal_path="$(n2_wal_object "${repo}" "19-1" "00000001000000000000001A")"
    t_check "a backup history file is not counted as the WAL object" \
        test "${wal_path}" = "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.gz"
    if n2_wal_object "${repo}" "19-1" "00000001000000000000001C" >/dev/null; then
        t_fail "a missing WAL segment is refused"
    else
        t_pass "a missing WAL segment is refused"
    fi
    printf 'wal\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-cccccccccccccccccccccccccccccccccccccccc.gz"
    if n2_wal_object "${repo}" "19-1" "00000001000000000000001A" >/dev/null; then
        t_fail "an ambiguous WAL segment is refused"
    else
        t_pass "an ambiguous WAL segment is refused"
    fi

    local wal_cases="${fixture}/wal-cases"
    mkdir -p "${wal_cases}/archive/sjv/19-1/0000000100000000" \
        "${wal_cases}/archive/sjv/19-2/0000000100000000"
    printf 'wal\n' > "${wal_cases}/archive/sjv/19-2/0000000100000000/00000001000000000000001A-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.gz"
    if n2_wal_object "${wal_cases}" "19-1" "00000001000000000000001A" >/dev/null; then
        t_fail "a WAL object under another archive id is refused"
    else
        t_pass "a WAL object under another archive id is refused"
    fi
    printf 'wal\n' > "${wal_cases}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-short.gz"
    if n2_wal_object "${wal_cases}" "19-1" "00000001000000000000001A" >/dev/null; then
        t_fail "a WAL name with an invalid SHA1 suffix is refused"
    else
        t_pass "a WAL name with an invalid SHA1 suffix is refused"
    fi
    rm -f -- "${wal_cases}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-short.gz"
    printf 'wal\n' > "${wal_cases}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA.gz"
    if n2_wal_object "${wal_cases}" "19-1" "00000001000000000000001A" >/dev/null; then
        t_fail "a WAL name with a non-lowercase SHA1 suffix is refused"
    else
        t_pass "a WAL name with a non-lowercase SHA1 suffix is refused"
    fi
    rm -f -- "${wal_cases}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA.gz"
    local wal_target="${wal_cases}/archive/sjv/19-2/0000000100000000/00000001000000000000001A-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.gz"
    local wal_link="${wal_cases}/archive/sjv/19-1/0000000100000000/00000001000000000000001A-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.gz"
    printf 'wal\n' > "${wal_target}"
    t_check "the symlink target is a regular WAL file" \
        bash -c '[[ -f "$1" && ! -L "$1" ]]' _ "${wal_target}"
    ln -s "${wal_target}" "${wal_link}"
    t_check "the archive 19-1 WAL symlink points at the 19-2 target" \
        bash -c '[[ -L "$1" && "$(readlink -- "$1")" == "$2" ]]' _ "${wal_link}" "${wal_target}"
    if n2_wal_object "${wal_cases}" "19-1" "00000001000000000000001A" >/dev/null; then
        t_fail "a WAL symlink is refused"
    else
        t_pass "a WAL symlink is refused"
    fi
    t_check "the current preparation status is readable" \
        test "$(n2_json_string_field "${fixture}/preparations/manifest.json" status)" = "ready"
    t_check "the current preparation dump name is readable" \
        test "$(n2_json_string_field "${fixture}/preparations/manifest.json" dump_file)" = "sjv-20261220T120257Z.dump"

    body="$(n2_table_count_sql)"
    t_check "the table-count query excludes catalog schemas" \
        bash -c '[[ "$1" == *"pg_catalog"* && "$1" == *"relkind IN ('"'"'r'"'"', '"'"'p'"'"')"* ]]' _ "${body}"
    local before="" after=""
    before="$(n2_repo_listing "${repo}")"
    touch -d '2020-01-01 00:00:00' "${repo}/archive/sjv"
    printf 'wal\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001C-dddddddddddddddddddddddddddddddddddddddd.gz"
    after="$(n2_repo_listing "${repo}")"
    t_check "directory mtime changes and a new archive WAL do not fail the repository check" \
        n2_repo_preexisting_unchanged "${before}" "${after}"
    printf 'changed\n' > "${repo}/archive/sjv/archive.info"
    after="$(n2_repo_listing "${repo}")"
    if n2_repo_preexisting_unchanged "${before}" "${after}"; then
        t_fail "a changed pre-existing repository file is refused"
    else
        t_pass "a changed pre-existing repository file is refused"
    fi
    t_check "cleanup removes the work directory only after verified container removal" \
        bash -c 'grep -q "containers_removed" "$1" && grep -q "N2_RESTORE_CREATED" "$1" && grep -q "N2_DUMP_CREATED" "$1" && grep -q "container removal was not verified" "$1"' _ "${script}"

    if ! declare -F docker_n2_replay_resume >/dev/null; then
        # shellcheck source=scripts/lib/deploy/docker.sh
        source "${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    fi
    t_check "resume is allowed only after recovery is in progress and paused" \
        n2_recovery_resume_gate "t" "paused"
    local gate=0
    n2_recovery_resume_gate "t" "not paused" || gate=$?
    t_check "an unfinished pause request keeps waiting" test "${gate}" -eq 1
    gate=0
    n2_recovery_resume_gate "t" "pause requested" || gate=$?
    t_check "a requested pause that is not yet active keeps waiting" test "${gate}" -eq 1
    gate=0
    n2_recovery_resume_gate "f" "paused" || gate=$?
    t_check "finished recovery before resume is an unexpected state" test "${gate}" -eq 2
    gate=0
    n2_recovery_resume_gate "t" "unknown" || gate=$?
    t_check "an unknown pause state is an unexpected recovery state" test "${gate}" -eq 2
    gate=0
    n2_recovery_resume_gate "" "" || gate=$?
    t_check "an empty recovery state is an unexpected recovery state" test "${gate}" -eq 2
    t_check "recovery completion requires pg_is_in_recovery() = false" \
        n2_recovery_finished "f"
    if n2_recovery_finished "t"; then
        t_fail "recovery still in progress is not complete"
    else
        t_pass "recovery still in progress is not complete"
    fi
    t_check "physical restore resumes paused recovery before waiting for completion" \
        bash -c '
            body="$(awk "/^n2_run_physical\\(\\)/,/^}/" "$1")"
            ready="$(printf "%s\n" "$body" | grep -n "n2_wait_ready" | head -n 1 | cut -d: -f1)"
            resume="$(printf "%s\n" "$body" | grep -n "n2_resume_restore_recovery" | head -n 1 | cut -d: -f1)"
            done_wait="$(printf "%s\n" "$body" | grep -n "n2_wait_recovery_done" | head -n 1 | cut -d: -f1)"
            [[ -n "$ready" && -n "$resume" && -n "$done_wait" && "$ready" -lt "$resume" && "$resume" -lt "$done_wait" ]]
        ' _ "${script}"
    t_check "resume runs only after the restore cluster is verified paused in recovery" \
        bash -c '
            body="$(awk "/^n2_resume_restore_recovery\\(\\)/,/^}/" "$1")"
            pause="$(printf "%s\n" "$body" | grep -n "n2_wait_recovery_paused" | head -n 1 | cut -d: -f1)"
            resume="$(printf "%s\n" "$body" | grep -n "docker_n2_replay_resume" | head -n 1 | cut -d: -f1)"
            [[ -n "$pause" && -n "$resume" && "$pause" -lt "$resume" ]]
        ' _ "${script}"
    t_check "the dump restore path does not resume WAL replay" \
        bash -c '! awk "/^n2_run_dump\\(\\)/,/^}/" "$1" | grep -Eq "n2_resume_restore_recovery|docker_n2_replay_resume|pg_wal_replay_resume|pg_promote"' _ "${script}"
    t_check "the harness does not call pg_promote" \
        bash -c '! grep -q "pg_promote" "$1" && ! grep -q "pg_promote" "$2"' _ "${script}" "${docker_sh}"
    t_check "live SQL stays on read queries and never resumes WAL replay" \
        bash -c '
            sql="$(awk "/^docker_n2_sql\\(\\)/,/^}/" "$1")"
            [[ "$sql" == *"SELECT pg_is_in_recovery()"* ]]
            [[ "$sql" != *"pg_wal_replay_resume"* && "$sql" != *"pg_promote"* ]]
            grep -q "docker_n2_sql live" "$2"
            ! grep -q "docker_n2_replay_resume .*live" "$2"
            ! grep -q "POSTGRES_CONTAINER" <(awk "/^docker_n2_replay_resume\\(\\)/,/^}/" "$1")
        ' _ "${docker_sh}" "${script}"

    local resume_log="${T_RUN_DIR}/n2-resume.log"
    local saved_run_id="${N2_RUN_ID-}"
    local saved_user="${RUNTIME_ENV[PG_BOOTSTRAP_USER]-}"
    local saved_db="${RUNTIME_ENV[PG_DB]-}"
    : > "${resume_log}"
    # shellcheck disable=SC2317,SC2329 # docker_n2_* helpers invoke this stub by name
    docker() {
        printf '%s\n' "$*" >> "${resume_log}"
    }
    N2_RUN_ID="20261220T120257Z-42"
    RUNTIME_ENV[PG_BOOTSTRAP_USER]="sjv_bootstrap"
    RUNTIME_ENV[PG_DB]="sjv"
    t_expect_ok "resume runs only in the N2 restore container" \
        docker_n2_replay_resume "sjv-n2-restore-20261220T120257Z-42" "55432"
    t_check "resume SQL targets the restore container and pg_wal_replay_resume()" \
        bash -c 'grep -q "exec -u postgres -e LC_ALL=C sjv-n2-restore-20261220T120257Z-42 psql " "$1" && grep -q "SELECT pg_wal_replay_resume()" "$1" && ! grep -q "sjv-postgresql" "$1" && ! grep -q "sjv-n2-dump-" "$1"' _ "${resume_log}"
    : > "${resume_log}"
    t_expect_fail "resume refuses the live PostgreSQL container" "WAL replay control is allowed only in the restore container." \
        docker_n2_replay_resume "sjv-postgresql" "55432"
    t_expect_fail "resume refuses the dump container" "WAL replay control is allowed only in the restore container." \
        docker_n2_replay_resume "sjv-n2-dump-20261220T120257Z-42" "5432"
    t_expect_fail "resume refuses a restore container on the wrong port" "Refusing restore SQL port." \
        docker_n2_replay_resume "sjv-n2-restore-20261220T120257Z-42" "5432"
    t_expect_fail "pause inspection refuses the live PostgreSQL container" "WAL replay control is allowed only in the restore container." \
        docker_n2_restore_pause_state "sjv-postgresql" "5432"
    t_check "refused resume and pause checks never invoke docker" \
        test ! -s "${resume_log}"

    local amcheck_log="${T_RUN_DIR}/n2-amcheck.log"
    local amcheck_out="" amcheck_rc=0
    local amcheck_client="yes" amcheck_install="ok" amcheck_run="ok"
    : > "${amcheck_log}"
    # shellcheck disable=SC2317,SC2329 # docker_n2_amcheck invokes this stub by name
    docker() {
        printf '%s\n' "$*" >> "${amcheck_log}"
        case "$*" in
            *"command -v pg_amcheck"*)
                [[ "${amcheck_client}" == "yes" ]]
                ;;
            *"CREATE EXTENSION IF NOT EXISTS amcheck;"*)
                [[ "${amcheck_install}" == "ok" ]]
                ;;
            *"pg_amcheck -d "*)
                [[ "${amcheck_run}" == "ok" ]]
                ;;
            *)
                return 0
                ;;
        esac
    }
    t_expect_ok "amcheck runs only in the N2 restore container" \
        docker_n2_amcheck "sjv-n2-restore-20261220T120257Z-42" "55432"
    t_check "amcheck installs the extension before pg_amcheck on the restore port" \
        bash -c '
            install="$(grep -n "CREATE EXTENSION IF NOT EXISTS amcheck;" "$1" | head -n 1 | cut -d: -f1)"
            check="$(grep -n "pg_amcheck -d sjv -U sjv_bootstrap -p 55432" "$1" | head -n 1 | cut -d: -f1)"
            grep -q "exec -u postgres -e LC_ALL=C sjv-n2-restore-20261220T120257Z-42 " "$1"
            grep -q "psql -d sjv -U sjv_bootstrap -p 55432 " "$1"
            [[ -n "$install" && -n "$check" && "$install" -lt "$check" ]]
            ! grep -q "sjv-postgresql" "$1"
            ! grep -q "sjv-n2-dump-" "$1"
        ' _ "${amcheck_log}"
    : > "${amcheck_log}"
    t_expect_fail "amcheck refuses the live PostgreSQL container" "amcheck is allowed only in the restore container." \
        docker_n2_amcheck "sjv-postgresql" "55432"
    t_expect_fail "amcheck refuses the dump container" "amcheck is allowed only in the restore container." \
        docker_n2_amcheck "sjv-n2-dump-20261220T120257Z-42" "5432"
    t_expect_fail "amcheck refuses a restore container on the wrong port" "Refusing restore SQL port." \
        docker_n2_amcheck "sjv-n2-restore-20261220T120257Z-42" "5432"
    t_check "refused amcheck calls never invoke docker or SQL" \
        test ! -s "${amcheck_log}"
    amcheck_install="fail"
    : > "${amcheck_log}"
    t_expect_fail "a CREATE EXTENSION failure stops amcheck" "CREATE EXTENSION amcheck failed in the restore container." \
        docker_n2_amcheck "sjv-n2-restore-20261220T120257Z-42" "55432"
    t_check "a CREATE EXTENSION failure never starts pg_amcheck" \
        bash -c 'grep -q "CREATE EXTENSION IF NOT EXISTS amcheck;" "$1" && ! grep -q "pg_amcheck -d " "$1"' _ "${amcheck_log}"
    amcheck_install="ok"
    amcheck_run="fail"
    : > "${amcheck_log}"
    amcheck_rc=0
    amcheck_out="$(docker_n2_amcheck "sjv-n2-restore-20261220T120257Z-42" "55432" 2>/dev/null)" || amcheck_rc=$?
    t_check "a pg_amcheck failure is not reported as ok" \
        bash -c '[[ "$1" -ne 0 && "$2" != "ok" && "$2" != "unavailable" ]]' _ "${amcheck_rc}" "${amcheck_out}"
    amcheck_run="ok"
    amcheck_client="no"
    : > "${amcheck_log}"
    t_expect_ok "a missing pg_amcheck client stays unavailable" \
        docker_n2_amcheck "sjv-n2-restore-20261220T120257Z-42" "55432"
    t_run docker_n2_amcheck "sjv-n2-restore-20261220T120257Z-42" "55432"
    t_check "unavailable amcheck is distinct from a successful check" \
        bash -c '[[ "$1" -eq 0 && "$2" == "unavailable" ]] && ! grep -q "CREATE EXTENSION" "$3" && ! grep -q "pg_amcheck -d " "$3"' \
        _ "${T_RC}" "${T_OUT}" "${amcheck_log}"
    unset -f docker || true
    if [[ -n "${saved_run_id}" ]]; then
        N2_RUN_ID="${saved_run_id}"
    else
        N2_RUN_ID=""
    fi
    if [[ -n "${saved_user}" ]]; then
        RUNTIME_ENV[PG_BOOTSTRAP_USER]="${saved_user}"
    else
        unset 'RUNTIME_ENV[PG_BOOTSTRAP_USER]'
    fi
    if [[ -n "${saved_db}" ]]; then
        RUNTIME_ENV[PG_DB]="${saved_db}"
    else
        unset 'RUNTIME_ENV[PG_DB]'
    fi

    if [[ -d "${TEST_TMP_ROOT}" ]]; then
        mkdir -p "${TEST_TMP_ROOT}/n2mode/base"
        t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${TEST_TMP_ROOT}/n2mode/base" "${script}"
        t_check "restore-test.sh refuses test mode" \
            bash -c '[[ "$1" -ne 0 ]] && [[ "$2" == *"cannot run in test mode"* ]]' _ "${T_RC}" "${T_OUT}"
        find "${TEST_TMP_ROOT}/n2mode" -depth -delete
    fi
}
