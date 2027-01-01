"""Pass encrypted W-MBus telegrams to the pinned decoder.

This package looks up and unwraps a meter AES key. Production decoding
refuses to send that key to an unverified program. JSONL construction
that includes an AES key is an internal detail of the decode layer and
is not part of this public API. Isolated tests are not part of this
production API. It does not dequeue ``decode_queue`` and it does not
store decoded readings. The decode worker remains unimplemented.
"""

from sjv_decode.decode import (
    DecodeError,
    DecodeResult,
    decode_raw_telegram,
)
from sjv_decode.decoder import (
    DECLARED_DECODER_IMAGE,
    DECLARED_DECODER_VERSION,
    PINNED_DECODER_IMAGE,
    PINNED_DECODER_VERSION,
    DecoderIdentity,
    DecoderRun,
    SubprocessDecoder,
)
from sjv_decode.request import telegram_family

__all__ = (
    "DECLARED_DECODER_IMAGE",
    "DECLARED_DECODER_VERSION",
    "DecodeError",
    "DecodeResult",
    "DecoderIdentity",
    "DecoderRun",
    "PINNED_DECODER_IMAGE",
    "PINNED_DECODER_VERSION",
    "SubprocessDecoder",
    "decode_raw_telegram",
    "telegram_family",
)
