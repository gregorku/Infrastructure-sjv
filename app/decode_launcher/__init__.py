"""Host decode launcher. Not a production worker and not a Docker proxy.

The launcher process has no Docker socket. Decode containers are created
only through the closed root helper. JSONL stays in memory and goes only
to container stdin.
"""

PROTOCOL = "sjv-decode/1"
MODE_PRODUCTION = "production"
MODE_OFFLINE = "offline-validation"
ALLOWED_MODES = frozenset((MODE_PRODUCTION, MODE_OFFLINE))
