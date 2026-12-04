import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class DatabaseConnection(Base):
    __tablename__ = "database_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=5432)
    database: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_password: Mapped[str] = mapped_column(Text, nullable=False)
    ssl_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="prefer")
    is_read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    connect_timeout_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    statement_timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=5000)

    pg_version: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    pg_stat_statements_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="untested")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    schema_snapshots: Mapped[List["SchemaSnapshot"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan"
    )
    query_fingerprints: Mapped[List["QueryFingerprint"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan"
    )
    diagnostic_findings: Mapped[List["DiagnosticFinding"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan"
    )


class SchemaSnapshot(Base):
    __tablename__ = "schema_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    connection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    schema_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    table_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    index_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    schema_payload: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)

    connection: Mapped["DatabaseConnection"] = relationship(back_populates="schema_snapshots")


class QueryFingerprint(Base):
    __tablename__ = "query_fingerprints"
    __table_args__ = (
        UniqueConstraint("connection_id", "fingerprint_hash", name="uq_connection_fingerprint"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    connection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fingerprint_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    normalized_sql: Mapped[str] = mapped_column(Text, nullable=False)
    sample_sql: Mapped[str] = mapped_column(Text, nullable=False)
    query_type: Mapped[str] = mapped_column(String(32), nullable=False, default="OTHER")
    tables_referenced: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    connection: Mapped["DatabaseConnection"] = relationship(back_populates="query_fingerprints")
    stat_snapshots: Mapped[List["QueryStatSnapshot"]] = relationship(
        back_populates="fingerprint", cascade="all, delete-orphan"
    )
    findings: Mapped[List["DiagnosticFinding"]] = relationship(
        back_populates="fingerprint", cascade="all, delete-orphan"
    )


class QueryStatSnapshot(Base):
    __tablename__ = "query_stat_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    connection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fingerprint_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("query_fingerprints.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pg_queryid: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)

    # Explicitly distinguish cumulative pg_stat_statements counters vs computed time-window deltas
    measurement_type: Mapped[str] = mapped_column(String(32), nullable=False, default="cumulative")

    calls: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_exec_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mean_exec_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    min_exec_time_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_exec_time_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    shared_blks_hit: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    shared_blks_read: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    temp_blks_written: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    # Time-windowed deltas computed against the previous snapshot (None on initial baseline capture)
    delta_calls: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    delta_total_exec_time_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    delta_rows: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    window_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    fingerprint: Mapped["QueryFingerprint"] = relationship(back_populates="stat_snapshots")


class DiagnosticFinding(Base):
    __tablename__ = "diagnostic_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    connection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("database_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fingerprint_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("query_fingerprints.id", ondelete="CASCADE"), nullable=True, index=True
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    connection: Mapped["DatabaseConnection"] = relationship(back_populates="diagnostic_findings")
    fingerprint: Mapped[Optional["QueryFingerprint"]] = relationship(back_populates="findings")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    connection_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
    details: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)
