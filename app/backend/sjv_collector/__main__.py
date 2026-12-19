"""Run the MQTT telegrams collector."""

from __future__ import annotations

import logging
import sys

from sjv_collector.config import CollectorConfigError, load_config
from sjv_collector.runtime import CollectorRuntime, CollectorStartError, install_signal_handlers


def main(argv=None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        config = load_config()
    except CollectorConfigError as exc:
        logging.getLogger("sjv_collector").error("event=config_error error=%s", exc)
        return 2
    runtime = CollectorRuntime(config)
    install_signal_handlers(runtime)
    try:
        runtime.run_forever()
    except CollectorStartError as exc:
        logging.getLogger("sjv_collector").error("event=start_failed error=%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
