from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class ConnectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    host: str = Field(..., min_length=1, max_length=255)
    port: int = Field(5432, ge=1, le=65535)
    database: str = Field(..., min_length=1, max_length=128)
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1)
    ssl_mode: str = Field("prefer")
    connect_timeout_sec: int = Field(5, ge=1, le=30)
    statement_timeout_ms: int = Field(5000, ge=100, le=30000)


class ConnectionResponse(BaseModel):
    """Public connection representation — never exposes credentials."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    host: str
    port: int
    database: str
    username: str
    ssl_mode: str
    is_read_only: bool
    connect_timeout_sec: int
    statement_timeout_ms: int
    pg_version: Optional[str] = None
    pg_stat_statements_available: bool
    status: str
    last_error: Optional[str] = None
    last_tested_at: Optional[datetime] = None
    created_at: datetime


class ConnectionTestResponse(BaseModel):
    success: bool
    pg_version: Optional[str] = None
    pg_version_num: Optional[int] = None
    pg_stat_statements_available: bool = False
    pg_stat_statements_error: Optional[str] = None
    read_only_enforced: bool = True
    error: Optional[str] = None
    tested_at: datetime


class SchemaSnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    connection_id: str
    captured_at: datetime
    schema_count: int
    table_count: int
    index_count: int
    schema_payload: Dict[str, Any]


class WorkloadCollectResponse(BaseModel):
    connection_id: str
    captured_at: datetime
    queries_observed: int
    fingerprints_upserted: int
    snapshots_created: int
    windowed_deltas_computed: int


class QueryStatItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    captured_at: datetime
    measurement_type: str
    calls: int
    total_exec_time_ms: float
    mean_exec_time_ms: float
    min_exec_time_ms: Optional[float] = None
    max_exec_time_ms: Optional[float] = None
    rows: int
    shared_blks_hit: int
    shared_blks_read: int
    temp_blks_written: int
    delta_calls: Optional[int] = None
    delta_total_exec_time_ms: Optional[float] = None
    delta_rows: Optional[int] = None
    window_seconds: Optional[float] = None


class QueryExplorerItem(BaseModel):
    id: str
    fingerprint_hash: str
    normalized_sql: str
    sample_sql: str
    query_type: str
    tables_referenced: List[str]
    first_seen_at: datetime
    last_seen_at: datetime
    latest_stats: Optional[QueryStatItem] = None
    findings_count: int = 0


class DiagnosticFindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    connection_id: str
    fingerprint_id: Optional[str] = None
    rule_code: str
    severity: str
    category: str
    title: str
    summary: str
    evidence: Dict[str, Any]
    recommendation: str
    detected_at: datetime


class QueryDetailResponse(BaseModel):
    query: QueryExplorerItem
    history: List[QueryStatItem]
    findings: List[DiagnosticFindingResponse]


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    connection_id: Optional[str] = None
    action: str
    actor: str
    status: str
    details: Dict[str, Any]
    created_at: datetime
