#!/usr/bin/env bash
# Pure helpers for the one-shot N4 Restic snapshot restore test. This file
# does not invoke Docker, Restic, the live PGDATA or the live pgBackRest
# repository.
# shellcheck disable=SC2034 # constants are read by restore-snapshot-test.sh and docker.sh

readonly N4_TEST_HOST="sjv-monitoring"
readonly N4_SNAPSHOT_ID="b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015"
readonly N4_BACKUP_LABEL="20261220-120257F"
readonly N4_DUMP_FILE="sjv-20261220T110304Z.dump"
readonly N4_PREPARATION_ID="20261220T110257Z-245384-30859"
readonly N4_SNAPSHOT_PATH_REPO="/backup/pgbackrest"
readonly N4_SNAPSHOT_PATH_PREP="/backup/preparations/20261220T110257Z-245384-30859"
readonly N4_WAL_START="00000001000000000000001A"
readonly N4_WAL_STOP="00000001000000000000001B"
readonly N4_ALEMBIC_HEAD="0031_ingest_rejections_mqtt_delivery"
readonly N4_PG_IMAGE="infrastructure-sjv/sjv-postgresql:19.0"
readonly N4_BACKUP_IMAGE="infrastructure-sjv/sjv-backup:0.19.1"
readonly N4_PGDATA_REL="19/docker"
readonly N4_RESTORE_PORT="55432"
readonly N4_WORK_PREFIX="/tmp/sjv-n4-restore-"
readonly N4_LABEL_KEY="sjv.n4-restore"
readonly N4_RUN_LABEL_KEY="sjv.n4-restore.run"
readonly N4_WAL_RE='^[0-9A-F]{24}$'
readonly N4_RUN_ID_RE='^[0-9]{8}T[0-9]{6}Z-[0-9]+$'
readonly N4_PREPARATION_ID_RE='^[0-9]{8}T[0-9]{6}Z-[0-9]+-[0-9]+$'
readonly N4_ARCHIVE_ID_RE='^[0-9]+([.][0-9]+)?-[1-9][0-9]*$'
readonly N4_SNAPSHOT_ID_RE='^[0-9a-f]{64}$'
readonly N4_WAL_SHA1_RE='^[0-9a-f]{40}$'

n4_run_id_valid() {
    [[ "${1:-}" =~ ${N4_RUN_ID_RE} ]]
}

n4_snapshot_id_allowed() {
    [[ "${1:-}" == "${N4_SNAPSHOT_ID}" ]]
}

n4_preparation_id_allowed() {
    [[ "${1:-}" == "${N4_PREPARATION_ID}" ]]
}

n4_container_name() {
    local role="$1" run_id="$2"
    case "${role}" in
        restic|restore|dump) ;;
        *) return 1 ;;
    esac
    n4_run_id_valid "${run_id}" || return 1
    printf 'sjv-n4-%s-%s\n' "${role}" "${run_id}"
}

n4_container_name_valid() {
    local name="$1" run_id="$2" role=""
    n4_run_id_valid "${run_id}" || return 1
    for role in restic restore dump; do
        [[ "${name}" == "sjv-n4-${role}-${run_id}" ]] && return 0
    done
    return 1
}

n4_work_root() {
    local run_id="$1"
    n4_run_id_valid "${run_id}" || return 1
    printf '%s%s\n' "${N4_WORK_PREFIX}" "${run_id}"
}

n4_restore_target() {
    local run_id="$1" root=""
    root="$(n4_work_root "${run_id}")" || return 1
    printf '%s/restore-target\n' "${root}"
}

n4_restored_repo() {
    local run_id="$1" target=""
    target="$(n4_restore_target "${run_id}")" || return 1
    printf '%s/backup/pgbackrest\n' "${target}"
}

# The restore tree must stay under /tmp and must not resolve into live data
# or the live backup repository.
n4_work_root_safe() {
    local root="$1" run_id="$2" live_pgdata="$3" live_repo="$4"
    local expected=""
    expected="$(n4_work_root "${run_id}")" || return 1
    [[ "${root}" == "${expected}" ]] || return 1
    [[ "${root}" != "${live_pgdata}" && "${root}" != "${live_pgdata}/"* ]] || return 1
    [[ "${root}" != "${live_repo}" && "${root}" != "${live_repo}/"* ]] || return 1
    [[ "${root}" != /docker-data && "${root}" != /docker-data/* ]] || return 1
    [[ "${root}" != /docker-zaloha && "${root}" != /docker-zaloha/* ]] || return 1
    return 0
}

# Physical restore may read only the repository restored from the pinned
# snapshot. The live repository is never a source.
n4_source_repo_allowed() {
    local repo="$1" run_id="$2" live_repo="$3"
    local expected=""
    expected="$(n4_restored_repo "${run_id}")" || return 1
    [[ "${repo}" == "${expected}" ]] || return 1
    [[ "${repo}" != "${live_repo}" && "${repo}" != "${live_repo}/"* ]] || return 1
    [[ "${repo}" != /docker-data && "${repo}" != /docker-data/* ]] || return 1
    [[ "${repo}" != /docker-zaloha && "${repo}" != /docker-zaloha/* ]] || return 1
    return 0
}

n4_regular_file() {
    [[ -f "$1" && ! -L "$1" ]]
}

n4_lock_file_safe() {
    local path="$1"
    [[ -n "${path}" && "${path}" != *..* ]] || return 1
    [[ ! -L "${path}" ]] || return 1
    return 0
}

# Allocate an independent descriptor for one N4 lock. The descriptor number is
# stored in fd_var. restore-test.lock is not opened or closed here.
n4_acquire_lock_fd() {
    local path="$1" mode="$2" fd_var="$3" wait_seconds="$4" fd=""
    n4_lock_file_safe "${path}" || return 1
    [[ "${mode}" == exclusive || "${mode}" == shared ]] || return 1
    [[ "${wait_seconds}" =~ ^[0-9]+$ ]] || return 1
    (umask 077 && : >> "${path}") || return 1
    exec {fd}>>"${path}"
    if [[ "${mode}" == exclusive ]]; then
        if ! flock -x -w "${wait_seconds}" "${fd}"; then
            exec {fd}>&-
            return 1
        fi
    else
        if ! flock -s -w "${wait_seconds}" "${fd}"; then
            exec {fd}>&-
            return 1
        fi
    fi
    printf -v "${fd_var}" '%s' "${fd}"
}

# Release only the descriptor stored in fd_var. An empty value means this
# process does not own that lock. restore-test.lock is never closed here.
n4_release_lock_fd() {
    local fd_var="$1" fd=""
    fd="${!fd_var}"
    [[ -n "${fd}" ]] || return 0
    [[ "${fd}" =~ ^[0-9]+$ ]] || return 1
    flock -u "${fd}" || true
    exec {fd}>&-
    printf -v "${fd_var}" '%s' ""
}

n4_json_string_field() {
    local path="$1" key="$2" value=""
    n4_regular_file "${path}" || return 1
    value="$(grep -oE "\"${key}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" "${path}" | head -n 1 || true)"
    [[ "${value}" =~ :[[:space:]]*\"([^\"]*)\"$ ]] || return 1
    printf '%s\n' "${BASH_REMATCH[1]}"
}

n4_ini_field() {
    local path="$1" key="$2" line="" value=""
    n4_regular_file "${path}" || return 1
    line="$(grep -E "^${key}=" "${path}" | tail -n 1 || true)"
    [[ -n "${line}" ]] || return 1
    value="${line#*=}"
    if [[ "${value}" =~ ^\"([^\"]*)\"$ ]]; then
        printf '%s\n' "${BASH_REMATCH[1]}"
    else
        printf '%s\n' "${value}"
    fi
}

n4_archive_id() {
    local archive_info="$1" db_id="" db_version=""
    db_id="$(n4_ini_field "${archive_info}" db-id)" || return 1
    db_version="$(n4_ini_field "${archive_info}" db-version)" || return 1
    [[ "${db_id}" =~ ^[1-9][0-9]*$ ]] || return 1
    [[ "${db_version}" == "19" ]] || return 1
    printf '%s-%s\n' "${db_version}" "${db_id}"
}

# Restic 0.19.1 ignores RESTIC_REST_PASSWORD when the URL already contains a
# username. The username is removed from the URL and returned on the second
# line. The password is not read here.
n4_split_repository() {
    local repo="$1" username=""
    [[ -n "${repo}" ]] || return 1
    if [[ "${repo}" =~ ^rest:https://([^/:@]+)@([^/:@]+):([0-9]+)/(.*)$ ]]; then
        username="${BASH_REMATCH[1]}"
        repo="rest:https://${BASH_REMATCH[2]}:${BASH_REMATCH[3]}/${BASH_REMATCH[4]}"
    elif [[ "${repo}" =~ ^rest:https://[^/:@]+:[0-9]+/.+ ]]; then
        username=""
    else
        return 1
    fi
    printf '%s\n%s\n' "${repo}" "${username}"
}

# Parse restic 0.19.1 snapshots --json output. The document is an array of
# snapshot objects. Only top-level keys of each snapshot object are read.
# Nested objects cannot supply id, tags or paths. Each snapshot is emitted as
# id, tag and path lines, then end. Array items stay separate.
n4_snapshot_records() {
    local path="$1"
    n4_regular_file "${path}" || return 1
    awk '
        function fail_parse() {
            bad = 1
        }
        function peek() {
            return substr(json, pos, 1)
        }
        function json_ws(ch) {
            return (ch == " " || ch == "\t" || ch == "\n" || ch == "\r")
        }
        function skip_ws() {
            while (pos <= n && json_ws(substr(json, pos, 1))) {
                pos++
            }
        }
        function json_control_char(ch,    i, ctl, nul) {
            # JSON strings must escape U+0000 through U+001F. An empty
            # character means a raw NUL or a truncated read.
            if (ch == "" || length(ch) != 1) {
                return 1
            }
            nul = sprintf("%c", 0)
            if (nul != "" && ch == nul) {
                return 1
            }
            for (i = 1; i < 32; i++) {
                ctl = sprintf("%c", i)
                if (ch == ctl) {
                    return 1
                }
            }
            return 0
        }
        function parse_string(    out, ch, esc, hex) {
            if (peek() != "\"") {
                fail_parse()
                return ""
            }
            pos++
            out = ""
            while (pos <= n) {
                ch = substr(json, pos, 1)
                pos++
                if (ch == "\"") {
                    return out
                }
                if (ch == "\\") {
                    if (pos > n) {
                        fail_parse()
                        return ""
                    }
                    esc = substr(json, pos, 1)
                    pos++
                    if (esc == "\"" || esc == "\\" || esc == "/") {
                        out = out esc
                    } else if (esc == "b" || esc == "f" || esc == "n" || esc == "r" || esc == "t") {
                        out = out esc
                    } else if (esc == "u") {
                        hex = substr(json, pos, 4)
                        if (hex !~ /^[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]$/) {
                            fail_parse()
                            return ""
                        }
                        pos += 4
                        out = out "?"
                    } else {
                        fail_parse()
                        return ""
                    }
                    continue
                }
                if (json_control_char(ch)) {
                    fail_parse()
                    return ""
                }
                out = out ch
            }
            fail_parse()
            return ""
        }
        function parse_literal(word) {
            if (substr(json, pos, length(word)) != word) {
                fail_parse()
                return
            }
            pos += length(word)
        }
        function parse_number(    ch) {
            if (peek() == "-") {
                pos++
            }
            ch = peek()
            if (ch == "0") {
                pos++
                if (peek() ~ /[0-9]/) {
                    fail_parse()
                    return
                }
            } else if (ch ~ /[1-9]/) {
                pos++
                while (pos <= n && peek() ~ /[0-9]/) {
                    pos++
                }
            } else {
                fail_parse()
                return
            }
            if (peek() == ".") {
                pos++
                if (peek() !~ /[0-9]/) {
                    fail_parse()
                    return
                }
                while (pos <= n && peek() ~ /[0-9]/) {
                    pos++
                }
            }
            ch = peek()
            if (ch == "e" || ch == "E") {
                pos++
                if (peek() == "+" || peek() == "-") {
                    pos++
                }
                if (peek() !~ /[0-9]/) {
                    fail_parse()
                    return
                }
                while (pos <= n && peek() ~ /[0-9]/) {
                    pos++
                }
            }
        }
        function skip_value() {
            skip_ws()
            if (pos > n || peek() == "") {
                fail_parse()
                return
            }
            if (peek() == "\"") {
                parse_string()
            } else if (peek() == "{") {
                skip_object()
            } else if (peek() == "[") {
                skip_array()
            } else if (peek() == "t") {
                parse_literal("true")
            } else if (peek() == "f") {
                parse_literal("false")
            } else if (peek() == "n") {
                parse_literal("null")
            } else if (peek() == "-" || peek() ~ /[0-9]/) {
                parse_number()
            } else {
                fail_parse()
            }
        }
        function skip_object() {
            if (peek() != "{") {
                fail_parse()
                return
            }
            pos++
            skip_ws()
            if (peek() == "}") {
                pos++
                return
            }
            while (pos <= n && !bad) {
                skip_ws()
                parse_string()
                skip_ws()
                if (peek() != ":") {
                    fail_parse()
                    return
                }
                pos++
                skip_value()
                skip_ws()
                if (peek() == ",") {
                    pos++
                    continue
                }
                if (peek() == "}") {
                    pos++
                    return
                }
                fail_parse()
                return
            }
            fail_parse()
        }
        function skip_array() {
            if (peek() != "[") {
                fail_parse()
                return
            }
            pos++
            skip_ws()
            if (peek() == "]") {
                pos++
                return
            }
            while (pos <= n && !bad) {
                skip_value()
                skip_ws()
                if (peek() == ",") {
                    pos++
                    continue
                }
                if (peek() == "]") {
                    pos++
                    return
                }
                fail_parse()
                return
            }
            fail_parse()
        }
        function parse_string_array(items,    item, count) {
            count = 0
            items[0] = 0
            if (peek() != "[") {
                fail_parse()
                return
            }
            pos++
            skip_ws()
            if (peek() == "]") {
                pos++
                return
            }
            while (pos <= n && !bad) {
                skip_ws()
                if (peek() != "\"") {
                    fail_parse()
                    return
                }
                item = parse_string()
                count++
                items[count] = item
                items[0] = count
                skip_ws()
                if (peek() == ",") {
                    pos++
                    continue
                }
                if (peek() == "]") {
                    pos++
                    return
                }
                fail_parse()
                return
            }
            fail_parse()
        }
        function emit_snapshot(id, tags, paths,    i) {
            printf "id\t%s\n", id
            for (i = 1; i <= tags[0]; i++) {
                printf "tag\t%s\n", tags[i]
            }
            for (i = 1; i <= paths[0]; i++) {
                printf "path\t%s\n", paths[i]
            }
            print "end"
        }
        function parse_snapshot(    key, id, seen_id, seen_tags, seen_paths) {
            id = ""
            delete tags
            delete paths
            tags[0] = 0
            paths[0] = 0
            seen_id = 0
            seen_tags = 0
            seen_paths = 0
            if (peek() != "{") {
                fail_parse()
                return
            }
            pos++
            skip_ws()
            if (peek() == "}") {
                fail_parse()
                return
            }
            while (pos <= n && !bad) {
                skip_ws()
                key = parse_string()
                skip_ws()
                if (peek() != ":") {
                    fail_parse()
                    return
                }
                pos++
                skip_ws()
                if (key == "id") {
                    if (seen_id || peek() != "\"") {
                        fail_parse()
                        return
                    }
                    id = parse_string()
                    seen_id = 1
                } else if (key == "tags") {
                    if (seen_tags) {
                        fail_parse()
                        return
                    }
                    parse_string_array(tags)
                    seen_tags = 1
                } else if (key == "paths") {
                    if (seen_paths) {
                        fail_parse()
                        return
                    }
                    parse_string_array(paths)
                    seen_paths = 1
                } else {
                    skip_value()
                }
                skip_ws()
                if (peek() == ",") {
                    pos++
                    continue
                }
                if (peek() == "}") {
                    pos++
                    if (!seen_id || id == "") {
                        fail_parse()
                        return
                    }
                    emit_snapshot(id, tags, paths)
                    return
                }
                fail_parse()
                return
            }
            fail_parse()
        }
        BEGIN {
            json = ""
            bad = 0
        }
        {
            json = json $0 "\n"
        }
        END {
            n = length(json)
            pos = 1
            skip_ws()
            if (peek() != "[") {
                exit 1
            }
            pos++
            skip_ws()
            if (peek() != "]") {
                while (pos <= n && !bad) {
                    skip_ws()
                    parse_snapshot()
                    skip_ws()
                    if (peek() == ",") {
                        pos++
                        continue
                    }
                    break
                }
            }
            skip_ws()
            if (bad || peek() != "]") {
                exit 1
            }
            pos++
            skip_ws()
            if (bad || pos <= n) {
                exit 1
            }
        }
    ' "${path}"
}

# Exactly one snapshot record may carry the pinned id. That same record must
# carry the daily tag and both required source paths. Tag and path items are
# compared one by one, so a comma or tab inside another item cannot join or
# split the required values.
n4_snapshot_json_matches() {
    local path="$1" snapshot_id="$2"
    local records="" line="" kind="" value="" matches=0
    local in_pinned=0 rec_daily=0 rec_repo=0 rec_prep=0
    local matched_daily=0 matched_repo=0 matched_prep=0
    n4_snapshot_id_allowed "${snapshot_id}" || return 1
    records="$(n4_snapshot_records "${path}")" || return 1
    while IFS= read -r line || [[ -n "${line}" ]]; do
        if [[ "${line}" == "end" ]]; then
            if [[ "${in_pinned}" -eq 1 ]]; then
                matched_daily="${rec_daily}"
                matched_repo="${rec_repo}"
                matched_prep="${rec_prep}"
            fi
            in_pinned=0
            rec_daily=0
            rec_repo=0
            rec_prep=0
            continue
        fi
        kind="${line%%$'\t'*}"
        value="${line#*$'\t'}"
        case "${kind}" in
            id)
                rec_daily=0
                rec_repo=0
                rec_prep=0
                if [[ "${value}" == "${snapshot_id}" ]]; then
                    matches=$((matches + 1))
                    in_pinned=1
                else
                    in_pinned=0
                fi
                ;;
            tag)
                if [[ "${in_pinned}" -eq 1 && "${value}" == "daily" ]]; then
                    rec_daily=1
                fi
                ;;
            path)
                if [[ "${in_pinned}" -eq 1 && "${value}" == "${N4_SNAPSHOT_PATH_REPO}" ]]; then
                    rec_repo=1
                fi
                if [[ "${in_pinned}" -eq 1 && "${value}" == "${N4_SNAPSHOT_PATH_PREP}" ]]; then
                    rec_prep=1
                fi
                ;;
        esac
    done <<< "${records}"
    [[ "${matches}" -eq 1 ]] || return 1
    [[ "${matched_daily}" -eq 1 ]] || return 1
    [[ "${matched_repo}" -eq 1 ]] || return 1
    [[ "${matched_prep}" -eq 1 ]] || return 1
    return 0
}

n4_dump_header_ok() {
    local path="$1"
    n4_regular_file "${path}" || return 1
    [[ "$(head -c 5 -- "${path}")" == "PGDMP" ]]
}

# Exactly one archived WAL object for the WAL name. The object name must be
# WAL-<40 lowercase hex SHA1>.gz. PostgreSQL backup history files named
# WAL.<offset>.backup are not WAL objects. A damaged object fails the gzip
# check or the SHA1 of the decompressed segment.
n4_wal_object() {
    local repo="$1" archive_id="$2" wal="$3"
    local dir="" path="" name="" found="" count=0 hash="" expected=""
    local wal_name_re=""
    [[ "${archive_id}" =~ ${N4_ARCHIVE_ID_RE} ]] || return 1
    [[ "${wal}" =~ ${N4_WAL_RE} ]] || return 1
    dir="${repo}/archive/sjv/${archive_id}/${wal:0:16}"
    [[ -d "${dir}" && ! -L "${dir}" ]] || return 1
    wal_name_re="^${wal}-[0-9a-f]{40}\\.gz$"
    while IFS= read -r -d '' path; do
        name="${path##*/}"
        [[ "${name}" =~ ${wal_name_re} ]] || continue
        [[ -f "${path}" && ! -L "${path}" ]] || continue
        found="${path}"
        count=$((count + 1))
    done < <(find "${dir}" -maxdepth 1 -type f ! -type l -print0 | sort -z)
    [[ "${count}" -eq 1 ]] || return 1
    [[ -f "${found}" && ! -L "${found}" ]] || return 1
    [[ -s "${found}" ]] || return 1
    gzip -t -- "${found}" >/dev/null 2>&1 || return 1
    name="${found##*/}"
    expected="${name#"${wal}-"}"
    expected="${expected%.gz}"
    [[ "${expected}" =~ ${N4_WAL_SHA1_RE} ]] || return 1
    hash="$(gzip -dc -- "${found}" | sha1sum)"
    hash="${hash%% *}"
    [[ "${hash}" == "${expected}" ]] || return 1
    printf '%s\n' "${found}"
}

n4_find_preparation_dump() {
    local target="$1" dump_name="$2"
    local dir="" manifest="" dump=""
    local prep_root="${target}/backup/preparations"
    [[ -d "${prep_root}" && ! -L "${prep_root}" ]] || return 1
    [[ "${dump_name}" == "${N4_DUMP_FILE}" ]] || return 1
    dir="${prep_root}/${N4_PREPARATION_ID}"
    [[ -d "${dir}" && ! -L "${dir}" ]] || return 1
    manifest="${dir}/backup-manifest.json"
    dump="${dir}/dumps/${dump_name}"
    n4_regular_file "${manifest}" || return 1
    n4_regular_file "${dump}" || return 1
    printf '%s\n' "${dump}"
}

# Directory mtime and size change when live WAL archiving adds files.
# Directories are recorded by path and type only. Regular files keep type,
# size and SHA-256 so a content change cannot hide behind an unchanged size.
n4_repo_listing_read() {
    local repo="$1" path="" rel="" size="" hash=""
    [[ -d "${repo}" && ! -L "${repo}" ]] || return 1
    while IFS= read -r -d '' path; do
        if [[ "${path}" == "${repo}" ]]; then
            rel="."
        else
            rel="${path#"${repo}/"}"
        fi
        if [[ -L "${path}" ]]; then
            printf '%s l %s\n' "${rel}" "$(readlink -- "${path}")"
        elif [[ -d "${path}" ]]; then
            printf '%s d\n' "${rel}"
        elif [[ -f "${path}" ]]; then
            size="$(stat -c '%s' "${path}")"
            hash="$(sha256sum -- "${path}")"
            hash="${hash%% *}"
            printf '%s f %s %s\n' "${rel}" "${size}" "${hash}"
        else
            return 1
        fi
    done < <(find "${repo}" -print0 | sort -z)
}

# Production listing stays behind this wrapper so tests can observe the live
# repository check without replacing the listing implementation.
n4_repo_listing() {
    n4_repo_listing_read "$@"
}

# Live WAL archiving may add new archive files during the test. Every path
# that existed before the test must remain, with the same recorded identity.
# New paths are allowed only below archive/sjv/.
n4_repo_preexisting_unchanged() {
    local before="$1" after="$2" line="" path=""
    local -A before_map=()
    local -A after_map=()
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ -n "${line}" ]] || continue
        path="${line%% *}"
        before_map["${path}"]="${line}"
    done <<< "${before}"
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ -n "${line}" ]] || continue
        path="${line%% *}"
        after_map["${path}"]="${line}"
    done <<< "${after}"
    for path in "${!before_map[@]}"; do
        [[ -n "${after_map[${path}]+set}" ]] || return 1
        [[ "${after_map[${path}]}" == "${before_map[${path}]}" ]] || return 1
    done
    for path in "${!after_map[@]}"; do
        [[ -n "${before_map[${path}]+set}" ]] && continue
        [[ "${path}" == archive/sjv || "${path}" == archive/sjv/* ]] || return 1
    done
    return 0
}

n4_table_count_sql() {
    printf '%s\n' "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r', 'p')"
}

# pgBackRest --type=immediate sets recovery_target=immediate. PostgreSQL 19
# then pauses at consistency because recovery_target_action defaults to pause.
# Resume is safe only while recovery is still in progress and actually paused.
# Return 0 when resume may run, 1 when the caller should keep waiting, and 2
# when the observed state is unexpected.
n4_recovery_resume_gate() {
    local recovery="$1" pause="$2"
    if [[ "${recovery}" == "f" ]]; then
        return 2
    fi
    if [[ "${recovery}" != "t" ]]; then
        return 2
    fi
    case "${pause}" in
        paused) return 0 ;;
        "not paused"|"pause requested") return 1 ;;
        *) return 2 ;;
    esac
}

n4_recovery_finished() {
    [[ "${1:-}" == "f" ]]
}

# PASS requires physical restore, logical dump restore, pg_amcheck, restored
# snapshot content and an unchanged live cluster. Cleanup failure is separate
# and is applied by the caller.
n4_pass_ready() {
    local content="$1" physical="$2" dump="$3" amcheck="$4" live="$5"
    [[ "${content}" == "ok" && "${physical}" == "ok" && "${dump}" == "ok" \
        && "${amcheck}" == "ok" && "${live}" == "ok" ]]
}
