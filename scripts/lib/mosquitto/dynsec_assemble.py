#!/usr/bin/env python3
# Assemble SJV Dynamic Security JSON and prepare mosquitto_passwd -U input.
# Never prints passwords, hashes, or JSON document contents on failure.
"""Helpers for M1.2b dynsec bootstrap.

Subcommands:
  write-plain   Write username:password lines for mosquitto_passwd -U.
  assemble      Build the final dynsec JSON from a hashed password file.
  parse-hashes  Extract username -> $7$... map from a mosquitto password file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dynsec_validate import (
    EXPECTED_ROLE_ACLS,
    ROLE_ADMIN,
    ROLE_COLLECTOR,
    ROLE_ESP,
    ROLE_HEALTH,
    REQUIRED_ROLES,
)


class AssembleError(Exception):
    """Safe error: message must never include secrets."""


def _reject_passwd_token(label: str, value: str) -> None:
    if not value:
        raise AssembleError(f"{label} must not be empty.")
    if "\n" in value or "\r" in value:
        raise AssembleError(f"{label} must not contain a newline.")
    if ":" in value:
        raise AssembleError(
            f"{label} must not contain ':' (incompatible with mosquitto_passwd -U)."
        )


def _secure_write_bytes(path: Path, data: bytes, *, exclusive: bool) -> None:
    """Write bytes with mode 0600, O_NOFOLLOW, and fsync.

    Never resolves the final path component through a symlink before open.
    exclusive=True uses O_EXCL (reject any existing path).
    exclusive=False truncates an existing regular file only (for mktemp staging).
    """
    raw = os.fspath(path)
    if os.path.lexists(raw) and os.path.islink(raw):
        raise AssembleError(f"Refusing symlink: {path}")
    if exclusive and os.path.lexists(raw):
        raise AssembleError(f"Refusing to overwrite existing path: {path}")
    if not exclusive and os.path.lexists(raw) and not os.path.isfile(raw):
        raise AssembleError(f"Refusing non-regular output path: {path}")
    flags = os.O_WRONLY | os.O_NOFOLLOW
    if exclusive:
        flags |= os.O_CREAT | os.O_EXCL
    else:
        # Staging file from mktemp already exists as a regular file.
        flags |= os.O_CREAT | os.O_TRUNC
    try:
        fd = os.open(raw, flags, 0o600)
    except OSError as exc:
        raise AssembleError("Unable to open output file safely.") from exc
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def write_plain_file(path: Path, pairs: list[tuple[str, str]]) -> None:
    """Write mode-0600 username:password lines. Does not print secrets."""
    if not pairs:
        raise AssembleError("No username/password pairs to write.")
    lines: list[str] = []
    seen: set[str] = set()
    for username, password in pairs:
        _reject_passwd_token("username", username)
        _reject_passwd_token("password", password)
        if username in seen:
            raise AssembleError(f"Duplicate username {username!r}.")
        seen.add(username)
        lines.append(f"{username}:{password}\n")
    data = "".join(lines).encode("utf-8")
    _secure_write_bytes(path, data, exclusive=True)


def parse_hashed_passwd_file(
    path: Path, expected_usernames: list[str]
) -> dict[str, str]:
    """Parse username:$7$... lines for exactly the expected operational accounts."""
    if path.is_symlink():
        raise AssembleError(f"Refusing symlink: {path}")
    if not path.is_file():
        raise AssembleError(f"Missing password file: {path}")
    if len(expected_usernames) != 3 or len(set(expected_usernames)) != 3:
        raise AssembleError("Exactly three distinct operational accounts are required.")
    expected = set(expected_usernames)
    raw = path.read_bytes()
    if not raw:
        raise AssembleError("Hashed password file is empty.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AssembleError("Hashed password file is not valid UTF-8.") from exc
    out: dict[str, str] = {}
    for index, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if ":" not in line:
            raise AssembleError(f"Corrupt password file at line {index}.")
        username, encoded = line.split(":", 1)
        username = username.strip()
        encoded = encoded.strip()
        _reject_passwd_token("username", username)
        if username not in expected:
            raise AssembleError(
                f"Unexpected account {username!r} in password file."
            )
        if not encoded.startswith("$7$"):
            raise AssembleError(
                f"Hash for user {username!r} does not start with $7$ "
                f"(sha512-pbkdf2 required)."
            )
        if ":" in encoded or " " in encoded or encoded.startswith("set_"):
            raise AssembleError(f"Hash for user {username!r} looks invalid.")
        if username in out:
            raise AssembleError(f"Duplicate username {username!r} in password file.")
        out[username] = encoded
    if set(out) != expected:
        missing = sorted(expected - set(out))
        if missing:
            raise AssembleError(f"Missing account(s) in password file: {missing!r}.")
        raise AssembleError("Password file account set does not match expectation.")
    return out


def _role_acls(role: str) -> list[dict[str, object]]:
    entries = sorted(EXPECTED_ROLE_ACLS[role])
    return [{"acltype": acltype, "topic": topic, "allow": True} for acltype, topic in entries]


def build_dynsec_document(
    clients: list[tuple[str, str, str]],
) -> dict[str, object]:
    """clients: list of (username, role, encoded_password)."""
    if len(clients) != 3:
        raise AssembleError("Exactly three operational clients are required.")
    roles_needed = {ROLE_ADMIN, ROLE_COLLECTOR, ROLE_HEALTH}
    seen_users: set[str] = set()
    seen_roles: set[str] = set()
    client_objs: list[dict[str, object]] = []
    for username, role, encoded in clients:
        _reject_passwd_token("username", username)
        if username in seen_users:
            raise AssembleError(f"Duplicate client {username!r}.")
        seen_users.add(username)
        if role not in roles_needed:
            raise AssembleError(f"Unexpected operational role {role!r}.")
        if role in seen_roles:
            raise AssembleError(f"Duplicate role assignment {role!r}.")
        seen_roles.add(role)
        if not isinstance(encoded, str) or not encoded.startswith("$7$"):
            raise AssembleError(
                f"encoded_password for {username!r} must be a $7$ sha512-pbkdf2 hash."
            )
        client_objs.append(
            {
                "username": username,
                "roles": [{"rolename": role}],
                "encoded_password": encoded,
            }
        )
    if seen_roles != roles_needed:
        missing = sorted(roles_needed - seen_roles)
        raise AssembleError(f"Missing operational roles: {missing!r}.")

    roles_out: list[dict[str, object]] = []
    for role in REQUIRED_ROLES:
        roles_out.append({"rolename": role, "acls": _role_acls(role)})

    return {
        "defaultACLAccess": {
            "publishClientSend": False,
            "publishClientReceive": False,
            "subscribe": False,
            "unsubscribe": False,
        },
        "roles": roles_out,
        "clients": client_objs,
        "groups": [],
    }


def write_json_file(path: Path, document: dict[str, object]) -> None:
    data = (json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    # Staging uses a pre-created mktemp regular file; truncate in place with
    # O_NOFOLLOW so a swapped-in symlink cannot be followed.
    _secure_write_bytes(path, data, exclusive=False)


def _cmd_write_plain(args: argparse.Namespace) -> int:
    usernames = list(args.username)
    # Split only on LF so CR inside a password is preserved and rejected below.
    raw = sys.stdin.buffer.read()
    parts = raw.split(b"\n")
    if parts and parts[-1] == b"":
        parts = parts[:-1]
    try:
        passwords = [part.decode("utf-8") for part in parts]
    except UnicodeDecodeError as exc:
        raise AssembleError("Password input is not valid UTF-8.") from exc
    if len(passwords) != len(usernames):
        raise AssembleError(
            f"Expected {len(usernames)} password line(s) on stdin, got {len(passwords)}."
        )
    write_plain_file(Path(args.out), list(zip(usernames, passwords, strict=True)))
    return 0


def _cmd_parse_hashes(args: argparse.Namespace) -> int:
    mapping = parse_hashed_passwd_file(
        Path(args.passwd_file), list(args.username)
    )
    # Machine-readable for the shell helper; values are hashes, not plaintext.
    json.dump(mapping, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


def _cmd_assemble(args: argparse.Namespace) -> int:
    clients_spec: list[tuple[str, str]] = []
    usernames: list[str] = []
    for item in args.client:
        # kind=username where kind selects the role.
        if "=" not in item:
            raise AssembleError("Invalid --client; use kind=username.")
        kind, username = item.split("=", 1)
        role = {
            "admin": ROLE_ADMIN,
            "collector": ROLE_COLLECTOR,
            "healthcheck": ROLE_HEALTH,
        }.get(kind)
        if role is None:
            raise AssembleError(f"Unknown client kind {kind!r}.")
        clients_spec.append((username, role))
        usernames.append(username)
    hashes = parse_hashed_passwd_file(Path(args.passwd_file), usernames)
    clients: list[tuple[str, str, str]] = [
        (username, role, hashes[username]) for username, role in clients_spec
    ]
    # Ensure esp-device role exists in the document even with no ESP clients.
    _ = ROLE_ESP
    document = build_dynsec_document(clients)
    write_json_file(Path(args.out), document)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assemble SJV Mosquitto dynsec JSON.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plain = sub.add_parser("write-plain", help="Write username:password for -U.")
    p_plain.add_argument("--out", required=True)
    p_plain.add_argument(
        "--username",
        action="append",
        required=True,
        help="Username in the same order as password lines on stdin.",
    )
    p_plain.set_defaults(func=_cmd_write_plain)

    p_parse = sub.add_parser("parse-hashes", help="Parse hashed mosquitto_passwd file.")
    p_parse.add_argument("--passwd-file", required=True)
    p_parse.add_argument(
        "--username",
        action="append",
        required=True,
        help="Expected username (exactly three distinct operational accounts).",
    )
    p_parse.set_defaults(func=_cmd_parse_hashes)

    p_asm = sub.add_parser("assemble", help="Build dynsec JSON from hashed passwd file.")
    p_asm.add_argument("--passwd-file", required=True)
    p_asm.add_argument("--out", required=True)
    p_asm.add_argument(
        "--client",
        action="append",
        required=True,
        metavar="KIND=USERNAME",
        help="Operational client mapping (admin|collector|healthcheck)=username.",
    )
    p_asm.set_defaults(func=_cmd_assemble)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except AssembleError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
