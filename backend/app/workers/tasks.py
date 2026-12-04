from typing import Any, Dict
from app.db.base import SessionLocal
from app.db.models import DatabaseConnection, SchemaSnapshot
from app.services.diagnostics import DiagnosticEngine
from app.services.safety import SafetyGuard
from app.services.schema_extractor import SchemaExtractor
from app.services.workload_collector import WorkloadCollector
from app.workers.celery_app import celery_app


@celery_app.task(name="querydoctor.extract_schema")
def extract_schema_task(connection_id: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        conn = db.query(DatabaseConnection).filter(DatabaseConnection.id == connection_id).first()
        if not conn:
            return {"status": "error", "error": "Connection not found"}
        payload = SchemaExtractor().extract(conn)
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
        SafetyGuard.record_audit(db, action="schema_extract", connection_id=conn.id, actor="celery", details=summary)
        return {"status": "success", "snapshot_id": snap.id, **summary}
    finally:
        db.close()


@celery_app.task(name="querydoctor.collect_workload")
def collect_workload_task(connection_id: str, limit: int = 200) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        conn = db.query(DatabaseConnection).filter(DatabaseConnection.id == connection_id).first()
        if not conn:
            return {"status": "error", "error": "Connection not found"}
        res = WorkloadCollector().collect_and_store(db, conn, limit=limit)
        SafetyGuard.record_audit(
            db,
            action="workload_collect",
            connection_id=conn.id,
            actor="celery",
            details={"queries_observed": res.queries_observed, "snapshots_created": res.snapshots_created},
        )
        return {
            "status": "success",
            "queries_observed": res.queries_observed,
            "fingerprints_upserted": res.fingerprints_upserted,
            "snapshots_created": res.snapshots_created,
        }
    finally:
        db.close()


@celery_app.task(name="querydoctor.run_diagnostics")
def run_diagnostics_task(connection_id: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        conn = db.query(DatabaseConnection).filter(DatabaseConnection.id == connection_id).first()
        if not conn:
            return {"status": "error", "error": "Connection not found"}
        findings = DiagnosticEngine().run_for_connection(db, conn)
        SafetyGuard.record_audit(
            db,
            action="diagnostics_run",
            connection_id=conn.id,
            actor="celery",
            details={"findings_count": len(findings)},
        )
        return {"status": "success", "findings_count": len(findings)}
    finally:
        db.close()
