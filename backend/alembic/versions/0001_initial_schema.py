"""Initial QueryDoctor internal metadata schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "database_connections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False, server_default="5432"),
        sa.Column("database", sa.String(128), nullable=False),
        sa.Column("username", sa.String(128), nullable=False),
        sa.Column("encrypted_password", sa.Text(), nullable=False),
        sa.Column("ssl_mode", sa.String(32), nullable=False, server_default="prefer"),
        sa.Column("is_read_only", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("connect_timeout_sec", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("statement_timeout_ms", sa.Integer(), nullable=False, server_default="5000"),
        sa.Column("pg_version", sa.String(255), nullable=True),
        sa.Column("pg_stat_statements_available", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(32), nullable=False, server_default="untested"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "schema_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("schema_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("table_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("index_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("schema_payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_schema_snapshots_connection_id", "schema_snapshots", ["connection_id"])

    op.create_table(
        "query_fingerprints",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint_hash", sa.String(64), nullable=False),
        sa.Column("normalized_sql", sa.Text(), nullable=False),
        sa.Column("sample_sql", sa.Text(), nullable=False),
        sa.Column("query_type", sa.String(32), nullable=False, server_default="OTHER"),
        sa.Column("tables_referenced", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("connection_id", "fingerprint_hash", name="uq_connection_fingerprint"),
    )
    op.create_index("ix_query_fingerprints_connection_id", "query_fingerprints", ["connection_id"])
    op.create_index("ix_query_fingerprints_fingerprint_hash", "query_fingerprints", ["fingerprint_hash"])

    op.create_table(
        "query_stat_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint_id", sa.String(36), sa.ForeignKey("query_fingerprints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pg_queryid", sa.String(64), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("measurement_type", sa.String(32), nullable=False, server_default="cumulative"),
        sa.Column("calls", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_exec_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("mean_exec_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("min_exec_time_ms", sa.Float(), nullable=True),
        sa.Column("max_exec_time_ms", sa.Float(), nullable=True),
        sa.Column("rows", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("shared_blks_hit", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("shared_blks_read", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("temp_blks_written", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("delta_calls", sa.BigInteger(), nullable=True),
        sa.Column("delta_total_exec_time_ms", sa.Float(), nullable=True),
        sa.Column("delta_rows", sa.BigInteger(), nullable=True),
        sa.Column("window_seconds", sa.Float(), nullable=True),
    )
    op.create_index("ix_query_stat_snapshots_connection_id", "query_stat_snapshots", ["connection_id"])
    op.create_index("ix_query_stat_snapshots_fingerprint_id", "query_stat_snapshots", ["fingerprint_id"])
    op.create_index("ix_query_stat_snapshots_captured_at", "query_stat_snapshots", ["captured_at"])

    op.create_table(
        "diagnostic_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint_id", sa.String(36), sa.ForeignKey("query_fingerprints.id", ondelete="CASCADE"), nullable=True),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("recommendation", sa.Text(), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_diagnostic_findings_connection_id", "diagnostic_findings", ["connection_id"])
    op.create_index("ix_diagnostic_findings_fingerprint_id", "diagnostic_findings", ["fingerprint_id"])
    op.create_index("ix_diagnostic_findings_rule_code", "diagnostic_findings", ["rule_code"])
    op.create_index("ix_diagnostic_findings_severity", "diagnostic_findings", ["severity"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("connection_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False, server_default="system"),
        sa.Column("status", sa.String(32), nullable=False, server_default="success"),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_connection_id", "audit_logs", ["connection_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("diagnostic_findings")
    op.drop_table("query_stat_snapshots")
    op.drop_table("query_fingerprints")
    op.drop_table("schema_snapshots")
    op.drop_table("database_connections")
