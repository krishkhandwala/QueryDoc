from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session
from app.api.schemas import (
    AuditLogResponse,
    ConnectionCreate,
    ConnectionResponse,
    ConnectionTestResponse,
    DiagnosticFindingResponse,
    QueryDetailResponse,
    QueryExplorerItem,
    QueryStatItem,
    SchemaSnapshotResponse,
    WorkloadCollectResponse,
)
from app.core.security import get_cipher
from app.db.base import get_db
from app.db.models import (
    AuditLog,
    DatabaseConnection,
    DiagnosticFinding,
    QueryFingerprint,
    QueryStatSnapshot,
    SchemaSnapshot,
)
from app.services.connection_manager import (
    ConnectionManager,
    ExtensionUnavailableError,
    TargetDatabaseError,
    TargetPermissionError,
)
from app.services.diagnostics import DiagnosticEngine
from app.services.safety import SafetyGuard, SafetyViolationError
from app.services.schema_extractor import SchemaExtractor
from app.services.workload_collector import WorkloadCollector

router = APIRouter(prefix="/api/v1", tags=["QueryDoctor"])


def _get_connection_or_404(db: Session, connection_id: str) -> DatabaseConnection:
    conn = db.query(DatabaseConnection).filter(DatabaseConnection.id == connection_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Database connection not found.")
    return conn


@router.post("/connections", response_model=ConnectionResponse, status_code=status.HTTP_201_CREATED)
def create_connection(payload: ConnectionCreate, db: Session = Depends(get_db)):
    """Register a PostgreSQL instance for read-only monitoring. Credentials are encrypted at rest."""
    try:
        SafetyGuard.validate_connection_params(
            host=payload.host,
            port=payload.port,
            database=payload.database,
            username=payload.username,
            ssl_mode=payload.ssl_mode,
            connect_timeout_sec=payload.connect_timeout_sec,
            statement_timeout_ms=payload.statement_timeout_ms,
        )
    except SafetyViolationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = db.query(DatabaseConnection).filter(DatabaseConnection.name == payload.name).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Connection named '{payload.name}' already exists.")

    cipher = get_cipher()
    conn = DatabaseConnection(
        name=payload.name.strip(),
        host=payload.host.strip(),
        port=payload.port,
        database=payload.database.strip(),
        username=payload.username.strip(),
        encrypted_password=cipher.encrypt(payload.password),
        ssl_mode=payload.ssl_mode,
        is_read_only=True,
        connect_timeout_sec=payload.connect_timeout_sec,
        statement_timeout_ms=payload.statement_timeout_ms,
        status="untested",
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)

    SafetyGuard.record_audit(
        db,
        action="connection_create",
        connection_id=conn.id,
        details={"name": conn.name, "host": conn.host, "port": conn.port, "database": conn.database},
    )
    return conn


@router.get("/connections", response_model=List[ConnectionResponse])
def list_connections(db: Session = Depends(get_db)):
    """List all registered PostgreSQL connections (credentials are never returned)."""
    return db.query(DatabaseConnection).order_by(desc(DatabaseConnection.created_at)).all()


@router.get("/connections/{connection_id}", response_model=ConnectionResponse)
def get_connection(connection_id: str, db: Session = Depends(get_db)):
    return _get_connection_or_404(db, connection_id)


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connection(connection_id: str, db: Session = Depends(get_db)):
    conn = _get_connection_or_404(db, connection_id)
    name = conn.name
    db.delete(conn)
    db.commit()
    SafetyGuard.record_audit(
        db, action="connection_delete", connection_id=connection_id, details={"name": name}
    )


@router.post("/connections/{connection_id}/test", response_model=ConnectionTestResponse)
def test_connection(connection_id: str, db: Session = Depends(get_db)):
    """Test read-only connectivity, retrieve PostgreSQL version, and verify pg_stat_statements."""
    conn = _get_connection_or_404(db, connection_id)
    result = ConnectionManager().test_connection(conn)

    conn.last_tested_at = result.tested_at
    if result.success:
        conn.status = "connected"
        conn.pg_version = result.pg_version
        conn.pg_stat_statements_available = result.pg_stat_statements_available
        conn.last_error = result.pg_stat_statements_error
    else:
        conn.status = "error"
        conn.last_error = result.error
    db.commit()

    SafetyGuard.record_audit(
        db,
        action="connection_test",
        connection_id=conn.id,
        status="success" if result.success else "failed",
        details={
            "pg_version": result.pg_version,
            "pg_stat_statements_available": result.pg_stat_statements_available,
            "error": result.error,
        },
    )
    return ConnectionTestResponse(**result.__dict__)


@router.post("/connections/{connection_id}/schema/extract", response_model=SchemaSnapshotResponse)
def extract_schema(connection_id: str, db: Session = Depends(get_db)):
    """Extract schemas, tables, columns, constraints, indexes, and table stats from PostgreSQL."""
    conn = _get_connection_or_404(db, connection_id)
    try:
        payload = SchemaExtractor().extract(conn)
    except TargetPermissionError as exc:
        SafetyGuard.record_audit(db, action="schema_extract", connection_id=conn.id, status="forbidden", details={"error": str(exc)})
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TargetDatabaseError as exc:
        SafetyGuard.record_audit(db, action="schema_extract", connection_id=conn.id, status="failed", details={"error": str(exc)})
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    summary = payload.get("summary", {})
    snap = SchemaSnapshot(
        connection_id=conn.id,
        schema_count=summary.get("schema_count", 0),
        table_count=summary.get("table_count", 0),
        index_count=summary.get("index_count", 0),
        schema_payload=payload,
    )
    db.add(snap)
    db.commit()
    db.refresh(snap)

    SafetyGuard.record_audit(db, action="schema_extract", connection_id=conn.id, details=summary)
    return snap


@router.get("/connections/{connection_id}/schema", response_model=SchemaSnapshotResponse)
def get_latest_schema(connection_id: str, db: Session = Depends(get_db)):
    """Return the latest captured schema snapshot for a connection."""
    _get_connection_or_404(db, connection_id)
    snap = (
        db.query(SchemaSnapshot)
        .filter(SchemaSnapshot.connection_id == connection_id)
        .order_by(desc(SchemaSnapshot.captured_at))
        .first()
    )
    if not snap:
        raise HTTPException(status_code=404, detail="No schema snapshot captured yet. Run schema extraction first.")
    return snap


@router.post("/connections/{connection_id}/workload/collect", response_model=WorkloadCollectResponse)
def collect_workload(
    connection_id: str,
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """Collect query execution statistics from pg_stat_statements and compute time-windowed deltas."""
    conn = _get_connection_or_404(db, connection_id)
    try:
        summary = WorkloadCollector().collect_and_store(db, conn, limit=limit)
    except ExtensionUnavailableError as exc:
        SafetyGuard.record_audit(db, action="workload_collect", connection_id=conn.id, status="unavailable", details={"error": str(exc)})
        raise HTTPException(status_code=412, detail=str(exc)) from exc
    except TargetPermissionError as exc:
        SafetyGuard.record_audit(db, action="workload_collect", connection_id=conn.id, status="forbidden", details={"error": str(exc)})
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TargetDatabaseError as exc:
        SafetyGuard.record_audit(db, action="workload_collect", connection_id=conn.id, status="failed", details={"error": str(exc)})
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    SafetyGuard.record_audit(
        db,
        action="workload_collect",
        connection_id=conn.id,
        details={
            "queries_observed": summary.queries_observed,
            "fingerprints_upserted": summary.fingerprints_upserted,
            "windowed_deltas_computed": summary.windowed_deltas_computed,
        },
    )
    return WorkloadCollectResponse(**summary.__dict__)


@router.get("/connections/{connection_id}/queries", response_model=List[QueryExplorerItem])
def list_queries(
    connection_id: str,
    search: Optional[str] = Query(None, description="Substring filter on normalized or sample SQL"),
    query_type: Optional[str] = Query(None, description="Filter by SQL type (SELECT, INSERT, UPDATE, DELETE)"),
    min_mean_ms: Optional[float] = Query(None, ge=0.0),
    min_total_ms: Optional[float] = Query(None, ge=0.0),
    sort_by: str = Query("total_exec_time_ms", pattern="^(total_exec_time_ms|mean_exec_time_ms|calls|rows)$"),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
):
    """Query Explorer endpoint: browse, search, filter, and sort observed query fingerprints."""
    _get_connection_or_404(db, connection_id)
    fps = (
        db.query(QueryFingerprint)
        .filter(QueryFingerprint.connection_id == connection_id)
        .all()
    )

    items: List[QueryExplorerItem] = []
    q_search = search.lower().strip() if search else None
    q_type = query_type.upper().strip() if query_type else None

    for fp in fps:
        if q_type and fp.query_type.upper() != q_type:
            continue
        if q_search and q_search not in fp.normalized_sql.lower() and q_search not in fp.sample_sql.lower():
            continue

        latest = (
            db.query(QueryStatSnapshot)
            .filter(QueryStatSnapshot.fingerprint_id == fp.id)
            .order_by(desc(QueryStatSnapshot.captured_at))
            .first()
        )
        if min_mean_ms is not None and (not latest or latest.mean_exec_time_ms < min_mean_ms):
            continue
        if min_total_ms is not None and (not latest or latest.total_exec_time_ms < min_total_ms):
            continue

        findings_count = (
            db.query(DiagnosticFinding)
            .filter(DiagnosticFinding.fingerprint_id == fp.id)
            .count()
        )

        items.append(
            QueryExplorerItem(
                id=fp.id,
                fingerprint_hash=fp.fingerprint_hash,
                normalized_sql=fp.normalized_sql,
                sample_sql=fp.sample_sql,
                query_type=fp.query_type,
                tables_referenced=fp.tables_referenced or [],
                first_seen_at=fp.first_seen_at,
                last_seen_at=fp.last_seen_at,
                latest_stats=QueryStatItem.model_validate(latest) if latest else None,
                findings_count=findings_count,
            )
        )

    reverse = sort_dir == "desc"
    items.sort(
        key=lambda x: getattr(x.latest_stats, sort_by, 0) if x.latest_stats else 0,
        reverse=reverse,
    )
    return items


@router.get("/connections/{connection_id}/queries/{fingerprint_id}", response_model=QueryDetailResponse)
def get_query_detail(connection_id: str, fingerprint_id: str, db: Session = Depends(get_db)):
    """Return detailed query metadata, historical stat snapshots, and diagnostic findings."""
    _get_connection_or_404(db, connection_id)
    fp = (
        db.query(QueryFingerprint)
        .filter(
            QueryFingerprint.connection_id == connection_id,
            QueryFingerprint.id == fingerprint_id,
        )
        .first()
    )
    if not fp:
        raise HTTPException(status_code=404, detail="Query fingerprint not found.")

    history = (
        db.query(QueryStatSnapshot)
        .filter(QueryStatSnapshot.fingerprint_id == fp.id)
        .order_by(QueryStatSnapshot.captured_at.asc())
        .all()
    )
    findings = (
        db.query(DiagnosticFinding)
        .filter(DiagnosticFinding.fingerprint_id == fp.id)
        .order_by(desc(DiagnosticFinding.detected_at))
        .all()
    )

    latest = history[-1] if history else None
    item = QueryExplorerItem(
        id=fp.id,
        fingerprint_hash=fp.fingerprint_hash,
        normalized_sql=fp.normalized_sql,
        sample_sql=fp.sample_sql,
        query_type=fp.query_type,
        tables_referenced=fp.tables_referenced or [],
        first_seen_at=fp.first_seen_at,
        last_seen_at=fp.last_seen_at,
        latest_stats=QueryStatItem.model_validate(latest) if latest else None,
        findings_count=len(findings),
    )
    return QueryDetailResponse(
        query=item,
        history=[QueryStatItem.model_validate(h) for h in history],
        findings=[DiagnosticFindingResponse.model_validate(f) for f in findings],
    )


@router.post("/connections/{connection_id}/diagnostics/run", response_model=List[DiagnosticFindingResponse])
def run_diagnostics(connection_id: str, db: Session = Depends(get_db)):
    """Run deterministic performance diagnostic rules against collected workload & schema data."""
    conn = _get_connection_or_404(db, connection_id)
    findings = DiagnosticEngine().run_for_connection(db, conn)
    SafetyGuard.record_audit(
        db,
        action="diagnostics_run",
        connection_id=conn.id,
        details={"findings_count": len(findings)},
    )
    return findings


@router.get("/connections/{connection_id}/diagnostics", response_model=List[DiagnosticFindingResponse])
def list_diagnostics(
    connection_id: str,
    severity: Optional[str] = Query(None),
    rule_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    _get_connection_or_404(db, connection_id)
    q = db.query(DiagnosticFinding).filter(DiagnosticFinding.connection_id == connection_id)
    if severity:
        q = q.filter(DiagnosticFinding.severity == severity.lower())
    if rule_code:
        q = q.filter(DiagnosticFinding.rule_code == rule_code.upper())
    return q.order_by(desc(DiagnosticFinding.detected_at)).all()


@router.get("/audit-logs", response_model=List[AuditLogResponse])
def list_audit_logs(
    connection_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog)
    if connection_id:
        q = q.filter(AuditLog.connection_id == connection_id)
    return q.order_by(desc(AuditLog.created_at)).limit(limit).all()
