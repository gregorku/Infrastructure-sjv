#!/usr/bin/env bash
# Test double for: docker run … --entrypoint mosquitto_passwd IMAGE -H sha512-pbkdf2 -U /work/FILE
# Refuses any image other than the exact approved digest pin, missing network/read-only,
# unexpected mounts, -b, -e, or password material on argv.
set -Eeuo pipefail

readonly APPROVED_IMAGE="docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98"

[[ "${1:-}" == "run" ]] || {
    printf '%s\n' "fake-docker-passwd: only the run subcommand is supported" >&2
    exit 2
}
shift

work_host=""
passwd_rel=""
image=""
saw_entrypoint=0
saw_network_none=0
saw_read_only=0
saw_rm=0
expect_hash=0
entrypoint_bin=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --rm)
            saw_rm=1
            shift
            ;;
        --read-only)
            saw_read_only=1
            shift
            ;;
        --network)
            shift
            [[ "${1:-}" == "none" ]] || {
                printf '%s\n' "fake-docker-passwd: --network must be none" >&2
                exit 2
            }
            saw_network_none=1
            shift
            ;;
        --user)
            shift
            [[ $# -gt 0 ]] || exit 2
            shift
            ;;
        --tmpfs)
            shift
            [[ $# -gt 0 ]] || exit 2
            [[ "$1" == /tmp:* ]] || {
                printf '%s\n' "fake-docker-passwd: unexpected --tmpfs value" >&2
                exit 2
            }
            shift
            ;;
        --entrypoint)
            shift
            [[ $# -gt 0 ]] || exit 2
            entrypoint_bin="$1"
            saw_entrypoint=1
            shift
            ;;
        -v)
            shift
            [[ $# -gt 0 ]] || exit 2
            if [[ "$1" == /dev/shm/sjv-dynsec.*:/work:rw ]]; then
                work_host="${1%:/work:rw}"
            else
                printf '%s\n' "fake-docker-passwd: unexpected bind mount (need /dev/shm/sjv-dynsec.*/work:rw)" >&2
                exit 2
            fi
            shift
            ;;
        -e|--env|-e=*|--env=*|--env-file)
            printf '%s\n' "fake-docker-passwd: refusing environment password passing" >&2
            exit 2
            ;;
        -H)
            # Hash algorithm must appear after the image (entrypoint args).
            printf '%s\n' "fake-docker-passwd: -H before image is unexpected" >&2
            exit 2
            ;;
        -U|-b|-c|-D)
            printf '%s\n' "fake-docker-passwd: mosquitto_passwd flag before image is unexpected" >&2
            exit 2
            ;;
        -*)
            printf '%s\n' "fake-docker-passwd: unsupported flag: $1" >&2
            exit 2
            ;;
        *)
            image="$1"
            shift
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    -H)
                        shift
                        [[ "${1:-}" == "sha512-pbkdf2" ]] || exit 2
                        expect_hash=1
                        shift
                        ;;
                    -U)
                        shift
                        passwd_rel="${1:-}"
                        shift
                        ;;
                    -b)
                        printf '%s\n' "fake-docker-passwd: refusing -b (password on argv)" >&2
                        exit 2
                        ;;
                    -e|--env)
                        printf '%s\n' "fake-docker-passwd: refusing environment password passing" >&2
                        exit 2
                        ;;
                    *)
                        printf '%s\n' "fake-docker-passwd: unexpected entrypoint arg: $1" >&2
                        exit 2
                        ;;
                esac
            done
            break
            ;;
    esac
done

[[ "${saw_rm}" -eq 1 ]] || {
    printf '%s\n' "fake-docker-passwd: missing --rm" >&2
    exit 2
}
[[ "${saw_network_none}" -eq 1 ]] || {
    printf '%s\n' "fake-docker-passwd: missing --network none" >&2
    exit 2
}
[[ "${saw_read_only}" -eq 1 ]] || {
    printf '%s\n' "fake-docker-passwd: missing --read-only" >&2
    exit 2
}
[[ "${saw_entrypoint}" -eq 1 && "${entrypoint_bin}" == "/usr/bin/mosquitto_passwd" ]] || {
    printf '%s\n' "fake-docker-passwd: missing mosquitto_passwd entrypoint" >&2
    exit 2
}
[[ "${expect_hash}" -eq 1 ]] || {
    printf '%s\n' "fake-docker-passwd: missing -H sha512-pbkdf2" >&2
    exit 2
}
[[ "${image}" == "${APPROVED_IMAGE}" ]] || {
    printf '%s\n' "fake-docker-passwd: refused image that is not the exact approved pin" >&2
    exit 2
}
[[ -n "${work_host}" && -d "${work_host}" && ! -L "${work_host}" ]] || {
    printf '%s\n' "fake-docker-passwd: work host directory missing" >&2
    exit 2
}
[[ "${passwd_rel}" == /work/* && "${passwd_rel}" != /work/*/* && "${passwd_rel}" != *..* ]] || {
    printf '%s\n' "fake-docker-passwd: unexpected -U path" >&2
    exit 2
}

host_file="${work_host}/${passwd_rel#/work/}"
[[ -f "${host_file}" && ! -L "${host_file}" ]] || {
    printf '%s\n' "fake-docker-passwd: password file missing" >&2
    exit 2
}

if [[ "${SJV_FAKE_DOCKER_FAIL:-0}" == "1" ]]; then
    printf '%s\n' "fake-docker-passwd: forced failure" >&2
    exit 1
fi

tmp="$(mktemp "${host_file}.tmp.XXXXXX")"
awk -F: '
  NF < 2 { exit 2 }
  $2 ~ /^\$7\$/ { print; next }
  {
    user=$1
    printf "%s:$7$1000$fakeSalt%s$fakeHash%s\n", user, user, user
  }
' "${host_file}" > "${tmp}"
mv -f -- "${tmp}" "${host_file}"
chmod 600 "${host_file}"
exit 0
