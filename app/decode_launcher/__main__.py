"""Start the host launcher or the root helper. Does not start services."""

from __future__ import annotations

import argparse
import os
import sys

from decode_launcher import ALLOWED_MODES
from decode_launcher.errors import LauncherError
from decode_launcher.helper import serve_helper
from decode_launcher.launcher import Launcher, default_engine, require_process_identity
from decode_launcher.policy import policy_for_mode


def main(argv=None):
    parser = argparse.ArgumentParser(prog="decode_launcher")
    sub = parser.add_subparsers(dest="command", required=True)

    launcher = sub.add_parser("launcher")
    launcher.add_argument("--mode", required=True, choices=sorted(ALLOWED_MODES))
    sub.add_parser("helper")

    args = parser.parse_args(argv)
    if args.command == "helper":
        if os.geteuid() != 0:
            print("decode helper must run as root", file=sys.stderr)
            return 1
        serve_helper()
        return 0

    policy = policy_for_mode(args.mode)
    try:
        require_process_identity(policy)
    except LauncherError:
        print("launcher process identity does not match the mode policy", file=sys.stderr)
        return 1
    service = Launcher(
        mode=args.mode,
        engine=default_engine(args.mode),
        policy=policy,
        require_runtime_guard=True,
    )
    service.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
