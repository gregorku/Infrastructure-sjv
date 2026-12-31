#!/usr/bin/env bash
# Offline checks for the one-shot N4 snapshot restore test. These tests do not
# start Docker, Restic or a database restore.
# shellcheck disable=SC2016
# Child scripts below are single-quoted so this process does not expand them.

n4_test_write_wal() {
    local dir="$1" wal="$2" payload="$3" hash=""
    mkdir -p "${dir}"
    hash="$(printf '%s' "${payload}" | sha1sum)"
    hash="${hash%% *}"
    printf '%s' "${payload}" | gzip -c > "${dir}/${wal}-${hash}.gz"
}

run_restore_n4_tests() {
    local script="${REPO_ROOT}/scripts/restore-snapshot-test.sh"
    local docker_sh="${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    local lib="${REPO_ROOT}/scripts/lib/restore/n4.sh"
    local fixture="" repo="" target="" archive_id="" wal_path="" root=""
    local other_id="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    local run_id="20261220T120257Z-42"

    print_header "N4 snapshot restore test"

    t_check "restore-snapshot-test.sh is a one-shot N4 test, not a production restore" \
        bash -c 'grep -q "One-shot N4 restore test" "$1" && ! grep -q -- "--replace-data" "$1" && ! grep -Eq "(^|[[:space:]])(expire|forget|prune|unlock)([[:space:]]|$)" "$1"' _ "${script}"
    t_check "N4 pins the approved snapshot, backup, dump, preparation and WAL range" \
        bash -c 'grep -q "b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015" "$1" && grep -q "20261220-120257F" "$1" && grep -q "sjv-20261220T110304Z.dump" "$1" && grep -q "20261220T110257Z-245384-30859" "$1" && grep -q "00000001000000000000001A" "$1" && grep -q "00000001000000000000001B" "$1"' _ "${lib}"
    t_check "restic snapshots lists the repository without a snapshot id argument" \
        bash -c 'body="$(awk "/^docker_n4_restic\\(\\)/,/^}/" "$1")"; snap="$(printf "%s\n" "$body" | grep "snapshots --json")"; [[ "$snap" == *"snapshots --json > /out/snapshots.json"* ]] && [[ "$snap" != *N4_SNAPSHOT_ID* ]] && [[ "$body" == *"restore"* ]] && [[ "$body" == *"N4_SNAPSHOT_ID"* ]] && [[ "$body" == *"--target /restore"* ]]' _ "${docker_sh}"
    t_check "restore-snapshot-test.sh does not invoke docker or restic directly" \
        bash -c '! grep -Eq "^[[:space:]]*(docker|restic)([[:space:]]|$)" "$1"' _ "${script}"
    t_check "N4 docker helpers mount the restored repository read-only and never the live repository" \
        bash -c 'grep -q "/backup/pgbackrest:ro" "$1" && grep -q "n4_source_repo_allowed" "$1" && ! grep -q "BACKUP_LOCAL_DIR}/pgbackrest}:/backup/pgbackrest" "$1" && grep -q "archive_mode=off" "$1" && grep -q -- "--type=immediate" "$1" && grep -q -- "--set=20261220-120257F" "$1"' _ "${docker_sh}"
    t_check "N4 restic helper uses the backup image on sjv-egress and only snapshots or restore" \
        bash -c 'body="$(awk "/^docker_n4_restic\\(\\)/,/^}/" "$1")"; [[ "$body" == *"infrastructure-sjv/sjv-backup:0.19.1"* || "$body" == *"N4_BACKUP_IMAGE"* ]] && [[ "$body" == *"NETWORK_EGRESS"* ]] && [[ "$body" == *"snapshots --json"* ]] && [[ "$body" == *"restore"* ]] && [[ "$body" != *"forget"* ]] && [[ "$body" != *"prune"* ]] && [[ "$body" != *"--insecure-tls"* ]]' _ "${docker_sh}"
    t_check "postgresql stays off the general container allow-list" \
        bash -c 'awk "/^docker_require_service\\(\\)/,/^}/" "$1" | grep -q "sjv-traefik|sjv-crowdsec|sjv-backup" && ! awk "/^docker_require_service\\(\\)/,/^}/" "$1" | grep -q "sjv-postgresql"' _ "${docker_sh}"

    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${script}" --help
    t_check "restore-snapshot-test.sh help exits 0" test "${T_RC}" -eq 0
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${script}" --bogus
    t_check "restore-snapshot-test.sh rejects an unknown option" \
        bash -c '[[ "$1" -ne 0 ]] && [[ "$2" == *"Unknown option"* ]]' _ "${T_RC}" "${T_OUT}"

    t_check "the pinned snapshot id is accepted" n4_snapshot_id_allowed "${N4_SNAPSHOT_ID}"
    if n4_snapshot_id_allowed "${other_id}"; then
        t_fail "another snapshot id is refused"
    else
        t_pass "another snapshot id is refused"
    fi
    if n4_snapshot_id_allowed "6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951"; then
        t_fail "the older partial snapshot id is refused"
    else
        t_pass "the older partial snapshot id is refused"
    fi

    fixture="${T_RUN_DIR}/n4-fixture"
    mkdir -p "${fixture}"
    printf '%s\n' '[]' > "${fixture}/missing.json"
    if n4_snapshot_json_matches "${fixture}/missing.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "a missing snapshot is refused"
    else
        t_pass "a missing snapshot is refused"
    fi
    printf '%s\n' "[{\"id\":\"${other_id}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/other.json"
    if n4_snapshot_json_matches "${fixture}/other.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "another snapshot is refused"
    else
        t_pass "another snapshot is refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"wal\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/wrong-tag.json"
    if n4_snapshot_json_matches "${fixture}/wrong-tag.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "the pinned id with a wrong tag is refused"
    else
        t_pass "the pinned id with a wrong tag is refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest/archive\"]}]" \
        > "${fixture}/wrong-paths.json"
    if n4_snapshot_json_matches "${fixture}/wrong-paths.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "the pinned id and tag with wrong paths are refused"
    else
        t_pass "the pinned id and tag with wrong paths are refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"wal\"],\"paths\":[\"/backup/pgbackrest/archive\"]},{\"id\":\"${other_id}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/split.json"
    if n4_snapshot_json_matches "${fixture}/split.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "snapshot values split across records are refused"
    else
        t_pass "snapshot values split across records are refused"
    fi
    printf '%s\n' "[{\"id\":\"${other_id}\",\"tags\":[\"wal\"],\"paths\":[\"/backup/pgbackrest/archive\"]},{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\",\"sjv-daily-prep-${N4_PREPARATION_ID}\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/snapshots.json"
    t_check "the pinned daily snapshot record is accepted" \
        n4_snapshot_json_matches "${fixture}/snapshots.json" "${N4_SNAPSHOT_ID}"
    cat > "${fixture}/pretty.json" <<EOF
[
  {
    "time": "2026-12-20T11:02:57.123456789Z",
    "tree": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "paths": [
      "/backup/pgbackrest",
      "/backup/preparations/${N4_PREPARATION_ID}"
    ],
    "hostname": "sjv",
    "username": "root",
    "uid": 0,
    "gid": 0,
    "tags": [
      "daily",
      "sjv-daily-prep-${N4_PREPARATION_ID}"
    ],
    "short_id": "b482eacc",
    "id": "${N4_SNAPSHOT_ID}"
  }
]
EOF
    t_check "a pretty restic 0.19.1 snapshot listing is accepted" \
        n4_snapshot_json_matches "${fixture}/pretty.json" "${N4_SNAPSHOT_ID}"
    printf '%s\n' "[{\"id\":\"${other_id}\",\"tags\":[\"wal\"],\"paths\":[\"/backup/pgbackrest/archive\"],\"note\":{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}}]" \
        > "${fixture}/nested.json"
    if n4_snapshot_json_matches "${fixture}/nested.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "values from a nested object are refused"
    else
        t_pass "values from a nested object are refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]},{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/duplicate.json"
    if n4_snapshot_json_matches "${fixture}/duplicate.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "a duplicate pinned snapshot id is refused"
    else
        t_pass "a duplicate pinned snapshot id is refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"]" \
        > "${fixture}/truncated.json"
    if n4_snapshot_json_matches "${fixture}/truncated.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "truncated snapshot JSON is refused"
    else
        t_pass "truncated snapshot JSON is refused"
    fi
    printf '%s\n' '[{"id":"'"${N4_SNAPSHOT_ID}"'","tags":["daily"],"paths":["/backup/pgbackrest"]}] trailing' \
        > "${fixture}/trailing.json"
    if n4_snapshot_records "${fixture}/trailing.json" >/dev/null; then
        t_fail "snapshot JSON with trailing data is refused"
    else
        t_pass "snapshot JSON with trailing data is refused"
    fi
    n4_test_refuse_records() {
        local name="$1"
        if n4_snapshot_records "${fixture}/${name}" >/dev/null; then
            t_fail "${name} is refused"
        else
            t_pass "${name} is refused"
        fi
    }
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"],\"hostname\":\"sjv\\u12\"}]" \
        > "${fixture}/bad-u-short.json"
    n4_test_refuse_records "bad-u-short.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv\\u12G4\"}]" \
        > "${fixture}/bad-u-hex.json"
    n4_test_refuse_records "bad-u-hex.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv\\u\"}]" \
        > "${fixture}/bad-u-empty.json"
    n4_test_refuse_records "bad-u-empty.json"
    printf '%s' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv" \
        > "${fixture}/control-char.json"
    printf '\001' >> "${fixture}/control-char.json"
    printf '%s\n' "\"}]" >> "${fixture}/control-char.json"
    n4_test_refuse_records "control-char.json"
    printf '%s' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv" \
        > "${fixture}/control-tab.json"
    printf '\t' >> "${fixture}/control-tab.json"
    printf '%s\n' "\"}]" >> "${fixture}/control-tab.json"
    n4_test_refuse_records "control-tab.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":01}]" \
        > "${fixture}/number-leading-zero.json"
    n4_test_refuse_records "number-leading-zero.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":00}]" \
        > "${fixture}/number-double-zero.json"
    n4_test_refuse_records "number-double-zero.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":-01}]" \
        > "${fixture}/number-neg-leading-zero.json"
    n4_test_refuse_records "number-neg-leading-zero.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":1.}]" \
        > "${fixture}/number-trailing-dot.json"
    n4_test_refuse_records "number-trailing-dot.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":.5}]" \
        > "${fixture}/number-leading-dot.json"
    n4_test_refuse_records "number-leading-dot.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":+1}]" \
        > "${fixture}/number-plus.json"
    n4_test_refuse_records "number-plus.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":1e}]" \
        > "${fixture}/number-empty-exp.json"
    n4_test_refuse_records "number-empty-exp.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv\\x41\"}]" \
        > "${fixture}/bad-escape-x.json"
    n4_test_refuse_records "bad-escape-x.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv\\a\"}]" \
        > "${fixture}/bad-escape-a.json"
    n4_test_refuse_records "bad-escape-a.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv\\'\"}]" \
        > "${fixture}/bad-escape-quote.json"
    n4_test_refuse_records "bad-escape-quote.json"
    printf '%s\n' '[' > "${fixture}/incomplete-array.json"
    n4_test_refuse_records "incomplete-array.json"
    printf '%s\n' '[{' > "${fixture}/incomplete-object.json"
    n4_test_refuse_records "incomplete-object.json"
    printf '%s\n' "[{\"id\":" > "${fixture}/incomplete-value.json"
    n4_test_refuse_records "incomplete-value.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"" > "${fixture}/incomplete-nested.json"
    n4_test_refuse_records "incomplete-nested.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"hostname\":\"sjv\\u0041\"}]" \
        > "${fixture}/valid-u.json"
    t_check "a complete four-digit unicode escape is accepted" \
        n4_snapshot_records "${fixture}/valid-u.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\"],\"uid\":0,\"gid\":10,\"ratio\":1.5,\"exp\":1e2}]" \
        > "${fixture}/valid-numbers.json"
    t_check "valid JSON numbers are accepted" \
        n4_snapshot_records "${fixture}/valid-numbers.json"
    printf '%s' '[' > "${fixture}/vt-outside.json"
    printf '\013' >> "${fixture}/vt-outside.json"
    printf '%s\n' "{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        >> "${fixture}/vt-outside.json"
    n4_test_refuse_records "vt-outside.json"
    printf '%s' '[' > "${fixture}/ff-outside.json"
    printf '\014' >> "${fixture}/ff-outside.json"
    printf '%s\n' "{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        >> "${fixture}/ff-outside.json"
    n4_test_refuse_records "ff-outside.json"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"note,with,comma\",\"daily\",\"tab\\titem\"],\"paths\":[\"/other,path\",\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/comma-in-other-item.json"
    t_check "a comma or tab inside another tag or path item is accepted" \
        n4_snapshot_json_matches "${fixture}/comma-in-other-item.json" "${N4_SNAPSHOT_ID}"
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily,extra\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/daily-joined.json"
    if n4_snapshot_json_matches "${fixture}/daily-joined.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "a tag that only contains daily as a prefix is refused"
    else
        t_pass "a tag that only contains daily as a prefix is refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"daily\"],\"paths\":[\"/backup/pgbackrest,extra\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/path-joined.json"
    if n4_snapshot_json_matches "${fixture}/path-joined.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "a path that only contains the pinned repository path as a prefix is refused"
    else
        t_pass "a path that only contains the pinned repository path as a prefix is refused"
    fi
    printf '%s\n' "[{\"id\":\"${N4_SNAPSHOT_ID}\",\"tags\":[\"wal\",\"note,with,comma\"],\"paths\":[\"/backup/pgbackrest\",\"/backup/preparations/${N4_PREPARATION_ID}\"]}]" \
        > "${fixture}/comma-without-daily.json"
    if n4_snapshot_json_matches "${fixture}/comma-without-daily.json" "${N4_SNAPSHOT_ID}"; then
        t_fail "a comma in another tag does not replace the daily tag"
    else
        t_pass "a comma in another tag does not replace the daily tag"
    fi

    t_check "a valid N4 run id is accepted" n4_run_id_valid "${run_id}"
    t_check "restic container name stays on the run id" \
        test "$(n4_container_name restic "${run_id}")" = "sjv-n4-restic-${run_id}"
    t_check "restore container name stays on the run id" \
        test "$(n4_container_name restore "${run_id}")" = "sjv-n4-restore-${run_id}"
    t_check "dump container name stays on the run id" \
        test "$(n4_container_name dump "${run_id}")" = "sjv-n4-dump-${run_id}"
    if n4_container_name_valid "sjv-postgresql" "${run_id}"; then
        t_fail "a foreign container name is refused"
    else
        t_pass "a foreign container name is refused"
    fi

    root="$(n4_work_root "${run_id}")"
    t_check "the work root uses the N4 prefix under /tmp" \
        test "${root}" = "/tmp/sjv-n4-restore-${run_id}"
    if n4_work_root_safe "${root}" "${run_id}" "${root}" /docker-zaloha/backups/infrastructure-sjv/pgbackrest; then
        t_fail "the work root cannot be the live PGDATA"
    else
        t_pass "the work root cannot be the live PGDATA"
    fi
    t_check "the approved /tmp work root is accepted" \
        n4_work_root_safe "${root}" "${run_id}" \
            /docker-data/infrastructure-sjv/postgresql \
            /docker-zaloha/backups/infrastructure-sjv/pgbackrest
    if n4_source_repo_allowed "/docker-zaloha/backups/infrastructure-sjv/pgbackrest" "${run_id}" \
        /docker-zaloha/backups/infrastructure-sjv/pgbackrest; then
        t_fail "the live repository is refused as an N4 restore source"
    else
        t_pass "the live repository is refused as an N4 restore source"
    fi
    t_check "the restored snapshot repository is an allowed source" \
        n4_source_repo_allowed "/tmp/sjv-n4-restore-${run_id}/restore-target/backup/pgbackrest" \
            "${run_id}" /docker-zaloha/backups/infrastructure-sjv/pgbackrest

    repo="${fixture}/restore-target/backup/pgbackrest"
    target="${fixture}/restore-target"
    mkdir -p "${repo}/archive/sjv/19-1/0000000100000000" \
        "${repo}/backup/sjv/${N4_BACKUP_LABEL}" \
        "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps" \
        "${target}/backup/preparations/20261220T110300Z-1-2/dumps"
    printf '%s\n' '[db]' 'db-id=1' 'db-version="19"' > "${repo}/archive/sjv/archive.info"
    printf '%s\n' 'backup-label="20261220-120257F"' > "${repo}/backup/sjv/backup.info"
    cp -- "${repo}/backup/sjv/backup.info" "${repo}/backup/sjv/backup.info.copy"
    printf 'history\n' > "${repo}/backup/sjv/backup.history"
    printf '%s\n' \
        'backup-label="20261220-120257F"' \
        'backup-type="full"' \
        'backup-archive-start="00000001000000000000001A"' \
        'backup-archive-stop="00000001000000000000001B"' \
        > "${repo}/backup/sjv/${N4_BACKUP_LABEL}/backup.manifest"
    n4_test_write_wal "${repo}/archive/sjv/19-1/0000000100000000" "00000001000000000000001A" "wal-start"
    n4_test_write_wal "${repo}/archive/sjv/19-1/0000000100000000" "00000001000000000000001B" "wal-stop"
    printf 'PGDMPrest\n' > "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps/${N4_DUMP_FILE}"
    printf '%s\n' "{\"status\":\"ready\",\"dump_file\":\"${N4_DUMP_FILE}\"}" \
        > "${target}/backup/preparations/${N4_PREPARATION_ID}/backup-manifest.json"
    printf 'PGDMPother\n' > "${target}/backup/preparations/20261220T110300Z-1-2/dumps/${N4_DUMP_FILE}"
    printf '%s\n' "{\"status\":\"ready\",\"dump_file\":\"${N4_DUMP_FILE}\"}" \
        > "${target}/backup/preparations/20261220T110300Z-1-2/backup-manifest.json"

    archive_id="$(n4_archive_id "${repo}/archive/sjv/archive.info")"
    t_check "archive identity resolves to 19-1" test "${archive_id}" = "19-1"
    t_check "manifest label matches the approved backup" \
        test "$(n4_ini_field "${repo}/backup/sjv/${N4_BACKUP_LABEL}/backup.manifest" backup-label)" = "${N4_BACKUP_LABEL}"
    wal_path="$(n4_wal_object "${repo}" "19-1" "00000001000000000000001A")"
    t_check "the start WAL segment is found once" test -f "${wal_path}"
    t_check "the stop WAL segment is found once" \
        n4_wal_object "${repo}" "19-1" "00000001000000000000001B"
    printf 'history\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001A.00000028.backup"
    wal_path="$(n4_wal_object "${repo}" "19-1" "00000001000000000000001A")"
    t_check "a backup history file is not counted as the WAL object" \
        bash -c '[[ "$1" == *.gz && "$1" != *.backup ]]' _ "${wal_path}"
    if n4_wal_object "${repo}" "19-1" "00000001000000000000001C" >/dev/null; then
        t_fail "a missing WAL segment is refused"
    else
        t_pass "a missing WAL segment is refused"
    fi
    printf 'not-gzip\n' > "${repo}/archive/sjv/19-1/0000000100000000/broken.gz"
    rm -f -- "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001B-"*.gz
    printf 'damaged\n' > "${repo}/archive/sjv/19-1/0000000100000000/00000001000000000000001B-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.gz"
    if n4_wal_object "${repo}" "19-1" "00000001000000000000001B" >/dev/null; then
        t_fail "a damaged WAL segment is refused"
    else
        t_pass "a damaged WAL segment is refused"
    fi
    n4_test_write_wal "${repo}/archive/sjv/19-1/0000000100000000" "00000001000000000000001B" "wal-stop"

    t_check "the snapshot dump is found in the pinned preparation" \
        test "$(n4_find_preparation_dump "${target}" "${N4_DUMP_FILE}")" = "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps/${N4_DUMP_FILE}"
    t_check "the snapshot dump header is accepted" \
        n4_dump_header_ok "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps/${N4_DUMP_FILE}"
    t_check "the pinned preparation id is accepted" n4_preparation_id_allowed "${N4_PREPARATION_ID}"
    if n4_preparation_id_allowed "20261220T110300Z-1-2"; then
        t_fail "another preparation id is refused"
    else
        t_pass "another preparation id is refused"
    fi
    rm -f -- "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps/${N4_DUMP_FILE}"
    if n4_find_preparation_dump "${target}" "${N4_DUMP_FILE}" >/dev/null; then
        t_fail "a dump from another preparation is refused"
    else
        t_pass "a dump from another preparation is refused"
    fi
    if n4_find_preparation_dump "${target}" "${N4_DUMP_FILE}" >/dev/null; then
        t_fail "a missing dump is refused"
    else
        t_pass "a missing dump is refused"
    fi
    printf 'NOTDUMP\n' > "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps/${N4_DUMP_FILE}"
    if n4_dump_header_ok "${target}/backup/preparations/${N4_PREPARATION_ID}/dumps/${N4_DUMP_FILE}"; then
        t_fail "an invalid dump header is refused"
    else
        t_pass "an invalid dump header is refused"
    fi
    find "${repo}/backup/sjv/${N4_BACKUP_LABEL}" -depth -delete
    if n4_regular_file "${repo}/backup/sjv/${N4_BACKUP_LABEL}/backup.manifest"; then
        t_fail "a missing backup label directory is refused"
    else
        t_pass "a missing backup label directory is refused"
    fi

    t_check "physical restore resumes paused recovery before waiting for completion" \
        bash -c '
            body="$(awk "/^n4_run_physical\\(\\)/,/^}/" "$1")"
            ready="$(printf "%s\n" "$body" | grep -n "n4_wait_ready" | head -n 1 | cut -d: -f1)"
            resume="$(printf "%s\n" "$body" | grep -n "n4_resume_restore_recovery" | head -n 1 | cut -d: -f1)"
            done_wait="$(printf "%s\n" "$body" | grep -n "n4_wait_recovery_done" | head -n 1 | cut -d: -f1)"
            [[ -n "$ready" && -n "$resume" && -n "$done_wait" && "$ready" -lt "$resume" && "$resume" -lt "$done_wait" ]]
        ' _ "${script}"
    t_check "logical dump restore stays independent of physical restore" \
        bash -c '
            grep -q "if ! n4_run_physical" "$1"
            grep -q "if ! n4_run_dump" "$1"
            physical="$(grep -n "if ! n4_run_physical" "$1" | head -n 1 | cut -d: -f1)"
            dump="$(grep -n "if ! n4_run_dump" "$1" | head -n 1 | cut -d: -f1)"
            [[ -n "$physical" && -n "$dump" && "$physical" -lt "$dump" ]]
            ! awk "/^n4_run_dump\\(\\)/,/^}/" "$1" | grep -q "N4_PHYSICAL"
        ' _ "${script}"
    t_check "a physical restore failure is recorded as failed" \
        bash -c 'awk "/^n4_run_physical\\(\\)/,/^}/" "$1" | grep -q "N4_PHYSICAL=\"failed\""' _ "${script}"
    t_check "a logical dump restore failure is recorded as failed" \
        bash -c 'awk "/^n4_run_dump\\(\\)/,/^}/" "$1" | grep -q "N4_DUMP=\"failed\""' _ "${script}"
    t_check "cleanup removes the work directory only after verified container removal" \
        bash -c 'grep -q "containers_removed" "$1" && grep -q "N4_RESTIC_STATE" "$1" && grep -q "N4_RESTORE_STATE" "$1" && grep -q "N4_DUMP_STATE" "$1" && grep -q "container removal was not verified" "$1" && grep -q "attempted" "$1" && grep -q "owned" "$1"' _ "${script}"
    t_check "cleanup distinguishes a create attempt from an owned container" \
        bash -c 'body="$(awk "/^n4_cleanup_container\\(\\)/,/^}/" "$1")"; [[ "$body" == *"none"* && "$body" == *"attempted"* && "$body" == *"owned"* && "$body" == *"docker_n4_ownership"* && "$body" == *"docker_n4_remove_owned"* ]]' _ "${script}"
    t_check "the live cluster check compares container id, status, Alembic and tables" \
        bash -c 'body="$(awk "/^n4_assert_live_unchanged\\(\\)/,/^}/" "$1")"; [[ "$body" == *"N4_LIVE_ID"* && "$body" == *"N4_LIVE_STATUS"* && "$body" == *"N4_LIVE_ALEMBIC"* && "$body" == *"N4_LIVE_TABLES"* && "$body" == *"n4_repo_preexisting_unchanged"* ]]' _ "${script}"
    t_check "cleanup rechecks the live cluster after a successful live precheck" \
        bash -c 'body="$(awk "/^n4_cleanup\\(\\)/,/^}/" "$1")"; [[ "$body" == *"n4_check_live_if_needed"* ]] && grep -q "N4_LIVE_BASELINE=1" "$1"' _ "${script}"
    t_check "a failed live cluster check keeps the report FAIL" \
        bash -c 'grep -q "n4_pass_ready" "$1" && awk "/^n4_cleanup\\(\\)/,/^}/" "$1" | grep -q "N4_LIVE_CHECK"' _ "${script}"
    t_check "cleanup keeps the first failure reason" \
        bash -c 'awk "/^n4_note_fail\\(\\)/,/^}/" "$1" | grep -q "N4_FAIL_REASON" && awk "/^n4_cleanup\\(\\)/,/^}/" "$1" | grep -q "n4_note_fail"' _ "${script}"
    t_check "the work directory stays when container ownership is unclear" \
        bash -c 'awk "/^n4_cleanup\\(\\)/,/^}/" "$1" | grep -q "containers_removed" && awk "/^n4_cleanup_container\\(\\)/,/^}/" "$1" | grep -q "foreign\\|unknown\\|\\*)"' _ "${script}"
    t_check "N4 job locks use independent descriptors and never close restore-test.lock" \
        bash -c '! grep -Eq "exec [89]" "$1" && grep -q "n4_acquire_lock_fd" "$1" && grep -q "n4_release_lock_fd" "$1" && ! grep -q "restore-test.lock" <(awk "/^n4_release_job_locks\\(\\)/,/^}/" "$1")' _ "${script}"
    t_check "restore-test.lock is held and backup.lock is unused" \
        bash -c 'grep -Fq "restore-test.lock" "$1" && grep -Fq "restic-job.lock" "$1" && grep -Fq "repo.lock" "$1" && ! grep -Fq "backup.lock" "$1" && ! grep -Fq "backup.lock" "$2" && ! awk "/^n4_release_job_locks\\(\\)/,/^}/" "$1" | grep -Fq "restore-test.lock"' _ "${script}" "${lib}"
    t_check "an existing work directory refuses a repeated run" \
        grep -q "N4 work directory already exists" "${script}"
    t_check "PASS requires content, physical restore, dump restore, amcheck and the live cluster" \
        n4_pass_ready ok ok ok ok ok
    if n4_pass_ready ok failed ok ok ok; then
        t_fail "PASS is refused when physical restore failed"
    else
        t_pass "PASS is refused when physical restore failed"
    fi
    if n4_pass_ready ok ok failed ok ok; then
        t_fail "PASS is refused when dump restore failed"
    else
        t_pass "PASS is refused when dump restore failed"
    fi

    if ! declare -F docker_n4_restore_backup >/dev/null; then
        # shellcheck source=scripts/lib/deploy/docker.sh
        source "${REPO_ROOT}/scripts/lib/deploy/docker.sh"
    fi
    t_check "resume is allowed only after recovery is in progress and paused" \
        n4_recovery_resume_gate "t" "paused"

    local restore_log="${T_RUN_DIR}/n4-restore.log"
    local saved_run_id="${N4_RUN_ID-}"
    local saved_user="${RUNTIME_ENV[PG_BOOTSTRAP_USER]-}"
    local saved_db="${RUNTIME_ENV[PG_DB]-}"
    : > "${restore_log}"
    # shellcheck disable=SC2317,SC2329 # docker_n4_* helpers invoke this stub by name
    docker() {
        printf '%s\n' "$*" >> "${restore_log}"
        case "$*" in
            "inspect -f {{.State.Status}} "*)
                printf '%s\n' exited
                ;;
            "inspect -f {{.State.ExitCode}} "*)
                printf '%s\n' 1
                ;;
            *)
                return 0
                ;;
        esac
    }
    N4_RUN_ID="${run_id}"
    RUNTIME_ENV[PG_BOOTSTRAP_USER]="sjv_bootstrap"
    RUNTIME_ENV[PG_DB]="sjv"
    mkdir -p "${T_RUN_DIR}/n4-pgdata"
    t_expect_fail "physical restore refuses the live repository" \
        "N4 path is outside the run directory." \
        docker_n4_restore_backup "sjv-n4-restore-${run_id}" "${T_RUN_DIR}/n4-pgdata" \
            "/docker-zaloha/backups/infrastructure-sjv/pgbackrest"
    t_check "a refused live repository source never invokes docker" \
        test ! -s "${restore_log}"
    t_expect_fail "resume refuses the live PostgreSQL container" \
        "WAL replay control is allowed only in the restore container." \
        docker_n4_replay_resume "sjv-postgresql" "55432"
    t_expect_fail "restic refuses a mutating action" "Refusing Restic action." \
        docker_n4_restic forget "sjv-n4-restic-${run_id}" "${T_RUN_DIR}"
    t_check "refused restic and resume calls never invoke docker" \
        test ! -s "${restore_log}"

    local remove_log="${T_RUN_DIR}/n4-remove.log"
    local own_mode="foreign-run"
    : > "${remove_log}"
    # shellcheck disable=SC2317,SC2329 # docker_n4_ownership invokes this stub by name
    docker() {
        printf '%s\n' "$*" >> "${remove_log}"
        case "$*" in
            inspect\ -f\ *Labels*|inspect\ -f\ *sjv.n4-restore*)
                case "${own_mode}" in
                    owned) printf '%s\n' "1|${run_id}" ;;
                    missing-main) printf '%s\n' "<no value>|${run_id}" ;;
                    missing-run) printf '%s\n' "1|<no value>" ;;
                    foreign-run) printf '%s\n' "1|foreign-run" ;;
                    unreadable)
                        printf '%s\n' "permission denied" >&2
                        return 1
                        ;;
                    absent)
                        printf '%s\n' "Error: No such container: sjv-n4-restore-${run_id}" >&2
                        return 1
                        ;;
                    *) return 1 ;;
                esac
                ;;
            inspect\ -f\ *Id*)
                printf '%s\n' "Error: No such container: gone" >&2
                return 1
                ;;
            *)
                return 0
                ;;
        esac
    }
    own_mode="owned"
    t_expect_ok "both correct N4 labels are owned" \
        docker_n4_ownership "sjv-n4-restore-${run_id}" "${run_id}"
    t_run docker_n4_ownership "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "owned ownership prints owned" test "${T_OUT}" = "owned"
    : > "${remove_log}"
    t_expect_ok "both correct N4 labels allow removal" \
        docker_n4_remove_owned "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "an owned container is stopped and removed" \
        bash -c 'grep -q "stop --time" "$1" && grep -q "rm -f" "$1"' _ "${remove_log}"

    own_mode="missing-main"
    : > "${remove_log}"
    t_run docker_n4_ownership "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "a missing main label is not owned" test "${T_OUT}" = "foreign"
    t_expect_fail "cleanup refuses a container without the main label" \
        "ownership is foreign" \
        docker_n4_remove_owned "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "a missing main label is not removed" \
        bash -c '! grep -q "rm -f" "$1" && ! grep -q "stop --time" "$1"' _ "${remove_log}"

    own_mode="missing-run"
    : > "${remove_log}"
    t_run docker_n4_ownership "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "a missing run label is not owned" test "${T_OUT}" = "foreign"
    t_expect_fail "cleanup refuses a container without the run label" \
        "ownership is foreign" \
        docker_n4_remove_owned "sjv-n4-restore-${run_id}" "${run_id}"

    own_mode="foreign-run"
    : > "${remove_log}"
    t_expect_fail "cleanup refuses a container with a foreign run label" \
        "ownership is foreign" \
        docker_n4_remove_owned "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "a foreign run label is not removed" \
        bash -c '! grep -q "rm -f" "$1" && ! grep -q "stop --time" "$1"' _ "${remove_log}"

    own_mode="unreadable"
    : > "${remove_log}"
    t_run docker_n4_ownership "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "an unreadable inspect is unknown" test "${T_OUT}" = "unknown"
    t_expect_fail "cleanup refuses an unreadable container inspect" \
        "ownership is unknown" \
        docker_n4_remove_owned "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "an unreadable inspect is not removed" \
        bash -c '! grep -q "rm -f" "$1"' _ "${remove_log}"

    own_mode="absent"
    : > "${remove_log}"
    t_run docker_n4_ownership "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "a missing container is absent" test "${T_OUT}" = "absent"
    t_expect_fail "cleanup refuses to remove a missing container" \
        "ownership is absent" \
        docker_n4_remove_owned "sjv-n4-restore-${run_id}" "${run_id}"
    t_check "a missing container is not removed" \
        bash -c '! grep -q "rm -f" "$1"' _ "${remove_log}"

    local lock_dir="${T_RUN_DIR}/n4-locks"
    mkdir -p "${lock_dir}"
    ln -s "${lock_dir}/real.lock" "${lock_dir}/link.lock"
    if n4_lock_file_safe "${lock_dir}/link.lock"; then
        t_fail "a symlink lock file is refused"
    else
        t_pass "a symlink lock file is refused"
    fi
    t_check "a regular lock path is accepted" n4_lock_file_safe "${lock_dir}/real.lock"
    local restore_lock="${lock_dir}/restore-test.lock"
    local job_lock="${lock_dir}/restic-job.lock"
    local repo_lock="${lock_dir}/repo.lock"
    local job_fd="" repo_fd=""
    acquire_lock "${restore_lock}" 1
    n4_acquire_lock_fd "${job_lock}" exclusive job_fd 1
    n4_acquire_lock_fd "${repo_lock}" shared repo_fd 1
    t_check "restic-job.lock and repo.lock use different descriptors" \
        test "${job_fd}" != "${repo_fd}"
    t_check "restore-test.lock stays busy while N4 job locks are held" \
        bash -c '! flock -n -x "$1" true' _ "${restore_lock}"
    n4_release_lock_fd job_fd
    t_check "releasing restic-job.lock does not release repo.lock" \
        bash -c '! flock -n -x "$1" true' _ "${repo_lock}"
    t_check "releasing restic-job.lock does not release restore-test.lock" \
        bash -c '! flock -n -x "$1" true' _ "${restore_lock}"
    n4_release_lock_fd repo_fd
    t_check "releasing repo.lock still leaves restore-test.lock held" \
        bash -c '! flock -n -x "$1" true' _ "${restore_lock}"
    t_check "restic-job.lock can be taken after the N4 release" \
        bash -c 'flock -n -x "$1" true' _ "${job_lock}"
    t_check "repo.lock can be taken after the N4 release" \
        bash -c 'flock -n -x "$1" true' _ "${repo_lock}"

    local cleanup_dir="${T_RUN_DIR}/n4-cleanup-order"
    local cleanup_log="${cleanup_dir}/order.log"
    local cleanup_repo="${cleanup_dir}/live-repo"
    mkdir -p "${cleanup_repo}/archive/sjv" "${cleanup_dir}/locks"
    printf 'listing\n' > "${cleanup_repo}/archive/sjv/keep"
    : > "${cleanup_log}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 bash -c '
        set -Eeuo pipefail
        script="$1"
        lib_dir="$2"
        lock_dir="$3"
        live_repo="$4"
        log="$5"
        run_id="$6"
        # shellcheck source=scripts/restore-snapshot-test.sh
        source "${script}"
        restore_lock="${lock_dir}/restore-test.lock"
        job_lock="${lock_dir}/restic-job.lock"
        repo_lock="${lock_dir}/repo.lock"
        acquire_lock "${restore_lock}" 1
        n4_acquire_lock_fd "${job_lock}" exclusive N4_JOB_LOCK_FD 1
        n4_acquire_lock_fd "${repo_lock}" shared N4_REPO_LOCK_FD 1
        n4_release_restic_job_lock
        if flock -n -x "${job_lock}" true; then
            printf "%s\n" "job-free-after-restic-phase" >> "${log}"
        else
            printf "%s\n" "job-held-after-restic-phase" >> "${log}"
        fi
        if flock -n -x "${repo_lock}" true; then
            printf "%s\n" "repo-free-after-restic-phase" >> "${log}"
        else
            printf "%s\n" "repo-held-after-restic-phase" >> "${log}"
        fi
        n4_repo_listing() {
            if flock -n -x "${repo_lock}" true; then
                printf "%s\n" "repo-free-during-live-repo-check" >> "${log}"
            else
                printf "%s\n" "repo-held-during-live-repo-check" >> "${log}"
            fi
            n4_repo_listing_read "$@"
        }
        docker_n4_live_inspect() {
            printf "%s running healthy image\n" "${N4_LIVE_ID}"
        }
        docker_n4_sql() {
            case "$4" in
                alembic) printf "%s\n" "${N4_LIVE_ALEMBIC}" ;;
                tables) printf "%s\n" "${N4_LIVE_TABLES}" ;;
                *) return 1 ;;
            esac
        }
        n4_print_report() {
            if flock -n -x "${repo_lock}" true; then
                printf "%s\n" "repo-free-before-exit" >> "${log}"
            else
                printf "%s\n" "repo-held-before-exit" >> "${log}"
            fi
            if flock -n -x "${job_lock}" true; then
                printf "%s\n" "job-free-before-exit" >> "${log}"
            else
                printf "%s\n" "job-held-before-exit" >> "${log}"
            fi
            if flock -n -x "${restore_lock}" true; then
                printf "%s\n" "restore-free-before-exit" >> "${log}"
            else
                printf "%s\n" "restore-held-before-exit" >> "${log}"
            fi
            N4_REPORT_PRINTED=1
        }
        N4_RUN_ID="${run_id}"
        N4_LIVE_REPO="${live_repo}"
        N4_LIVE_ID="live-id"
        N4_LIVE_STATUS="running"
        N4_LIVE_ALEMBIC="${N4_ALEMBIC_HEAD}"
        N4_LIVE_TABLES="3"
        N4_REPO_BEFORE="$(n4_repo_listing_read "${live_repo}")"
        N4_LIVE_BASELINE=1
        N4_LIVE_CHECK="not_run"
        N4_CREATED_WORK=0
        N4_CONTENT="ok"
        N4_PHYSICAL="ok"
        N4_DUMP="ok"
        N4_AMCHECK="ok"
        n4_cleanup
    ' _ "${script}" "${REPO_ROOT}/scripts" "${cleanup_dir}/locks" "${cleanup_repo}" "${cleanup_log}" "${run_id}"
    t_check "the Restic phase releases restic-job.lock and keeps repo.lock" \
        bash -c 'grep -qx "job-free-after-restic-phase" "$1" && grep -qx "repo-held-after-restic-phase" "$1"' _ "${cleanup_log}"
    t_check "the live repository check runs while repo.lock is still held" \
        bash -c 'grep -qx "repo-held-during-live-repo-check" "$1" && ! grep -qx "repo-free-during-live-repo-check" "$1"' _ "${cleanup_log}"
    t_check "repo.lock is released only after the live repository check" \
        bash -c '
            held="$(grep -n "repo-held-during-live-repo-check" "$1" | head -n 1 | cut -d: -f1)"
            freed="$(grep -n "repo-free-before-exit" "$1" | head -n 1 | cut -d: -f1)"
            [[ -n "$held" && -n "$freed" && "$held" -lt "$freed" ]]
        ' _ "${cleanup_log}"
    t_check "owned N4 locks are released before process exit" \
        bash -c 'grep -qx "repo-free-before-exit" "$1" && grep -qx "job-free-before-exit" "$1"' _ "${cleanup_log}"
    t_check "restore-test.lock stays held until process exit" \
        bash -c 'grep -qx "restore-held-before-exit" "$1"' _ "${cleanup_log}"

    : > "${cleanup_log}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 bash -c '
        set -Eeuo pipefail
        script="$1"
        lock_dir="$2"
        live_repo="$3"
        log="$4"
        run_id="$5"
        source "${script}"
        restore_lock="${lock_dir}/restore-test.lock"
        job_lock="${lock_dir}/restic-job.lock"
        repo_lock="${lock_dir}/repo.lock"
        acquire_lock "${restore_lock}" 1
        n4_acquire_lock_fd "${job_lock}" exclusive N4_JOB_LOCK_FD 1
        n4_acquire_lock_fd "${repo_lock}" shared N4_REPO_LOCK_FD 1
        n4_repo_listing() {
            if flock -n -x "${repo_lock}" true; then
                printf "%s\n" "repo-free-during-live-repo-check" >> "${log}"
            else
                printf "%s\n" "repo-held-during-live-repo-check" >> "${log}"
            fi
            n4_repo_listing_read "$@"
        }
        docker_n4_live_inspect() {
            printf "%s running healthy image\n" "${N4_LIVE_ID}"
        }
        docker_n4_sql() {
            case "$4" in
                alembic) printf "%s\n" "${N4_LIVE_ALEMBIC}" ;;
                tables) printf "%s\n" "${N4_LIVE_TABLES}" ;;
                *) return 1 ;;
            esac
        }
        docker_n4_ownership() {
            printf "%s\n" unknown
        }
        docker() {
            printf "%s\n" "docker-called" >> "${log}"
            return 1
        }
        n4_print_report() {
            if flock -n -x "${repo_lock}" true; then
                printf "%s\n" "repo-free-after-cleanup-error" >> "${log}"
            else
                printf "%s\n" "repo-held-after-cleanup-error" >> "${log}"
            fi
            if flock -n -x "${job_lock}" true; then
                printf "%s\n" "job-free-after-cleanup-error" >> "${log}"
            else
                printf "%s\n" "job-held-after-cleanup-error" >> "${log}"
            fi
            if flock -n -x "${restore_lock}" true; then
                printf "%s\n" "restore-free-after-cleanup-error" >> "${log}"
            else
                printf "%s\n" "restore-held-after-cleanup-error" >> "${log}"
            fi
            printf "result: %s\nfail_reason: %s\nlive_cluster: %s\n" \
                "${N4_RESULT}" "${N4_FAIL_REASON}" "${N4_LIVE_CHECK}"
            N4_REPORT_PRINTED=1
        }
        N4_RUN_ID="${run_id}"
        N4_RESTIC_CONTAINER="$(n4_container_name restic "${run_id}")"
        N4_RESTIC_STATE="owned"
        N4_LIVE_REPO="${live_repo}"
        N4_LIVE_ID="live-id"
        N4_LIVE_STATUS="running"
        N4_LIVE_ALEMBIC="${N4_ALEMBIC_HEAD}"
        N4_LIVE_TABLES="3"
        N4_REPO_BEFORE="$(n4_repo_listing_read "${live_repo}")"
        printf "%s\n" "changed" >> "${live_repo}/archive/sjv/keep"
        N4_LIVE_BASELINE=1
        N4_LIVE_CHECK="not_run"
        N4_CREATED_WORK=0
        n4_cleanup
    ' _ "${script}" "${cleanup_dir}/locks" "${cleanup_repo}" "${cleanup_log}" "${run_id}"
    t_check "an early cleanup still checks the live repository before releasing repo.lock" \
        bash -c 'grep -qx "repo-held-during-live-repo-check" "$1" && grep -qx "repo-free-after-cleanup-error" "$1"' _ "${cleanup_log}"
    t_check "owned locks are released after a cleanup error" \
        bash -c 'grep -qx "job-free-after-cleanup-error" "$1" && grep -qx "repo-free-after-cleanup-error" "$1"' _ "${cleanup_log}"
    t_check "restore-test.lock stays held after a cleanup error" \
        bash -c 'grep -qx "restore-held-after-cleanup-error" "$1"' _ "${cleanup_log}"
    t_check "a failed live cluster check during cleanup stays FAIL" \
        bash -c '[[ "$1" -ne 0 ]] && [[ "$2" == *"live_cluster: failed"* ]] && [[ "$2" == *"fail_reason: live cluster changed during the test"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "unknown container ownership is not removed during cleanup" \
        bash -c '! grep -qx "docker-called" "$1"' _ "${cleanup_log}"

    unset -f docker || true
    if [[ -n "${saved_run_id}" ]]; then
        N4_RUN_ID="${saved_run_id}"
    else
        N4_RUN_ID=""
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
        mkdir -p "${TEST_TMP_ROOT}/n4mode/base"
        t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${TEST_TMP_ROOT}/n4mode/base" "${script}"
        t_check "restore-snapshot-test.sh refuses test mode" \
            bash -c '[[ "$1" -ne 0 ]] && [[ "$2" == *"cannot run in test mode"* ]]' _ "${T_RC}" "${T_OUT}"
        find "${TEST_TMP_ROOT}/n4mode" -depth -delete
    fi
}
