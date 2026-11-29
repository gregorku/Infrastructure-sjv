-- R37-O1: content_mismatch is a terminal ingest_receipts.status.
-- ingest_message_keys.outcome is unchanged (mismatch must not be stored there).

ALTER TABLE ingest_receipts DROP CONSTRAINT ck_ingest_receipts_status;

ALTER TABLE ingest_receipts ADD CONSTRAINT ck_ingest_receipts_status CHECK (
    status IN (
        'new_telegram',
        'duplicate',
        'probable_duplicate',
        'needs_review',
        'duplicate_delivery',
        'content_mismatch',
        'uncertain',
        'id_collision',
        'suspect_replay',
        'unknown_meter',
        'unknown_device',
        'crc_error',
        'invalid',
        'too_old',
        'accepted',
        'unresolved',
        'conflict'
    )
);

RESET ROLE;
