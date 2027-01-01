"""Tables from docs/database-design.md for the ingest migration.

Names follow the SQLAlchemy naming convention requested in that document.
Partitions, triggers and grants are applied by the migration after these tables.
"""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Interval,
    LargeBinary,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import CHAR, CITEXT, ExcludeConstraint, INET, JSONB, TSTZRANGE
from sqlalchemy.schema import conv

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)

TZ = DateTime(timezone=True)


def _id():
    return Column("id", BigInteger, Identity(always=False), primary_key=True)


def _enum(name, values):
    quoted = ", ".join("'" + value + "'" for value in values)
    return CheckConstraint(f"{name} IN ({quoted})", name=name)


source_streams = Table(
    "source_streams",
    metadata,
    _id(),
    Column("code", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("description", Text),
    _enum("kind", ("radio", "vendor_decoded", "manual", "import")),
    Index("uq_source_streams_code", "code", unique=True),
)

# R31 kmenová data — created by revisions 0012+.
buildings = Table(
    "buildings",
    metadata,
    _id(),
    Column("name", Text, nullable=False),
    Column("street", Text),
    Column("city", Text),
    Column("postal_code", Text),
    Column("deleted_at", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("updated_at", TZ, nullable=False, server_default=text("now()")),
)

building_entrances = Table(
    "building_entrances",
    metadata,
    _id(),
    Column("entrance_number", Text, nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("updated_at", TZ, nullable=False, server_default=text("now()")),
    Column("deleted_at", TZ),
    Column(
        "has_apartment_assignment",
        Boolean,
        nullable=False,
        server_default=text("false"),
    ),
    CheckConstraint("btrim(entrance_number) <> ''", name="entrance_number"),
    Index("uq_building_entrances_number", "entrance_number", unique=True),
)

apartments = Table(
    "apartments",
    metadata,
    _id(),
    Column("building_id", BigInteger, ForeignKey("buildings.id"), nullable=False),
    Column("entrance_id", BigInteger, ForeignKey("building_entrances.id")),
    Column("unit_number", Text, nullable=False),
    Column("floor", Integer),
    Column("note", Text),
    Column("deleted_at", TZ),
    Index(
        "uq_apartments_building_unit_unmapped",
        "building_id",
        "unit_number",
        unique=True,
        postgresql_where=text("entrance_id IS NULL"),
    ),
    Index(
        "uq_apartments_entrance_unit_partial",
        "entrance_id",
        "unit_number",
        unique=True,
        postgresql_where=text("entrance_id IS NOT NULL"),
    ),
)

apartment_entrance_map = Table(
    "apartment_entrance_map",
    metadata,
    Column("apartment_id", BigInteger, ForeignKey("apartments.id"), primary_key=True),
    Column(
        "entrance_number",
        Text,
        ForeignKey("building_entrances.entrance_number"),
        nullable=False,
    ),
    Column("mapped_at", TZ, nullable=False, server_default=text("now()")),
    Column("mapped_by", Text, nullable=False),
    Column("note", Text),
    CheckConstraint("btrim(mapped_by) <> ''", name="mapped_by"),
)

# Minimal users for R31 FKs (created_by). Full RBAC/membership is later.
users = Table(
    "users",
    metadata,
    _id(),
    Column("email", CITEXT, nullable=False),
    Column("display_name", Text),
    Column("password_hash", Text),
    Column("status", Text, nullable=False),
    Column("mfa_totp_secret_enc", LargeBinary),
    Column("mfa_enabled", Boolean, nullable=False, server_default=text("false")),
    Column("failed_login_count", Integer, nullable=False, server_default=text("0")),
    Column("locked_until", TZ),
    Column("last_login_at", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    _enum("status", ("invited", "active", "disabled", "anonymized")),
    Index("uq_users_email", "email", unique=True),
)

meters = Table(
    "meters",
    metadata,
    _id(),
    Column("manufacturer_code", CHAR(3)),
    Column("wmbus_id", CHAR(8)),
    Column("wmbus_version", SmallInteger),
    Column("wmbus_type", SmallInteger),
    Column("meter_key", LargeBinary),
    Column("driver", Text),
    Column("model", Text),
    Column("medium", Text),
    Column("primary_register", Text),
    Column("unit", Text),
    Column("aes_key_fingerprint", Text),
    Column("dedup_window", Interval),
    Column("max_flow_per_hour", Numeric),
    Column("status", Text),
    Column("note", Text),
    _enum("medium", ("cold_water", "hot_water", "heat", "heat_cost_allocator")),
    _enum("status", ("active", "retired")),
    Index("uq_meters_meter_key", "meter_key", unique=True),
    Index(
        "uq_meters_wmbus_id",
        "wmbus_id",
        unique=True,
        postgresql_where=text("wmbus_id IS NOT NULL"),
    ),
)

meter_aes_keys = Table(
    "meter_aes_keys",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("aes_key_enc", LargeBinary, nullable=False),
    Column("valid_from", TZ),
    Column("valid_to", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("validity_certainty", Text, nullable=False),
    Column("validity_origin", Text, nullable=False),
    Column("previous_key_id", BigInteger, ForeignKey("meter_aes_keys.id")),
    Column("replay_mac", LargeBinary),
    _enum("validity_certainty", ("documented", "undocumented")),
    _enum("validity_origin", ("register", "rotate", "migrated", "documented")),
    CheckConstraint(
        "octet_length(aes_key_enc) IN (45, 61) AND get_byte(aes_key_enc, 0) = 1",
        name="envelope",
    ),
    CheckConstraint(
        "replay_mac IS NULL OR octet_length(replay_mac) = 32",
        name="replay_mac",
    ),
    CheckConstraint(
        "("
        "validity_certainty = 'documented' AND valid_from IS NOT NULL"
        ") OR ("
        "validity_certainty = 'undocumented' AND valid_from IS NULL AND valid_to IS NULL"
        ")",
        name="validity_shape",
    ),
    CheckConstraint(
        "valid_to IS NULL OR (valid_from IS NOT NULL AND valid_from < valid_to)",
        name="valid_range",
    ),
    Index(
        "uq_meter_aes_keys_open",
        "meter_id",
        unique=True,
        postgresql_where=text("valid_to IS NULL"),
    ),
    Index("ix_meter_aes_keys_meter_valid_from", "meter_id", "valid_from"),
    ExcludeConstraint(
        ("meter_id", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        name="ex_meter_aes_keys_documented_overlap",
        where=text("validity_certainty = 'documented'"),
    ),
)

meter_external_ids = Table(
    "meter_external_ids",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("source_stream_id", BigInteger, ForeignKey("source_streams.id"), nullable=False),
    Column("external_id", Text, nullable=False),
    Index("uq_meter_external_ids_stream_external", "source_stream_id", "external_id", unique=True),
)

meter_installations = Table(
    "meter_installations",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("apartment_id", BigInteger, ForeignKey("apartments.id"), nullable=False),
    Column("location", Text),
    Column("display_name", Text),
    Column("display_order", SmallInteger),
    Column("installed_at", TZ, nullable=False),
    Column("removed_at", TZ),
    Column("initial_value", Numeric(18, 6)),
    Column("final_value", Numeric(18, 6)),
    Column("reason", Text, nullable=False),
    Column("seal_number", Text),
    Column("created_by", BigInteger, ForeignKey("users.id")),
    CheckConstraint(
        "removed_at IS NULL OR removed_at > installed_at",
        name="removed_after_installed",
    ),
    CheckConstraint(
        "display_name IS NULL OR display_name ~ '[^[:space:]]'",
        name=conv("ck_meter_installations_display_name"),
    ),
    CheckConstraint(
        "display_order IS NULL OR display_order > 0",
        name=conv("ck_meter_installations_display_order"),
    ),
    Index(
        "uq_meter_installations_open_apartment_display_order",
        "apartment_id",
        "display_order",
        unique=True,
        postgresql_where=text("removed_at IS NULL AND display_order IS NOT NULL"),
    ),
    ExcludeConstraint(
        ("meter_id", "="),
        (text("tstzrange(installed_at, removed_at, '[)')"), "&&"),
        using="gist",
        name="ex_meter_installations_meter_overlap",
    ),
)

meter_replacement_events = Table(
    "meter_replacement_events",
    metadata,
    _id(),
    Column("performed_at", TZ, nullable=False),
    Column("performed_by", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column(
        "old_installation_id",
        BigInteger,
        ForeignKey("meter_installations.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "new_installation_id",
        BigInteger,
        ForeignKey("meter_installations.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("note", Text),
    Column("created_by", BigInteger, ForeignKey("users.id"), nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    CheckConstraint(
        "old_installation_id <> new_installation_id",
        name="distinct_installations",
    ),
    Index("uq_meter_replacement_events_old", "old_installation_id", unique=True),
    Index("uq_meter_replacement_events_new", "new_installation_id", unique=True),
)

meter_verifications = Table(
    "meter_verifications",
    metadata,
    _id(),
    Column(
        "meter_id",
        BigInteger,
        ForeignKey("meters.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("verification_type", Text, nullable=False),
    Column("performed_at", Date, nullable=False),
    Column("valid_from", Date),
    Column("valid_until", Date),
    Column("result", Text, nullable=False),
    Column("provider", Text),
    Column("note", Text),
    Column("created_by", BigInteger, ForeignKey("users.id"), nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    _enum("verification_type", ("verification", "calibration", "inspection")),
    _enum("result", ("passed", "failed", "not_assessed")),
    CheckConstraint(
        "valid_until IS NULL OR valid_from IS NOT NULL",
        name="valid_until_needs_from",
    ),
    CheckConstraint(
        "valid_until IS NULL OR valid_until >= valid_from",
        name="valid_until_after_from",
    ),
    Index(
        "ix_meter_verifications_meter_type_performed",
        "meter_id",
        "verification_type",
        "performed_at",
    ),
    Index(
        "ix_meter_verifications_valid_until",
        "valid_until",
        postgresql_where=text("valid_until IS NOT NULL"),
    ),
)

devices = Table(
    "devices",
    metadata,
    _id(),
    Column("code", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("vendor", Text),
    Column("model", Text),
    Column("hardware_revision", Text),
    Column("adapter", Text),
    Column("source_stream_id", BigInteger, ForeignKey("source_streams.id")),
    Column("status", Text, nullable=False),
    Column("last_seen_at", TZ),
    Column("last_ip", Text),
    Column("clock_offset_ms", Integer),
    Column("clock_checked_at", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    _enum("kind", ("esp32", "concentrator", "import_channel")),
    _enum("status", ("active", "disabled", "revoked")),
    Index("uq_devices_code", "code", unique=True),
)

device_external_ids = Table(
    "device_external_ids",
    metadata,
    _id(),
    Column("device_id", BigInteger, ForeignKey("devices.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("value", Text, nullable=False),
    Column("valid_from", TZ, nullable=False),
    Column("valid_to", TZ),
    Column("origin", Text, nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    _enum("kind", ("imsi", "imei", "iccid", "serial", "platform_id", "mqtt_client_id", "mac", "esp_instance", "other")),
    _enum("origin", ("admin", "heartbeat", "api", "import", "collector")),
    ExcludeConstraint(
        ("device_id", "="),
        ("kind", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        where=text("kind IN ('imsi', 'imei', 'iccid', 'esp_instance')"),
        using="gist",
        name="ex_device_external_ids_active_kind",
    ),
    Index(
        "uq_device_external_ids_active_value",
        "kind",
        "value",
        unique=True,
        postgresql_where=text("valid_to IS NULL"),
    ),
)

device_firmware_history = Table(
    "device_firmware_history",
    metadata,
    _id(),
    Column("device_id", BigInteger, ForeignKey("devices.id"), nullable=False),
    Column("firmware_version", Text, nullable=False),
    Column("valid_from", TZ, nullable=False),
    Column("valid_to", TZ),
    Column("origin", Text, nullable=False),
    _enum("origin", ("heartbeat", "api", "admin")),
    ExcludeConstraint(
        ("device_id", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        name="ex_device_firmware_history_span",
    ),
)

device_capabilities = Table(
    "device_capabilities",
    metadata,
    _id(),
    Column("device_id", BigInteger, ForeignKey("devices.id"), nullable=False),
    Column("capability", Text, nullable=False),
    Column("detail", JSONB),
    Column("valid_from", TZ, nullable=False),
    Column("valid_to", TZ),
    Column("origin", Text, nullable=False),
    _enum("capability", ("mqtt", "udp_dtls", "https", "platform_api", "raw_wmbus", "decoded_json", "csv", "fragmentation")),
    _enum("origin", ("admin", "observed", "vendor_doc")),
    ExcludeConstraint(
        ("device_id", "="),
        ("capability", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        name="ex_device_capabilities_span",
    ),
)

device_credentials = Table(
    "device_credentials",
    metadata,
    _id(),
    Column("device_id", BigInteger, ForeignKey("devices.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("secret_hash", Text),
    Column("cert_fingerprint", Text),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("revoked_at", TZ),
    _enum("kind", ("mqtt_password", "api_token", "client_cert", "dtls_psk")),
)

device_boots = Table(
    "device_boots",
    metadata,
    Column("device_id", BigInteger, ForeignKey("devices.id"), primary_key=True),
    Column("instance_id", Text, primary_key=True),
    Column("boot_counter", Integer, primary_key=True),
    Column("epoch_est", TZ),
    Column("epoch_uncertainty_ms", Integer),
    Column("first_seen_at", TZ),
    Column("last_seen_at", TZ),
)

ingest_endpoints = Table(
    "ingest_endpoints",
    metadata,
    _id(),
    Column("code", Text, nullable=False),
    Column("transport", Text, nullable=False),
    Column("adapter", Text),
    Column("status", Text, nullable=False),
    Column("max_payload_bytes", Integer),
    Column("max_batch_items", Integer),
    Column("config", JSONB),
    Column("description", Text),
    _enum("transport", ("mqtt", "https", "udp_dtls", "platform_api", "file_import")),
    _enum("status", ("planned", "active", "disabled")),
    Index("uq_ingest_endpoints_code", "code", unique=True),
)

endpoint_credentials = Table(
    "endpoint_credentials",
    metadata,
    _id(),
    Column("endpoint_id", BigInteger, ForeignKey("ingest_endpoints.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("storage", Text, nullable=False),
    Column("secret_hash", Text),
    Column("secret_enc", LargeBinary),
    Column("cert_fingerprint", Text),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("revoked_at", TZ),
    _enum("kind", ("bearer", "basic", "client_cert", "dtls_psk")),
    _enum("storage", ("hash", "kek_enc")),
    CheckConstraint(
        "(kind IN ('bearer', 'basic') AND storage = 'hash' "
        "AND secret_hash IS NOT NULL AND secret_enc IS NULL AND cert_fingerprint IS NULL) "
        "OR (kind = 'client_cert' AND storage = 'hash' "
        "AND cert_fingerprint IS NOT NULL AND secret_hash IS NULL AND secret_enc IS NULL) "
        "OR (kind = 'dtls_psk' AND storage = 'kek_enc' "
        "AND secret_enc IS NOT NULL AND secret_hash IS NULL AND cert_fingerprint IS NULL)",
        name="kind_storage",
    ),
)

ingest_sources = Table(
    "ingest_sources",
    metadata,
    _id(),
    Column("code", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("msg_key_scope", Text, nullable=False, server_default=text("'transport'")),
    Column("device_id", BigInteger, ForeignKey("devices.id")),
    Column("endpoint_id", BigInteger, ForeignKey("ingest_endpoints.id")),
    _enum("kind", ("device", "platform", "import")),
    _enum("msg_key_scope", ("transport", "device")),
    CheckConstraint(
        "(kind = 'device' AND device_id IS NOT NULL AND endpoint_id IS NULL) "
        "OR (kind <> 'device' AND device_id IS NULL AND endpoint_id IS NOT NULL)",
        name="kind_target",
    ),
    Index("uq_ingest_sources_code", "code", unique=True),
    Index(
        "uq_ingest_sources_device",
        "device_id",
        unique=True,
        postgresql_where=text("kind = 'device'"),
    ),
    Index(
        "uq_ingest_sources_endpoint",
        "endpoint_id",
        unique=True,
        postgresql_where=text("kind <> 'device'"),
    ),
)

_month = "partition_month = date_trunc('month', {column} AT TIME ZONE 'UTC')::date"

ingest_payloads = Table(
    "ingest_payloads",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), nullable=False),
    Column("endpoint_id", BigInteger, ForeignKey("ingest_endpoints.id")),
    Column("device_id", BigInteger, ForeignKey("devices.id")),
    Column("transport", Text, nullable=False),
    Column("received_at", TZ, nullable=False),
    Column("content_kind", Text, nullable=False),
    Column("mqtt_topic", Text),
    Column("payload", LargeBinary, nullable=False),
    Column("payload_sha256", LargeBinary),
    Column("size_bytes", Integer),
    Column("origin", Text, nullable=False),
    Column("fragment_set_id", BigInteger),
    Column("metadata", JSONB),
    CheckConstraint(_month.format(column="received_at"), name="partition_month"),
    _enum("transport", ("mqtt", "https", "udp_dtls", "platform_api", "file_import")),
    _enum("content_kind", ("wmbus_batch", "wmbus_frame", "json", "csv", "udp_datagram", "api_response", "opaque")),
    _enum("origin", ("received", "assembled")),
    postgresql_partition_by="RANGE (partition_month)",
)

ingest_payload_items = Table(
    "ingest_payload_items",
    metadata,
    Column("partition_month", Date, primary_key=True),
    Column("payload_id", BigInteger, primary_key=True),
    Column("payload_partition_month", Date, nullable=False),
    Column("item_index", Integer, primary_key=True),
    Column("original", LargeBinary, nullable=False),
    Column("message_kind", Text),
    Column("msg_key", Text),
    Column("msg_key_namespace", Text),
    Column("proof_basis", Text),
    Column("identifier_proven", Boolean, nullable=False, server_default=text("false")),
    Column("rx_instance_id", Text),
    Column("rx_boot", BigInteger),
    Column("rx_uptime_ms", Numeric(20, 0)),
    Column("device_rx_unix_ms", Numeric(20, 0)),
    Column("age_ms", Numeric(20, 0)),
    Column("tx_instance_id", Text),
    Column("tx_boot", BigInteger),
    Column("tx_uptime_ms", Numeric(20, 0)),
    Column("tx_at", TZ),
    Column("frame_original", LargeBinary),
    Column("frame_format", Text),
    Column("crc_included", Boolean),
    Column("rssi", Integer),
    Column("group_key", Text),
    Column("fragment_index", Integer),
    Column("source_message_ref", Text),
    Column("external_message_id", Text),
    CheckConstraint("item_index >= 0", name="item_index"),
    CheckConstraint("payload_partition_month = partition_month", name="payload_month"),
    CheckConstraint(
        "proof_basis IS NULL OR ("
        "proof_basis = 'esp_queue_v1' AND "
        "msg_key IS NOT NULL AND btrim(msg_key) <> '' AND "
        "msg_key_namespace IS NOT NULL AND btrim(msg_key_namespace) <> '')",
        name="proof_basis",
    ),
    CheckConstraint(
        "rx_boot IS NULL OR (rx_boot >= 0 AND rx_boot <= 4294967295)",
        name="rx_boot",
    ),
    CheckConstraint(
        "rx_uptime_ms IS NULL OR ("
        "rx_uptime_ms >= 0 AND rx_uptime_ms <= 18446744073709551615)",
        name="rx_uptime_ms",
    ),
    CheckConstraint(
        "device_rx_unix_ms IS NULL OR ("
        "device_rx_unix_ms >= 0 AND device_rx_unix_ms <= 18446744073709551615)",
        name="device_rx_unix_ms",
    ),
    CheckConstraint(
        "age_ms IS NULL OR ("
        "age_ms >= 0 AND age_ms <= 18446744073709551615)",
        name="age_ms",
    ),
    CheckConstraint(
        "tx_boot IS NULL OR (tx_boot >= 0 AND tx_boot <= 4294967295)",
        name="tx_boot",
    ),
    CheckConstraint(
        "tx_uptime_ms IS NULL OR ("
        "tx_uptime_ms >= 0 AND tx_uptime_ms <= 18446744073709551615)",
        name="tx_uptime_ms",
    ),
    ForeignKeyConstraint(
        ["payload_id", "payload_partition_month"],
        ["ingest_payloads.id", "ingest_payloads.partition_month"],
    ),
    postgresql_partition_by="RANGE (partition_month)",
)

ingest_receipts = Table(
    "ingest_receipts",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("server_received_at", TZ, nullable=False),
    Column("payload_id", BigInteger, nullable=False),
    Column("payload_partition_month", Date, nullable=False),
    Column("content_hash", LargeBinary, nullable=False),
    Column("item_index", Integer, nullable=False),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), nullable=False),
    Column("endpoint_id", BigInteger, ForeignKey("ingest_endpoints.id")),
    Column("device_id", BigInteger, ForeignKey("devices.id")),
    Column("device_attribution", Text),
    Column("message_kind", Text),
    Column("msg_key", Text),
    Column("msg_key_namespace", Text),
    Column("external_message_id", Text),
    Column("transport", Text),
    Column("device_rx_unix_ms", Numeric(20, 0)),
    Column("rx_instance_id", Text),
    Column("rx_boot", BigInteger),
    Column("rx_uptime_ms", Numeric(20, 0)),
    Column("age_ms", Numeric(20, 0)),
    Column("tx_at", TZ),
    Column("tx_uptime_ms", Numeric(20, 0)),
    Column("captured_at_est", TZ),
    Column("time_source", Text),
    Column("time_uncertainty_ms", Integer),
    Column("time_flags", ARRAY(Text)),
    Column("rssi", Integer),
    Column("frame_format", Text),
    Column("original_frame", LargeBinary),
    Column("fragment_set_id", BigInteger),
    Column("raw_telegram_id", BigInteger),
    Column("raw_partition_month", Date),
    Column("decoded_observation_id", BigInteger),
    Column("decoded_partition_month", Date),
    Column("status", Text, nullable=False),
    Index(
        "ix_ingest_receipts_raw_telegram_id",
        "raw_telegram_id",
        "raw_partition_month",
    ),
    CheckConstraint(_month.format(column="server_received_at"), name="partition_month"),
    CheckConstraint("payload_partition_month = partition_month", name="payload_month"),
    CheckConstraint(
        "rx_boot IS NULL OR (rx_boot >= 0 AND rx_boot <= 4294967295)",
        name="rx_boot",
    ),
    CheckConstraint(
        "rx_uptime_ms IS NULL OR ("
        "rx_uptime_ms >= 0 AND rx_uptime_ms <= 18446744073709551615)",
        name="rx_uptime_ms",
    ),
    CheckConstraint(
        "device_rx_unix_ms IS NULL OR ("
        "device_rx_unix_ms >= 0 AND device_rx_unix_ms <= 18446744073709551615)",
        name="device_rx_unix_ms",
    ),
    CheckConstraint(
        "age_ms IS NULL OR ("
        "age_ms >= 0 AND age_ms <= 18446744073709551615)",
        name="age_ms",
    ),
    CheckConstraint(
        "tx_uptime_ms IS NULL OR ("
        "tx_uptime_ms >= 0 AND tx_uptime_ms <= 18446744073709551615)",
        name="tx_uptime_ms",
    ),
    _enum("device_attribution", ("authenticated", "mapped", "unattributed")),
    _enum("message_kind", ("raw_wmbus", "decoded", "event", "heartbeat", "telemetry", "import_row")),
    _enum("transport", ("mqtt", "https", "udp_dtls", "platform_api", "file_import")),
    _enum("time_source", ("boot_epoch", "device_clock", "server_only")),
    _enum(
        "status",
        (
            "new_telegram",
            "duplicate",
            "probable_duplicate",
            "needs_review",
            "duplicate_delivery",
            "content_mismatch",
            "uncertain",
            "id_collision",
            "suspect_replay",
            "unknown_meter",
            "unknown_device",
            "crc_error",
            "invalid",
            "too_old",
            "accepted",
            "unresolved",
            "conflict",
        ),
    ),
    postgresql_partition_by="RANGE (partition_month)",
)

ingest_message_keys = Table(
    "ingest_message_keys",
    metadata,
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), primary_key=True),
    Column("msg_key_namespace", Text, primary_key=True),
    Column("msg_key", Text, primary_key=True),
    Column("item_index", Integer, primary_key=True),
    Column("message_kind", Text, nullable=False),
    Column("first_received_at", TZ),
    Column("last_received_at", TZ),
    Column("delivery_count", Integer),
    Column("outcome", Text),
    Column("receipt_id", BigInteger),
    Column("receipt_partition_month", Date),
    _enum("message_kind", ("telegram", "decoded", "event", "heartbeat", "telemetry", "import_row")),
    _enum(
        "outcome",
        (
            "accepted",
            "duplicate",
            "probable_duplicate",
            "needs_review",
            "duplicate_delivery",
            "uncertain",
            "id_collision",
            "suspect_replay",
            "unknown_meter",
            "crc_error",
            "invalid",
            "too_old",
            "unresolved",
            "conflict",
        ),
    ),
    ForeignKeyConstraint(
        ["receipt_id", "receipt_partition_month"],
        ["ingest_receipts.id", "ingest_receipts.partition_month"],
    ),
)

raw_telegrams = Table(
    "raw_telegrams",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("meter_key", LargeBinary),
    Column("meter_id", BigInteger, ForeignKey("meters.id")),
    Column("access_number", SmallInteger),
    Column("ci_field", SmallInteger),
    Column("encryption_mode", Text),
    Column("canonical_frame", LargeBinary),
    Column("frame_hash", LargeBinary),
    Column("normalizer_version", Text),
    Column("anchor_at", TZ, nullable=False),
    Column("time_source", Text),
    Column("first_server_received_at", TZ),
    Column("receipt_count", Integer),
    Column("capture_device_ids", ARRAY(BigInteger)),
    Column("decode_status", Text),
    Column("decode_error", Text),
    Column("decoder_version", Text),
    CheckConstraint(_month.format(column="anchor_at"), name="partition_month"),
    _enum("decode_status", ("pending", "decoded", "failed", "no_key", "suspect_replay", "needs_review", "ambiguous")),
    postgresql_partition_by="RANGE (partition_month)",
)

telegram_dedup_keys = Table(
    "telegram_dedup_keys",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("meter_key", LargeBinary, nullable=False),
    Column("access_number", SmallInteger, nullable=False),
    Column("frame_hash", LargeBinary, nullable=False),
    Column("anchor_at", TZ, nullable=False),
    Column("dedup_window", TSTZRANGE, nullable=False),
    Column("raw_telegram_id", BigInteger, nullable=False),
    Column("raw_partition_month", Date, nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    ExcludeConstraint(
        ("meter_key", "="),
        ("access_number", "="),
        ("frame_hash", "="),
        ("dedup_window", "&&"),
        using="gist",
        name="ex_telegram_dedup_keys_window",
    ),
    ForeignKeyConstraint(
        ["raw_telegram_id", "raw_partition_month"],
        ["raw_telegrams.id", "raw_telegrams.partition_month"],
    ),
    Index("ix_telegram_dedup_keys_content", "meter_key", "access_number", "frame_hash"),
)

ingest_dedup_candidates = Table(
    "ingest_dedup_candidates",
    metadata,
    Column("receipt_id", BigInteger, primary_key=True),
    Column("receipt_partition_month", Date, primary_key=True),
    Column("candidate_raw_telegram_id", BigInteger, primary_key=True),
    Column("candidate_partition_month", Date, primary_key=True),
    ForeignKeyConstraint(
        ["receipt_id", "receipt_partition_month"],
        ["ingest_receipts.id", "ingest_receipts.partition_month"],
    ),
    postgresql_partition_by="RANGE (receipt_partition_month)",
)

ingest_fragment_sets = Table(
    "ingest_fragment_sets",
    metadata,
    _id(),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), nullable=False),
    Column("endpoint_id", BigInteger, ForeignKey("ingest_endpoints.id")),
    Column("group_key", Text),
    Column("message_ref", Text),
    Column("expected_count", Integer),
    Column("received_count", Integer),
    Column("status", Text, nullable=False),
    Column("first_received_at", TZ),
    Column("deadline_at", TZ),
    Column("assembled_payload_id", BigInteger),
    Column("assembled_payload_partition_month", Date),
    _enum("status", ("collecting", "complete", "timed_out", "conflict", "isolated")),
    CheckConstraint(
        "(status = 'isolated' AND message_ref IS NULL AND deadline_at IS NULL) "
        "OR (status IN ('collecting', 'complete', 'timed_out', 'conflict') "
        "AND message_ref IS NOT NULL AND btrim(message_ref) <> '' AND deadline_at IS NOT NULL)",
        name="status_identity",
    ),
    CheckConstraint(
        "(assembled_payload_id IS NULL) = (assembled_payload_partition_month IS NULL)",
        name="assembled_pair",
    ),
    CheckConstraint("status = 'complete' OR assembled_payload_id IS NULL", name="assembled_only_complete"),
    ForeignKeyConstraint(
        ["assembled_payload_id", "assembled_payload_partition_month"],
        ["ingest_payloads.id", "ingest_payloads.partition_month"],
    ),
)

ingest_fragments = Table(
    "ingest_fragments",
    metadata,
    _id(),
    Column("fragment_set_id", BigInteger, ForeignKey("ingest_fragment_sets.id"), nullable=False),
    Column("fragment_index", Integer, nullable=False),
    Column("payload_id", BigInteger, nullable=False),
    Column("payload_partition_month", Date, nullable=False),
    Column("content_hash", LargeBinary, nullable=False),
    Column("source_message_ref", Text),
    Column("received_at", TZ),
    Column("delivery_role", Text, nullable=False),
    _enum("delivery_role", ("first", "repeat", "conflict")),
    ForeignKeyConstraint(
        ["payload_id", "payload_partition_month"],
        ["ingest_payloads.id", "ingest_payloads.partition_month"],
    ),
    Index(
        "uq_ingest_fragments_first",
        "fragment_set_id",
        "fragment_index",
        unique=True,
        postgresql_where=text("delivery_role = 'first'"),
    ),
)

ingest_rejections = Table(
    "ingest_rejections",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("received_at", TZ, nullable=False),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id")),
    Column("endpoint_id", BigInteger, ForeignKey("ingest_endpoints.id")),
    Column("device_id", BigInteger, ForeignKey("devices.id")),
    Column("transport", Text),
    Column("reason", Text, nullable=False),
    Column("payload_id", BigInteger),
    Column("payload_partition_month", Date),
    Column("fragment_set_id", BigInteger, ForeignKey("ingest_fragment_sets.id")),
    Column("detail", JSONB),
    CheckConstraint(_month.format(column="received_at"), name="partition_month"),
    CheckConstraint(
        "(payload_id IS NULL) = (payload_partition_month IS NULL)",
        name="payload_pair",
    ),
    _enum("transport", ("mqtt", "https", "udp_dtls", "platform_api", "file_import")),
    _enum(
        "reason",
        (
            "auth_failed",
            "payload_too_large",
            "replay",
            "stale",
            "fragment_timeout",
            "fragment_conflict",
            "fragment_unidentified",
            "unparseable",
            "endpoint_disabled",
            "rate_limited",
        ),
    ),
    ForeignKeyConstraint(
        ["payload_id", "payload_partition_month"],
        ["ingest_payloads.id", "ingest_payloads.partition_month"],
    ),
    Index(
        "uq_ingest_rejections_mqtt_delivery_sha256",
        "partition_month",
        text("(detail->>'delivery_sha256')"),
        unique=True,
        postgresql_where=text(
            "transport = 'mqtt' AND detail ? 'delivery_sha256'"
        ),
    ),
    postgresql_partition_by="RANGE (partition_month)",
)

unknown_meter_sightings = Table(
    "unknown_meter_sightings",
    metadata,
    Column("meter_key", LargeBinary, primary_key=True),
    Column("first_seen_at", TZ),
    Column("last_seen_at", TZ),
    Column("sighting_count", Integer),
    Column("last_device_id", BigInteger, ForeignKey("devices.id")),
    Column("last_rssi", Integer),
)

decoded_observations = Table(
    "decoded_observations",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), nullable=False),
    Column("msg_key", Text),
    Column("msg_key_namespace", Text),
    Column("item_index", Integer, nullable=False),
    Column("content_hash", LargeBinary, nullable=False),
    Column("device_id", BigInteger, ForeignKey("devices.id")),
    Column("source_stream_id", BigInteger, ForeignKey("source_streams.id")),
    Column("external_meter_ref", Text),
    Column("meter_id", BigInteger, ForeignKey("meters.id")),
    Column("source_measured_at", TZ),
    Column("source_time_kind", Text),
    Column("server_received_at", TZ, nullable=False),
    Column("access_number", SmallInteger),
    Column("measurement_ref", Text),
    Column("values", JSONB),
    Column("vendor_payload", JSONB),
    Column("payload_id", BigInteger, nullable=False),
    Column("payload_partition_month", Date, nullable=False),
    Column("adapter", Text),
    Column("adapter_version", Text),
    Column("status", Text),
    CheckConstraint(_month.format(column="server_received_at"), name="partition_month"),
    CheckConstraint("payload_partition_month = partition_month", name="payload_month"),
    _enum("source_time_kind", ("meter_clock", "concentrator_rx", "platform_time", "unknown")),
    _enum("status", ("accepted", "unresolved", "conflict", "uncertain", "unknown_meter", "invalid")),
    ForeignKeyConstraint(
        ["payload_id", "payload_partition_month"],
        ["ingest_payloads.id", "ingest_payloads.partition_month"],
    ),
    postgresql_partition_by="RANGE (partition_month)",
)

decode_queue = Table(
    "decode_queue",
    metadata,
    Column("raw_telegram_id", BigInteger, primary_key=True),
    Column("raw_partition_month", Date, primary_key=True),
    Column("attempts", Integer),
    Column("next_attempt_at", TZ),
    Column("locked_by", Text),
    Column("locked_at", TZ),
    Column("last_error", Text),
    ForeignKeyConstraint(
        ["raw_telegram_id", "raw_partition_month"],
        ["raw_telegrams.id", "raw_telegrams.partition_month"],
    ),
)

meter_readings = Table(
    "meter_readings",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("source_stream_id", BigInteger, ForeignKey("source_streams.id"), nullable=False),
    Column("source_key", Text, nullable=False),
    Column("source_kind", Text, nullable=False),
    Column("reading_kind", Text, nullable=False),
    Column("quality", Text, nullable=False),
    Column("raw_telegram_id", BigInteger),
    Column("decoded_observation_id", BigInteger),
    Column("measured_at", TZ),
    Column("time_basis", Text),
    Column("time_source", Text),
    Column("primary_value", Numeric(18, 6)),
    Column("unit", Text),
    Column("quantity", Text),
    Column("values", JSONB),
    Column("status_flags", ARRAY(Text)),
    Column("decoder_version", Text),
    Column("adapter", Text),
    Column("adapter_version", Text),
    Column("normalizer_version", Text),
    Column("frame_hash", LargeBinary),
    Column("access_number", SmallInteger),
    Column("receipt_count", Integer),
    Column("capture_device_ids", ARRAY(BigInteger)),
    Column("corrects_reading_id", BigInteger, ForeignKey("meter_readings.id")),
    Column("accepted_at", TZ),
    Column("accepted_by", BigInteger),
    Column("superseded_at", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("created_by", BigInteger),
    _enum("source_kind", ("radio", "vendor_decoded", "manual", "correction", "import")),
    _enum("reading_kind", ("cumulative", "interval", "event")),
    _enum("quality", ("valid", "suspect", "invalid")),
    _enum("time_basis", ("meter_clock", "capture_estimate", "source_time", "manual")),
    CheckConstraint("reading_kind <> 'cumulative' OR primary_value IS NOT NULL", name="cumulative_value"),
    Index("uq_meter_readings_source_key", "source_key", unique=True),
    Index(
        "meter_readings_vendor_time_guard",
        "meter_id",
        "source_stream_id",
        "measured_at",
        unique=True,
        postgresql_where=text(
            "source_kind = 'vendor_decoded' AND reading_kind = 'cumulative' AND superseded_at IS NULL"
        ),
    ),
    Index("ix_meter_readings_meter_measured", "meter_id", "measured_at"),
    Index("ix_meter_readings_meter_stream_measured", "meter_id", "source_stream_id", "measured_at"),
    Index("ix_meter_readings_measured_at_brin", "measured_at", postgresql_using="brin"),
)

# Created by revision 0008_meter_daily_values (skipped in 0001 like payload_items).
meter_daily_values = Table(
    "meter_daily_values",
    metadata,
    Column("meter_id", BigInteger, ForeignKey("meters.id"), primary_key=True),
    Column("day", Date, primary_key=True),
    Column("value", Numeric(18, 6), nullable=False),
    Column("value_origin", Text, nullable=False),
    Column("quality", Text, nullable=False),
    Column("source_reading_id", BigInteger, ForeignKey("meter_readings.id"), nullable=False),
    Column("carried_from_day", Date),
    Column("measured_at", TZ),
    Column("unit", Text),
    Column("quantity", Text),
    Column("computed_at", TZ, nullable=False),
    Column("computation_reason", Text, nullable=False),
    Column("row_version", Integer, nullable=False, server_default=text("1")),
    CheckConstraint("quality = 'valid'", name="quality"),
    _enum("value_origin", ("observed", "carried_forward")),
    CheckConstraint(
        "("
        "value_origin = 'observed' AND carried_from_day IS NULL"
        ") OR ("
        "value_origin = 'carried_forward' AND carried_from_day IS NOT NULL "
        "AND carried_from_day < day"
        ")",
        name="provenance",
    ),
    CheckConstraint("row_version > 0", name="row_version"),
    Index("ix_meter_daily_values_source_reading_id", "source_reading_id"),
)

# Created by revision 0010_raw_telegram_daily (skipped in 0001).
# Keeper row: known meter only (meter_id). No meter_key identity (Q2).
# source_raw_telegram_id / source_partition_month are soft provenance: hard FK
# would block 24m raw retention while keepers live 36m with a copied frame.
# Revision 0020 (D1): original_frame holds the received bytes including CRC
# blocks; only CRC-valid format A/B frames are kept. day is the Prague calendar
# day of anchor_at.
raw_telegram_daily = Table(
    "raw_telegram_daily",
    metadata,
    Column("meter_id", BigInteger, ForeignKey("meters.id"), primary_key=True),
    Column("day", Date, primary_key=True),
    Column("canonical_frame", LargeBinary, nullable=False),
    Column("frame_hash", LargeBinary, nullable=False),
    Column("access_number", SmallInteger),
    Column("time_source", Text, nullable=False),
    Column("anchor_at", TZ, nullable=False),
    Column("first_server_received_at", TZ),
    Column("source_raw_telegram_id", BigInteger, nullable=False),
    Column("source_partition_month", Date, nullable=False),
    Column("capture_device_ids", ARRAY(BigInteger)),
    Column("original_frame", LargeBinary, nullable=False),
    Column("frame_format", Text, nullable=False),
    Column("crc_included", Boolean, nullable=False),
    _enum("time_source", ("boot_epoch", "device_clock")),
    _enum("frame_format", ("A", "B")),
    CheckConstraint("crc_included", name="crc_included"),
    CheckConstraint("octet_length(original_frame) > 0", name="original_frame"),
    CheckConstraint("day = (anchor_at AT TIME ZONE 'Europe/Prague')::date", name="prague_day"),
    Index("ix_raw_telegram_daily_day", "day"),
    Index("ix_raw_telegram_daily_source_raw_telegram_id", "source_raw_telegram_id"),
)

# Created by revision 0009_meter_daily_recompute (skipped in 0001).
meter_daily_recompute_requests = Table(
    "meter_daily_recompute_requests",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("from_day", Date, nullable=False),
    Column("reason", Text, nullable=False),
    Column("reasons_seen", ARRAY(Text)),
    Column("requested_at", TZ, nullable=False, server_default=text("now()")),
    Column("status", Text, nullable=False),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("last_error", Text),
    Column("locked_by", Text),
    Column("locked_at", TZ),
    Column("completed_at", TZ),
    _enum("status", ("pending", "in_progress", "failed", "completed")),
    CheckConstraint("btrim(reason) <> ''", name="reason"),
    CheckConstraint("attempts >= 0", name="attempts"),
    CheckConstraint(
        "("
        "status = 'completed' AND completed_at IS NOT NULL"
        ") OR ("
        "status <> 'completed' AND completed_at IS NULL"
        ")",
        name="completed_at",
    ),
    Index(
        "uq_meter_daily_recompute_requests_active_meter",
        "meter_id",
        unique=True,
        postgresql_where=text(
            "status IN ('pending', 'in_progress', 'failed')"
        ),
    ),
    Index(
        "ix_meter_daily_recompute_requests_pending",
        "requested_at",
        postgresql_where=text("status IN ('pending', 'failed')"),
    ),
)

reading_provenance = Table(
    "reading_provenance",
    metadata,
    Column("reading_id", BigInteger, ForeignKey("meter_readings.id"), primary_key=True),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), nullable=False),
    Column("message_id", Text),
    Column("msg_key_namespace", Text),
    Column("item_index", Integer),
    Column("content_hash", LargeBinary, nullable=False),
    Column("transport", Text),
    Column("endpoint_code", Text),
    Column("first_server_received_at", TZ),
    Column("confirmed_source_ids", ARRAY(BigInteger)),
    _enum("transport", ("mqtt", "https", "udp_dtls", "platform_api", "file_import", "manual")),
)

device_events = Table(
    "device_events",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("device_id", BigInteger, ForeignKey("devices.id"), nullable=False),
    Column("msg_key", Text),
    Column("kind", Text),
    Column("occurred_at", TZ),
    Column("received_at", TZ, nullable=False),
    Column("payload", JSONB),
    CheckConstraint(_month.format(column="received_at"), name="partition_month"),
    Index("ix_device_events_device_received", "device_id", "received_at"),
    postgresql_partition_by="RANGE (partition_month)",
)

retention_log = Table(
    "retention_log",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("recorded_at", TZ, nullable=False, server_default=text("now()")),
    Column("partition_month", Date, nullable=False),
    Column("step", Text, nullable=False),
    Column("result", Text, nullable=False),
    Column("reason", Text),
    Column("row_count", BigInteger),
    CheckConstraint("result IN ('completed', 'deferred', 'failed')", name="result"),
    CheckConstraint("btrim(step) <> ''", name="step"),
)

# Revision 0022 (R41/M4): receiver telemetry samples, message_kind telemetry.
# Full ingest identity is mandatory. receipt_id / receipt_partition_month are a
# nullable soft reference: receipts and telemetry detach independently (36m).
device_telemetry = Table(
    "device_telemetry",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("partition_month", Date, primary_key=True),
    Column("device_id", BigInteger, ForeignKey("devices.id", ondelete="RESTRICT"), nullable=False),
    Column("ingest_source_id", BigInteger, ForeignKey("ingest_sources.id"), nullable=False),
    Column("msg_key_namespace", Text, nullable=False),
    Column("msg_key", Text, nullable=False),
    Column("item_index", Integer, nullable=False),
    Column("measured_at", TZ, nullable=False),
    Column("received_at", TZ, nullable=False),
    Column("instance_id", Text),
    Column("boot_counter", BigInteger),
    Column("uptime_ms", Numeric(20, 0)),
    Column("time_source", Text, nullable=False),
    Column("time_uncertainty_ms", Integer),
    Column("payload", JSONB, nullable=False),
    Column("receipt_id", BigInteger),
    Column("receipt_partition_month", Date),
    CheckConstraint(_month.format(column="received_at"), name="partition_month"),
    CheckConstraint("btrim(msg_key_namespace) <> '' AND btrim(msg_key) <> ''", name="msg_key"),
    CheckConstraint("item_index >= 0", name="item_index"),
    CheckConstraint(
        "boot_counter IS NULL OR (boot_counter >= 0 AND boot_counter <= 4294967295)",
        name="boot_counter",
    ),
    CheckConstraint(
        "uptime_ms IS NULL OR (uptime_ms >= 0 AND uptime_ms <= 18446744073709551615)",
        name="uptime_ms",
    ),
    CheckConstraint(
        "time_uncertainty_ms IS NULL OR time_uncertainty_ms >= 0",
        name="time_uncertainty_ms",
    ),
    CheckConstraint("jsonb_typeof(payload) = 'object'", name="payload"),
    CheckConstraint(
        "(receipt_id IS NULL) = (receipt_partition_month IS NULL)",
        name="receipt_pair",
    ),
    _enum("time_source", ("boot_epoch", "device_clock", "server_only")),
    Index("ix_device_telemetry_device_measured", "device_id", "measured_at"),
    Index(
        "ix_device_telemetry_msg_key",
        "ingest_source_id",
        "msg_key_namespace",
        "msg_key",
        "item_index",
    ),
    Index("ix_device_telemetry_received_at_brin", "received_at", postgresql_using="brin"),
    postgresql_partition_by="RANGE (partition_month)",
)

# Revision 0024 (D4): application RBAC. Roles are seeded by the migration;
# permissions stay empty until the API defines its codes.
roles = Table(
    "roles",
    metadata,
    Column("code", Text, primary_key=True),
    Column("description", Text),
    Column("is_assignable", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name="code"),
)

permissions = Table(
    "permissions",
    metadata,
    Column("code", Text, primary_key=True),
    Column("description", Text),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    CheckConstraint("code ~ '^[a-z][a-z0-9_.:]*$'", name="code"),
)

role_permissions = Table(
    "role_permissions",
    metadata,
    Column(
        "role_code",
        Text,
        ForeignKey("roles.code", ondelete="RESTRICT"),
        primary_key=True,
    ),
    Column(
        "permission_code",
        Text,
        ForeignKey("permissions.code", ondelete="RESTRICT"),
        primary_key=True,
    ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Index("ix_role_permissions_permission_code", "permission_code"),
)

# Only roles with is_assignable = true may be granted (trigger in 0024).
user_roles = Table(
    "user_roles",
    metadata,
    Column("user_id", BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
    Column("role_code", Text, ForeignKey("roles.code", ondelete="RESTRICT"), primary_key=True),
    Column("granted_by", BigInteger, ForeignKey("users.id")),
    Column("granted_at", TZ, nullable=False, server_default=text("now()")),
    Index("ix_user_roles_role_code", "role_code"),
)

apartment_members = Table(
    "apartment_members",
    metadata,
    _id(),
    Column(
        "apartment_id",
        BigInteger,
        ForeignKey("apartments.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("user_id", BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("relation", Text, nullable=False),
    Column("valid_from", Date, nullable=False),
    Column("valid_to", Date),
    Column("created_by", BigInteger, ForeignKey("users.id"), nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("ended_by", BigInteger, ForeignKey("users.id")),
    Column("ended_at", TZ),
    _enum("relation", ("owner", "co_owner", "representative")),
    CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_range"),
    CheckConstraint("ended_by IS NULL OR ended_at IS NOT NULL", name="ended_by"),
    ExcludeConstraint(
        ("apartment_id", "="),
        ("user_id", "="),
        (text("daterange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        name="ex_apartment_members_span",
    ),
    Index("ix_apartment_members_user_id", "user_id"),
)

# Append-only hash chain. Entity references carry no foreign keys so the audit
# survives user anonymization and device retirement. prev_hash / row_hash and
# occurred_at are set by the BEFORE INSERT trigger from revision 0024.
audit_logs = Table(
    "audit_logs",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("occurred_at", TZ, nullable=False, server_default=text("now()")),
    Column("actor_kind", Text, nullable=False),
    Column("actor_id", BigInteger),
    Column("action", Text, nullable=False),
    Column("entity_type", Text, nullable=False),
    Column("entity_id", Text, nullable=False),
    Column("before", JSONB),
    Column("after", JSONB),
    Column("reason", Text),
    Column("ip", INET),
    Column("request_id", Text),
    Column("prev_hash", LargeBinary, nullable=False),
    Column("row_hash", LargeBinary, nullable=False),
    _enum("actor_kind", ("user", "device", "system")),
    CheckConstraint("btrim(action) <> ''", name="action"),
    CheckConstraint("btrim(entity_type) <> ''", name="entity_type"),
    CheckConstraint(
        "octet_length(prev_hash) = 32 AND octet_length(row_hash) = 32",
        name="hash_length",
    ),
    Index("ix_audit_logs_entity", "entity_type", "entity_id"),
    Index("ix_audit_logs_occurred_at", "occurred_at"),
    Index(
        "uq_audit_logs_meter_register_request_id",
        "request_id",
        unique=True,
        postgresql_where=text(
            "action = 'meter.register' AND request_id IS NOT NULL"
        ),
    ),
    Index(
        "uq_audit_logs_meter_aes_insert_request_id",
        "request_id",
        unique=True,
        postgresql_where=text(
            "action = 'meter.aes.insert' AND request_id IS NOT NULL"
        ),
    ),
    Index(
        "uq_audit_logs_meter_aes_rotate_request_id",
        "request_id",
        unique=True,
        postgresql_where=text(
            "action = 'meter.aes.rotate' AND request_id IS NOT NULL"
        ),
    ),
    Index(
        "uq_audit_logs_meter_aes_document_request_id",
        "request_id",
        unique=True,
        postgresql_where=text(
            "action = 'meter.aes.document_validity' AND request_id IS NOT NULL"
        ),
    ),
)

# id is the SHA-256 of the session token; the token itself is never stored.
sessions = Table(
    "sessions",
    metadata,
    Column("id", LargeBinary, primary_key=True),
    Column("user_id", BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("last_seen_at", TZ, nullable=False, server_default=text("now()")),
    Column("expires_at", TZ, nullable=False),
    Column("revoked_at", TZ),
    Column("ip", INET),
    Column("user_agent", Text),
    CheckConstraint("octet_length(id) = 32", name="id"),
    CheckConstraint("expires_at > created_at", name="expires_at"),
    Index("ix_sessions_user_id", "user_id"),
    Index("ix_sessions_expires_at", "expires_at"),
)

# D2: no automatic deletion.
login_attempts = Table(
    "login_attempts",
    metadata,
    _id(),
    Column("attempted_at", TZ, nullable=False, server_default=text("now()")),
    Column("email", CITEXT),
    Column("user_id", BigInteger, ForeignKey("users.id")),
    Column("ip", INET),
    Column("success", Boolean, nullable=False),
    Column("failure_reason", Text),
    CheckConstraint("success = (failure_reason IS NULL)", name="failure_reason"),
    Index("ix_login_attempts_email_attempted", "email", "attempted_at"),
    Index("ix_login_attempts_ip_attempted", "ip", "attempted_at"),
    Index("ix_login_attempts_user_id", "user_id"),
)

# D3: coverage groups inside a building.
zones = Table(
    "zones",
    metadata,
    _id(),
    Column("building_id", BigInteger, ForeignKey("buildings.id", ondelete="RESTRICT"), nullable=False),
    Column("name", Text, nullable=False),
    Column("deleted_at", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    CheckConstraint("btrim(name) <> ''", name="name"),
    Index(
        "uq_zones_building_name",
        "building_id",
        "name",
        unique=True,
        postgresql_where=text("deleted_at IS NULL"),
    ),
)

# Revision 0025: which source stream is authoritative for a meter over time.
meter_source_assignments = Table(
    "meter_source_assignments",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id", ondelete="RESTRICT"), nullable=False),
    Column(
        "source_stream_id",
        BigInteger,
        ForeignKey("source_streams.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("valid_from", TZ, nullable=False),
    Column("valid_to", TZ),
    Column(
        "handover_from_reading_id",
        BigInteger,
        ForeignKey(
            "meter_readings.id",
            ondelete="RESTRICT",
            name="fk_meter_source_assignments_handover_from",
        ),
    ),
    Column(
        "handover_to_reading_id",
        BigInteger,
        ForeignKey(
            "meter_readings.id",
            ondelete="RESTRICT",
            name="fk_meter_source_assignments_handover_to",
        ),
    ),
    Column("handover_status", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("created_by", BigInteger, ForeignKey("users.id"), nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    _enum("handover_status", ("initial", "pending", "verified", "admin_confirmed")),
    CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_range"),
    CheckConstraint("btrim(reason) <> ''", name="reason"),
    CheckConstraint(
        "handover_status <> 'initial' OR handover_from_reading_id IS NULL",
        name="initial_handover",
    ),
    CheckConstraint(
        "handover_status <> 'verified' OR ("
        "handover_from_reading_id IS NOT NULL AND handover_to_reading_id IS NOT NULL)",
        name="verified_handover",
    ),
    ExcludeConstraint(
        ("meter_id", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        name="ex_meter_source_assignments_meter_span",
    ),
    Index("ix_meter_source_assignments_source_stream_id", "source_stream_id"),
)

# Revision 0026 (R41/M17, M18, N3). The current state row is never removed by
# history retention. Raw provenance is soft (raw is kept 24m only).
meter_diagnostic_state = Table(
    "meter_diagnostic_state",
    metadata,
    Column("meter_id", BigInteger, ForeignKey("meters.id", ondelete="RESTRICT"), primary_key=True),
    Column("last_received_at", TZ),
    Column("last_crc_valid_at", TZ),
    Column("last_decrypted_at", TZ),
    Column("recognition_status", Text, nullable=False),
    Column("measured_at", TZ),
    Column("diagnostics", JSONB),
    Column("extras", JSONB),
    Column("source_raw_telegram_id", BigInteger),
    Column("source_partition_month", Date),
    Column(
        "source_reading_id",
        BigInteger,
        ForeignKey("meter_readings.id", ondelete="RESTRICT"),
    ),
    Column("decoder_version", Text),
    Column("updated_at", TZ, nullable=False, server_default=text("now()")),
    _enum("recognition_status", ("decoded", "raw_uninterpreted", "unsupported", "invalid")),
    CheckConstraint(
        "(source_raw_telegram_id IS NULL) = (source_partition_month IS NULL)",
        name="source_raw_pair",
    ),
    CheckConstraint(
        "last_crc_valid_at IS NULL OR ("
        "last_received_at IS NOT NULL AND last_crc_valid_at <= last_received_at)",
        name="crc_anchor",
    ),
    CheckConstraint(
        "last_decrypted_at IS NULL OR ("
        "last_crc_valid_at IS NOT NULL AND last_decrypted_at <= last_crc_valid_at)",
        name="decrypted_anchor",
    ),
    CheckConstraint(
        "diagnostics IS NULL OR jsonb_typeof(diagnostics) = 'object'",
        name="diagnostics",
    ),
    CheckConstraint("extras IS NULL OR jsonb_typeof(extras) = 'object'", name="extras"),
)

meter_diagnostic_history = Table(
    "meter_diagnostic_history",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id", ondelete="RESTRICT"), nullable=False),
    Column("measured_at", TZ, nullable=False),
    Column("recorded_at", TZ, nullable=False, server_default=text("now()")),
    Column("recognition_status", Text, nullable=False),
    Column("diagnostics", JSONB),
    Column("extras", JSONB),
    Column("source_raw_telegram_id", BigInteger),
    Column("source_partition_month", Date),
    Column(
        "source_reading_id",
        BigInteger,
        ForeignKey("meter_readings.id", ondelete="RESTRICT"),
    ),
    Column("decoder_version", Text),
    _enum("recognition_status", ("decoded", "raw_uninterpreted", "unsupported", "invalid")),
    CheckConstraint(
        "(source_raw_telegram_id IS NULL) = (source_partition_month IS NULL)",
        name="source_raw_pair",
    ),
    CheckConstraint(
        "source_raw_telegram_id IS NOT NULL OR source_reading_id IS NOT NULL",
        name="provenance",
    ),
    CheckConstraint(
        "diagnostics IS NULL OR jsonb_typeof(diagnostics) = 'object'",
        name="diagnostics",
    ),
    CheckConstraint("extras IS NULL OR jsonb_typeof(extras) = 'object'", name="extras"),
    Index("ix_meter_diagnostic_history_meter_measured", "meter_id", "measured_at"),
    Index("ix_meter_diagnostic_history_measured_at", "measured_at"),
)

# Revision 0027 (D3, R41/N1). Expected radio coverage of meters by receivers.
# Precedence: a meter_device row for (meter_id, device_id) valid at time t
# overrides any zone or building row for the same device at t, including
# expected = false. Without an individual row, a zone row for a zone that
# contains the meter applies, then a building row for the meter's building.
# Rows of one subject (scope target + device) never overlap in time.
meter_coverage_expectations = Table(
    "meter_coverage_expectations",
    metadata,
    _id(),
    Column("scope", Text, nullable=False),
    Column("building_id", BigInteger, ForeignKey("buildings.id", ondelete="RESTRICT")),
    Column("zone_id", BigInteger, ForeignKey("zones.id", ondelete="RESTRICT")),
    Column("meter_id", BigInteger, ForeignKey("meters.id", ondelete="RESTRICT")),
    Column("device_id", BigInteger, ForeignKey("devices.id", ondelete="RESTRICT"), nullable=False),
    Column("expected", Boolean, nullable=False, server_default=text("true")),
    Column("valid_from", TZ, nullable=False),
    Column("valid_to", TZ),
    Column("reason", Text),
    Column("created_by", BigInteger, ForeignKey("users.id"), nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    _enum("scope", ("building", "zone", "meter_device")),
    CheckConstraint(
        "(scope = 'building' AND building_id IS NOT NULL AND zone_id IS NULL AND meter_id IS NULL) "
        "OR (scope = 'zone' AND zone_id IS NOT NULL AND building_id IS NULL AND meter_id IS NULL) "
        "OR (scope = 'meter_device' AND meter_id IS NOT NULL "
        "AND building_id IS NULL AND zone_id IS NULL)",
        name="scope_target",
    ),
    CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_range"),
    ExcludeConstraint(
        ("building_id", "="),
        ("device_id", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        where=text("scope = 'building'"),
        name="ex_meter_coverage_expectations_building",
    ),
    ExcludeConstraint(
        ("zone_id", "="),
        ("device_id", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        where=text("scope = 'zone'"),
        name="ex_meter_coverage_expectations_zone",
    ),
    ExcludeConstraint(
        ("meter_id", "="),
        ("device_id", "="),
        (text("tstzrange(valid_from, valid_to, '[)')"), "&&"),
        using="gist",
        where=text("scope = 'meter_device'"),
        name="ex_meter_coverage_expectations_meter_device",
    ),
    Index("ix_meter_coverage_expectations_device_id", "device_id"),
)

# Revision 0028 (R41/M2, M3, M9, M13, N2).
alert_rules = Table(
    "alert_rules",
    metadata,
    _id(),
    Column("code", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("severity", Text, nullable=False),
    Column("enabled", Boolean, nullable=False, server_default=text("true")),
    Column("params", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("notify_on_resolve", Boolean, nullable=False, server_default=text("false")),
    Column(
        "resolved_retention",
        Interval,
        nullable=False,
        server_default=text("'12 months'::interval"),
    ),
    Column("description", Text),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("updated_at", TZ, nullable=False, server_default=text("now()")),
    _enum("severity", ("info", "warning", "critical")),
    CheckConstraint("btrim(code) <> ''", name="code"),
    CheckConstraint("btrim(kind) <> ''", name="kind"),
    CheckConstraint("jsonb_typeof(params) = 'object'", name="params"),
    CheckConstraint("resolved_retention > interval '0'", name="resolved_retention"),
    Index("uq_alert_rules_code", "code", unique=True),
)

# One unresolved instance per fingerprint. The trigger link to a device event
# or diagnostic row is soft because those tables have their own retention.
alert_instances = Table(
    "alert_instances",
    metadata,
    _id(),
    Column("rule_id", BigInteger, ForeignKey("alert_rules.id", ondelete="RESTRICT"), nullable=False),
    Column("subject_kind", Text, nullable=False),
    Column("device_id", BigInteger, ForeignKey("devices.id", ondelete="RESTRICT")),
    Column("meter_id", BigInteger, ForeignKey("meters.id", ondelete="RESTRICT")),
    Column("fingerprint", Text, nullable=False),
    Column("state", Text, nullable=False, server_default=text("'open'")),
    Column("opened_at", TZ, nullable=False, server_default=text("now()")),
    Column("last_seen_at", TZ, nullable=False, server_default=text("now()")),
    Column("acked_at", TZ),
    Column("acked_by", BigInteger, ForeignKey("users.id")),
    Column("resolved_at", TZ),
    Column("resolved_by", BigInteger, ForeignKey("users.id")),
    Column("suppressed_until", TZ),
    Column("context", JSONB),
    Column("device_event_id", BigInteger),
    Column("device_event_partition_month", Date),
    Column("diagnostic_history_id", BigInteger),
    _enum("subject_kind", ("device", "meter", "system")),
    _enum("state", ("open", "acked", "resolved")),
    CheckConstraint(
        "(subject_kind = 'device' AND device_id IS NOT NULL AND meter_id IS NULL) "
        "OR (subject_kind = 'meter' AND meter_id IS NOT NULL AND device_id IS NULL) "
        "OR (subject_kind = 'system' AND device_id IS NULL AND meter_id IS NULL)",
        name="subject_target",
    ),
    CheckConstraint("btrim(fingerprint) <> ''", name="fingerprint"),
    CheckConstraint("(state = 'resolved') = (resolved_at IS NOT NULL)", name="resolved_at"),
    CheckConstraint("state <> 'acked' OR acked_at IS NOT NULL", name="acked_at"),
    CheckConstraint(
        "(device_event_id IS NULL) = (device_event_partition_month IS NULL)",
        name="device_event_pair",
    ),
    CheckConstraint("context IS NULL OR jsonb_typeof(context) = 'object'", name="context"),
    Index(
        "uq_alert_instances_open_fingerprint",
        "fingerprint",
        unique=True,
        postgresql_where=text("state <> 'resolved'"),
    ),
    Index("ix_alert_instances_rule_id", "rule_id"),
    Index(
        "ix_alert_instances_resolved_at",
        "resolved_at",
        postgresql_where=text("state = 'resolved'"),
    ),
)

notifications = Table(
    "notifications",
    metadata,
    _id(),
    Column(
        "alert_instance_id",
        BigInteger,
        ForeignKey("alert_instances.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("kind", Text, nullable=False),
    Column("recipient", Text, nullable=False),
    Column("subject", Text, nullable=False),
    Column("body", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'pending'")),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("last_error", Text),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    Column("sent_at", TZ),
    _enum("kind", ("alert_opened", "alert_resolved", "alert_reminder")),
    _enum("status", ("pending", "sent", "failed")),
    CheckConstraint("btrim(recipient) <> ''", name="recipient"),
    CheckConstraint("attempts >= 0", name="attempts"),
    CheckConstraint("(status = 'sent') = (sent_at IS NOT NULL)", name="sent_at"),
    Index("ix_notifications_alert_instance_id", "alert_instance_id"),
    Index(
        "ix_notifications_pending",
        "created_at",
        postgresql_where=text("status = 'pending'"),
    ),
)

# Revision 0036: permanent Sontex HCA frame archive, versioned snapshots and
# the 18 compact-profile registers. No foreign key to raw_telegrams: raw
# partitions are retained for 24 months, the archive is permanent.
meter_hca_telegram_frames = Table(
    "meter_hca_telegram_frames",
    metadata,
    Column("raw_telegram_id", BigInteger, nullable=False),
    Column("raw_partition_month", Date, nullable=False),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("frame_hash", LargeBinary, nullable=False),
    Column("canonical_frame", LargeBinary, nullable=False),
    Column("frame_normalizer_version", Text, nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    PrimaryKeyConstraint(
        "raw_telegram_id",
        "raw_partition_month",
        name="pk_meter_hca_telegram_frames",
    ),
    CheckConstraint(
        "raw_partition_month = date_trunc('month', raw_partition_month::timestamp)::date",
        name="month",
    ),
    CheckConstraint("octet_length(frame_hash) = 32", name="hash_len"),
    CheckConstraint(
        "canonical_frame IS NOT NULL AND octet_length(canonical_frame) > 0",
        name="canonical",
    ),
    CheckConstraint(
        "frame_hash IS NOT NULL"
        " AND canonical_frame IS NOT NULL"
        " AND frame_hash = pg_catalog.sha256(canonical_frame)",
        name="hash_match",
    ),
    CheckConstraint("btrim(frame_normalizer_version) <> ''", name="normalizer"),
    UniqueConstraint(
        "raw_telegram_id",
        "raw_partition_month",
        "meter_id",
        name="uq_meter_hca_telegram_frames_meter",
    ),
    UniqueConstraint(
        "raw_telegram_id",
        "raw_partition_month",
        "meter_id",
        "frame_hash",
        name="uq_meter_hca_telegram_frames_identity",
    ),
)

meter_hca_telegram_snapshots = Table(
    "meter_hca_telegram_snapshots",
    metadata,
    _id(),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column(
        "source_stream_id",
        BigInteger,
        ForeignKey("source_streams.id"),
        nullable=False,
    ),
    Column(
        "ingest_source_id",
        BigInteger,
        ForeignKey("ingest_sources.id"),
        nullable=False,
    ),
    Column("raw_telegram_id", BigInteger, nullable=False),
    Column("raw_partition_month", Date, nullable=False),
    Column("frame_hash", LargeBinary, nullable=False),
    Column("access_number", SmallInteger),
    Column("telegram_anchor_at", TZ, nullable=False),
    Column("current_consumption_hca", Numeric(18, 6), nullable=False),
    Column("consumption_at_set_date_hca", Numeric(18, 6)),
    Column("base_date", Date, nullable=False),
    Column("set_date_text", Text),
    Column("decoder_version", Text, nullable=False),
    Column("hca_normalizer_version", Text, nullable=False),
    Column("frame_normalizer_version", Text, nullable=False),
    Column("driver", Text, nullable=False),
    Column("decoded_content_hash", LargeBinary, nullable=False),
    Column("superseded_at", TZ),
    Column("superseded_by_snapshot_id", BigInteger),
    Column("decode_request_id", Text, nullable=False),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    CheckConstraint(
        "raw_partition_month = date_trunc('month', raw_partition_month::timestamp)::date",
        name="month",
    ),
    CheckConstraint(
        "base_date = date_trunc('month', base_date::timestamp)::date",
        name="base_month",
    ),
    CheckConstraint("driver = 'sontex868'", name="driver"),
    CheckConstraint("octet_length(frame_hash) = 32", name="frame_hash"),
    CheckConstraint("octet_length(decoded_content_hash) = 32", name="decoded_hash"),
    CheckConstraint(
        "btrim(decoder_version) <> ''"
        " AND btrim(hca_normalizer_version) <> ''"
        " AND btrim(frame_normalizer_version) <> ''",
        name="versions",
    ),
    CheckConstraint("btrim(decode_request_id) <> ''", name="request"),
    CheckConstraint(
        "("
        "superseded_at IS NULL AND superseded_by_snapshot_id IS NULL"
        ") OR ("
        "superseded_at IS NOT NULL"
        " AND superseded_by_snapshot_id IS NOT NULL"
        " AND superseded_by_snapshot_id <> id"
        ")",
        name="supersede",
    ),
    UniqueConstraint(
        "raw_telegram_id",
        "raw_partition_month",
        "decoder_version",
        "hca_normalizer_version",
        name="uq_meter_hca_telegram_snapshots_decode_version",
    ),
    UniqueConstraint(
        "id",
        "meter_id",
        "raw_telegram_id",
        "raw_partition_month",
        name="uq_meter_hca_telegram_snapshots_row_identity",
    ),
    UniqueConstraint(
        "id",
        "meter_id",
        "raw_telegram_id",
        "raw_partition_month",
        "frame_hash",
        name="uq_meter_hca_telegram_snapshots_identity",
    ),
    UniqueConstraint(
        "id",
        "meter_id",
        "raw_telegram_id",
        "raw_partition_month",
        "frame_hash",
        "base_date",
        "decoder_version",
        "hca_normalizer_version",
        name="uq_meter_hca_telegram_snapshots_full_identity",
    ),
    ForeignKeyConstraint(
        ["raw_telegram_id", "raw_partition_month", "meter_id", "frame_hash"],
        [
            "meter_hca_telegram_frames.raw_telegram_id",
            "meter_hca_telegram_frames.raw_partition_month",
            "meter_hca_telegram_frames.meter_id",
            "meter_hca_telegram_frames.frame_hash",
        ],
        name="fk_meter_hca_telegram_snapshots_frame",
    ),
    ForeignKeyConstraint(
        [
            "superseded_by_snapshot_id",
            "meter_id",
            "raw_telegram_id",
            "raw_partition_month",
        ],
        [
            "meter_hca_telegram_snapshots.id",
            "meter_hca_telegram_snapshots.meter_id",
            "meter_hca_telegram_snapshots.raw_telegram_id",
            "meter_hca_telegram_snapshots.raw_partition_month",
        ],
        name="fk_meter_hca_telegram_snapshots_superseded_by",
    ),
    Index(
        "ix_meter_hca_telegram_snapshots_telegram",
        "raw_telegram_id",
        "raw_partition_month",
    ),
)

meter_hca_monthly_history = Table(
    "meter_hca_monthly_history",
    metadata,
    _id(),
    Column("snapshot_id", BigInteger, nullable=False),
    Column("meter_id", BigInteger, nullable=False),
    Column("raw_telegram_id", BigInteger, nullable=False),
    Column("raw_partition_month", Date, nullable=False),
    Column("frame_hash", LargeBinary, nullable=False),
    Column("storage_nr", SmallInteger, nullable=False),
    Column(
        "month_offset",
        SmallInteger,
        Computed("storage_nr - 66", persisted=True),
    ),
    Column("base_date", Date, nullable=False),
    Column(
        "profile_date",
        Date,
        Computed(
            "(base_date + ((storage_nr - 48) * interval '1 month'))::date",
            persisted=True,
        ),
    ),
    Column("hca_value", Numeric(18, 6), nullable=False),
    Column("decoder_version", Text, nullable=False),
    Column("hca_normalizer_version", Text, nullable=False),
    Column("superseded_at", TZ),
    Column("created_at", TZ, nullable=False, server_default=text("now()")),
    CheckConstraint("storage_nr BETWEEN 48 AND 65", name="storage"),
    CheckConstraint(
        "base_date = date_trunc('month', base_date::timestamp)::date",
        name="base_month",
    ),
    CheckConstraint("octet_length(frame_hash) = 32", name="frame_hash"),
    UniqueConstraint(
        "snapshot_id",
        "storage_nr",
        name="uq_meter_hca_monthly_history_snapshot_storage",
    ),
    ForeignKeyConstraint(
        [
            "snapshot_id",
            "meter_id",
            "raw_telegram_id",
            "raw_partition_month",
            "frame_hash",
            "base_date",
            "decoder_version",
            "hca_normalizer_version",
        ],
        [
            "meter_hca_telegram_snapshots.id",
            "meter_hca_telegram_snapshots.meter_id",
            "meter_hca_telegram_snapshots.raw_telegram_id",
            "meter_hca_telegram_snapshots.raw_partition_month",
            "meter_hca_telegram_snapshots.frame_hash",
            "meter_hca_telegram_snapshots.base_date",
            "meter_hca_telegram_snapshots.decoder_version",
            "meter_hca_telegram_snapshots.hca_normalizer_version",
        ],
        name="fk_meter_hca_monthly_history_snapshot",
    ),
)

# Created by revision 0043. Constraint names follow the SQL migration.
sjv_decode_d5_telegram_allowlist = Table(
    "sjv_decode_d5_telegram_allowlist",
    metadata,
    Column("raw_telegram_id", BigInteger, primary_key=True, nullable=False),
    Column("meter_id", BigInteger, nullable=False),
    Column("wmbus_id", Text, nullable=False),
    Column("driver", Text, nullable=False),
    Column("access_number", SmallInteger, nullable=False),
    Column("expected_year", Integer, nullable=False),
    CheckConstraint(
        "raw_telegram_id IN (3082, 7447)",
        name=conv("ck_sjv_decode_d5_allowlist_ids"),
    ),
    CheckConstraint(
        "meter_id = 75",
        name=conv("ck_sjv_decode_d5_allowlist_meter"),
    ),
    CheckConstraint(
        "wmbus_id = '21771942'",
        name=conv("ck_sjv_decode_d5_allowlist_wmbus"),
    ),
    CheckConstraint(
        "driver = 'sontex868'",
        name=conv("ck_sjv_decode_d5_allowlist_driver"),
    ),
    CheckConstraint(
        "("
        "(raw_telegram_id = 3082 AND access_number = 13 AND expected_year = 2026)"
        " OR "
        "(raw_telegram_id = 7447 AND access_number = 22 AND expected_year = 2027)"
        ")",
        name=conv("ck_sjv_decode_d5_allowlist_access"),
    ),
)
