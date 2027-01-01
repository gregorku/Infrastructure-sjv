"""Stable launcher error codes. Messages never include JSONL or keys."""

from __future__ import annotations


class LauncherError(Exception):
    """Failure whose message is only a stable code."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


CLIENT_UNAUTHORIZED = "client_unauthorized"
LAUNCHER_MODE_REJECTED = "launcher_mode_rejected"
PROTOCOL_INVALID = "protocol_invalid"
PROTOCOL_UNSUPPORTED = "protocol_unsupported"
REQUEST_TOO_LARGE = "request_too_large"
LAUNCHER_UNAVAILABLE = "launcher_unavailable"
DOCKER_UNAVAILABLE = "docker_unavailable"
IMAGE_IDENTITY_UNAPPROVED = "image_identity_unapproved"
CANDIDATE_IDENTITY_MISSING = "candidate_identity_missing"
IMAGE_MISSING = "image_missing"
IMAGE_IDENTITY_MISMATCH = "image_identity_mismatch"
CONTAINER_CONFIG_REJECTED = "container_config_rejected"
CONCURRENCY_LIMITED = "concurrency_limited"
DECODER_FAILED = "decoder_failed"
DECODER_TIMEOUT = "decoder_timeout"
DECODER_OUTPUT_TOO_LARGE = "decoder_output_too_large"
INVALID_DECODER_OUTPUT = "invalid_decoder_output"
DECODE_FAILED = "decode_failed"
CONNECTION_LOST = "connection_lost"
