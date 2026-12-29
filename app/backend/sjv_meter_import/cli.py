"""Command line for a one-shot meter import. Dry-run is the default."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from sjv_keys.meter_key import APP_KEK_PATH
from sjv_meter_import.db import connect_api, load_database_url
from sjv_meter_import.errors import ImportError
from sjv_meter_import.importer import diagnostic_token, run_import
from sjv_meter_import.keys import load_aes_keys
from sjv_meter_import.manifest import load_manifest

LOGGER = logging.getLogger("sjv_meter_import")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="sjv_meter_import",
        description=(
            "Validate a meter import manifest. Writes only with --apply, "
            "and only as the sjv_api login."
        ),
    )
    parser.add_argument("--manifest", required=True, help="JSON or CSV manifest path")
    parser.add_argument(
        "--aes-keys",
        help="Optional restricted JSON file with AES keys. Never printed.",
    )
    parser.add_argument(
        "--allow-zero-aes-key",
        action="store_true",
        help="Accept an all-zero AES key. Without this flag zeros are rejected.",
    )
    parser.add_argument(
        "--url-file",
        help="Read SJV_DATABASE_URL from a restricted file instead of the environment.",
    )
    parser.add_argument(
        "--kek-path",
        default=APP_KEK_PATH,
        help="Application KEK path used by register_meter when an AES key is present.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate only. This is the default when --apply is absent.",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Register and install after a successful full validation.",
    )
    mode.add_argument(
        "--recover-install",
        action="store_true",
        help=(
            "Install only leftover meters that are already registered without "
            "an installation. Does not register meters and does not retry a "
            "failed install automatically."
        ),
    )
    return parser


def _emit(payload, stream):
    stream.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")


def main(argv=None):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    parser = build_parser()
    args = parser.parse_args(argv)
    write = bool(args.apply)
    recover = bool(args.recover_install)
    conn = None
    try:
        records = load_manifest(args.manifest)
        keys = load_aes_keys(
            args.aes_keys,
            allow_zero_aes_key=args.allow_zero_aes_key,
        )
        LOGGER.info(
            "event=manifest_loaded records=%s aes_key_files=%s mode=%s",
            len(records),
            0 if args.aes_keys is None else 1,
            "recover-install" if recover else ("apply" if write else "dry-run"),
        )
        url = load_database_url(url_file=args.url_file)
        conn = connect_api(url)
        result = run_import(
            conn,
            records,
            keys=keys,
            write=write or recover,
            recover=recover,
            kek_path=args.kek_path,
            login_required=True,
        )
        _emit(result, sys.stdout)
        return 0 if result.get("ok") else 2
    except ImportError as exc:
        LOGGER.error("event=import_failed code=%s", exc.code)
        _emit(
            {
                "ok": False,
                "error": exc.code,
                "detail": exc.detail,
                "mode": (
                    "recover-install" if recover else ("apply" if write else "dry-run")
                ),
            },
            sys.stdout,
        )
        return 2
    except Exception as exc:
        LOGGER.error(
            "event=import_failed code=outcome_unknown diagnostic=%s",
            diagnostic_token(exc),
        )
        _emit(
            {
                "ok": False,
                "error": "outcome_unknown",
                "mode": (
                    "recover-install" if recover else ("apply" if write else "dry-run")
                ),
            },
            sys.stdout,
        )
        return 2
    finally:
        if conn is not None:
            conn.close()
