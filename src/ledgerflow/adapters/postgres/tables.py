"""SQLAlchemy 2.0 Core table definitions for PostgreSQL.

All constraints (UNIQUE, CHECK, FK) and enum types match Alembic migrations.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = MetaData()

event_status_enum = Enum(
    "RECEIVED",
    "PROCESSING",
    "POSTED",
    "DLQ",
    name="event_status",
    create_type=False,
)

entry_direction_enum = Enum(
    "DEBIT",
    "CREDIT",
    name="entry_direction",
    create_type=False,
)

events_table = Table(
    "events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("idempotency_key", Text, nullable=False, unique=True),
    Column("event_type", Text, nullable=False),
    Column("payer_account", Text, nullable=False),
    Column("payee_account", Text, nullable=False),
    Column("amount_minor", BigInteger, nullable=False),
    Column("currency", Text, nullable=False, server_default="INR"),
    Column("payload", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("status", event_status_enum, nullable=False, server_default="RECEIVED"),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column(
        "next_attempt_at", DateTime(timezone=True), nullable=False, server_default=text("now()")
    ),
    Column("last_error", Text, nullable=True),
    Column("locked_by", Text, nullable=True),
    Column("locked_until", DateTime(timezone=True), nullable=True),
    Column("version", Integer, nullable=False, server_default="0"),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("processed_at", DateTime(timezone=True), nullable=True),
    CheckConstraint("amount_minor > 0", name="ck_events_amount_positive"),
    CheckConstraint("char_length(currency) = 3", name="ck_events_currency_len"),
    CheckConstraint(
        "event_type IN ('PAYMENT', 'REFUND', 'REVERSAL')",
        name="ck_events_type_valid",
    ),
    CheckConstraint("attempts >= 0", name="ck_events_attempts_non_negative"),
    Index("ix_events_received_at", "received_at"),
    Index("ix_events_status", "status"),
    Index(
        "ix_events_claim_ready",
        "next_attempt_at",
        postgresql_where=text("status = 'RECEIVED'"),
    ),
    Index(
        "ix_events_lease_expiry",
        "locked_until",
        postgresql_where=text("status = 'PROCESSING'"),
    ),
)

idempotency_keys_table = Table(
    "idempotency_keys",
    metadata,
    Column("key", Text, primary_key=True),
    Column("request_hash", Text, nullable=False),
    Column(
        "event_id",
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("response", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

ledger_entries_table = Table(
    "ledger_entries",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "event_id",
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("account", Text, nullable=False),
    Column("direction", entry_direction_enum, nullable=False),
    Column("amount_minor", BigInteger, nullable=False),
    Column("currency", Text, nullable=False, server_default="INR"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint("amount_minor > 0", name="ck_ledger_amount_positive"),
    UniqueConstraint("event_id", "direction", name="uq_ledger_event_direction"),
    Index("ix_ledger_created_at", "created_at"),
    Index("ix_ledger_account", "account"),
)

dead_letter_events_table = Table(
    "dead_letter_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "event_id",
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    ),
    Column("error", Text, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("failed_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("replayed_at", DateTime(timezone=True), nullable=True),
    Column("replay_result", Text, nullable=True),
    Column("replay_count", Integer, nullable=False, server_default="0"),
    CheckConstraint(
        "replay_result IS NULL OR replay_result IN ('SUCCESS', 'FAILED')",
        name="ck_dlq_replay_result_valid",
    ),
    Index("ix_dlq_event_id", "event_id"),
    Index("ix_dlq_failed_at", "failed_at"),
)

metrics_snapshots_table = Table(
    "metrics_snapshots",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("ingested", BigInteger, nullable=False, server_default="0"),
    Column("posted", BigInteger, nullable=False, server_default="0"),
    Column("retried", BigInteger, nullable=False, server_default="0"),
    Column("dlq", BigInteger, nullable=False, server_default="0"),
    Column("queue_depth", Integer, nullable=False, server_default="0"),
    Column("p50_ms", Double, nullable=False, server_default="0"),
    Column("p95_ms", Double, nullable=False, server_default="0"),
    Column("p99_ms", Double, nullable=False, server_default="0"),
    Column("duplicates_served", BigInteger, nullable=False, server_default="0"),
    Index("ix_metrics_snapshots_ts", "ts"),
)

reconciliation_runs_table = Table(
    "reconciliation_runs",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("source_name", Text, nullable=False),
    Column("file_sha256", Text, nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("status", Text, nullable=False, server_default="RUNNING"),
    Column("total_matched", Integer, nullable=False, server_default="0"),
    Column("total_mismatch", Integer, nullable=False, server_default="0"),
    CheckConstraint(
        "status IN ('RUNNING', 'COMPLETED', 'FAILED')",
        name="ck_recon_status_valid",
    ),
    UniqueConstraint("source_name", "file_sha256", name="uq_recon_source_hash"),
)

settlement_records_table = Table(
    "settlement_records",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "run_id",
        UUID(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("external_ref", Text, nullable=False),
    Column("amount_minor", BigInteger, nullable=False),
    Column("settled_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("amount_minor > 0", name="ck_settlement_amount_positive"),
    Index("ix_settlement_run_ref", "run_id", "external_ref"),
)

reconciliation_mismatches_table = Table(
    "reconciliation_mismatches",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "run_id",
        UUID(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "event_id",
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="SET NULL"),
        nullable=True,
    ),
    Column("external_ref", Text, nullable=True),
    Column("mismatch_type", Text, nullable=False),
    Column("ledger_amount", BigInteger, nullable=True),
    Column("settled_amount", BigInteger, nullable=True),
    Column("detected_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint(
        "mismatch_type IN ('MISSING_IN_LEDGER', 'MISSING_IN_SETTLEMENT', 'AMOUNT_DIFF')",
        name="ck_mismatch_type_valid",
    ),
    Index("ix_mismatches_run_id", "run_id"),
    Index("ix_mismatches_type", "mismatch_type"),
)

anomaly_scores_table = Table(
    "anomaly_scores",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "mismatch_id",
        BigInteger,
        ForeignKey("reconciliation_mismatches.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("model_version", Text, nullable=False),
    Column("score", Double, nullable=False),
    Column("is_anomaly", Boolean, nullable=False),
    Column("scored_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    UniqueConstraint("mismatch_id", "model_version", name="uq_anomaly_mismatch_model"),
    Index("ix_anomaly_mismatch_id", "mismatch_id"),
)

anomaly_labels_table = Table(
    "anomaly_labels",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "event_id",
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=True,
    ),
    Column(
        "mismatch_id",
        BigInteger,
        ForeignKey("reconciliation_mismatches.id", ondelete="CASCADE"),
        nullable=True,
    ),
    Column("label", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Index("ix_anomaly_labels_event_id", "event_id"),
    Index("ix_anomaly_labels_mismatch_id", "mismatch_id"),
)

drift_reports_table = Table(
    "drift_reports",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("feature", Text, nullable=False),
    Column("psi", Double, nullable=True),
    Column("status", Text, nullable=False),
    Column("window_start", DateTime(timezone=True), nullable=False),
    Column("window_end", DateTime(timezone=True), nullable=False),
    Column("baseline_hist", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("current_hist", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("bin_edges", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint(
        "status IN ('STABLE', 'WARNING', 'DRIFT', 'INSUFFICIENT_DATA')",
        name="ck_drift_status_valid",
    ),
    Index("ix_drift_feature_created", "feature", "created_at"),
)

event_transitions_table = Table(
    "event_transitions",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "event_id",
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("from_status", Text, nullable=True),
    Column("to_status", Text, nullable=False),
    Column("reason", Text, nullable=True),
    Column("worker_id", Text, nullable=True),
    Column("at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Index("ix_event_transitions_event_at", "event_id", "at"),
)

worker_heartbeats_table = Table(
    "worker_heartbeats",
    metadata,
    Column("worker_id", Text, primary_key=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("last_seen", DateTime(timezone=True), nullable=False),
    Column("processed_count", BigInteger, nullable=False, server_default="0"),
    Column("pid", Integer, nullable=False),
)

runtime_settings_table = Table(
    "runtime_settings",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
)
