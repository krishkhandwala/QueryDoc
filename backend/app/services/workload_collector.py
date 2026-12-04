from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import psycopg2
import psycopg2.extras
from sqlalchemy import desc
from sqlalchemy.orm import Session
from app.core.logging import get_logger
from app.db.models import DatabaseConnection, QueryFingerprint, QueryStatSnapshot
from app.services.connection_manager import (
    ConnectionManager,
    ExtensionUnavailableError,
    TargetPermissionError,
)
from app.services.fingerprinter import QueryFingerprinter

logger = get_logger(__name__)


@dataclass
class CollectionSummary:
    connection_id: str
    captured_at: datetime
    queries_observed: int
    fingerprints_upserted: int
    snapshots_created: int
    windowed_deltas_computed: int


class WorkloadCollector:
    """
    Collects query execution statistics from PostgreSQL `pg_stat_statements`.
    Clearly separates cumulative counters from computed time-windowed deltas.
    """

    def __init__(
        self,
        conn_manager: ConnectionManager | None = None,
        fingerprinter: QueryFingerprinter | None = None,
    ) -> None:
        self.conn_manager = conn_manager or ConnectionManager()
        self.fingerprinter = fingerprinter or QueryFingerprinter()

    def fetch_raw_statements(
        self, conn_model: DatabaseConnection, limit: int = 200
    ) -> List[Dict[str, Any]]:
        with self.conn_manager.open_readonly_connection(conn_model) as pg_conn:
            with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                # Verify extension installed
                cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'")
                if cur.fetchone() is None:
                    raise ExtensionUnavailableError(
                        "pg_stat_statements extension is not installed on the target database."
                    )

                # Detect PG 13+ column naming (total_exec_time) vs PG 12 (total_time)
                cur.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_name = 'pg_stat_statements'
                    """
                )
                cols = {r["column_name"] for r in cur.fetchall()}
                time_prefix = "exec_time" if "total_exec_time" in cols else "time"

                try:
                    cur.execute(
                        f"""
                        SELECT
                            queryid::text AS pg_queryid,
                            query,
                            calls,
                            total_{time_prefix} AS total_exec_time_ms,
                            mean_{time_prefix} AS mean_exec_time_ms,
                            min_{time_prefix} AS min_exec_time_ms,
                            max_{time_prefix} AS max_exec_time_ms,
                            rows,
                            shared_blks_hit,
                            shared_blks_read,
                            temp_blks_written
                        FROM pg_stat_statements
                        WHERE query IS NOT NULL
                          AND query NOT ILIKE '%pg_stat_statements%'
                          AND query NOT ILIKE '%information_schema%'
                          AND query NOT ILIKE '%pg_catalog%'
                          AND calls > 0
                        ORDER BY total_{time_prefix} DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
                    return [dict(r) for r in cur.fetchall()]
                except psycopg2.errors.InsufficientPrivilege as exc:
                    raise TargetPermissionError(
                        "Insufficient privileges to read pg_stat_statements. Grant pg_read_all_stats."
                    ) from exc

    def collect_and_store(
        self,
        db: Session,
        conn_model: DatabaseConnection,
        raw_rows: Optional[List[Dict[str, Any]]] = None,
        limit: int = 200,
    ) -> CollectionSummary:
        """
        Collects statements from PostgreSQL (or accepts injected `raw_rows` for testing),
        fingerprints them, persists cumulative stats, and computes time-window deltas.
        """
        rows = raw_rows if raw_rows is not None else self.fetch_raw_statements(conn_model, limit=limit)
        now = datetime.now(timezone.utc)

        # Group equivalent fingerprinted queries within the same capture batch
        grouped: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            sql_text = (row.get("query") or "").strip()
            if not sql_text:
                continue
            fp_res = self.fingerprinter.fingerprint(sql_text)
            h = fp_res.fingerprint_hash
            if h not in grouped:
                grouped[h] = {
                    "fp_res": fp_res,
                    "sample_sql": sql_text,
                    "pg_queryid": str(row.get("pg_queryid")) if row.get("pg_queryid") is not None else None,
                    "calls": int(row.get("calls", 0)),
                    "total_exec_time_ms": float(row.get("total_exec_time_ms", 0.0)),
                    "min_exec_time_ms": float(row["min_exec_time_ms"]) if row.get("min_exec_time_ms") is not None else None,
                    "max_exec_time_ms": float(row["max_exec_time_ms"]) if row.get("max_exec_time_ms") is not None else None,
                    "rows": int(row.get("rows", 0)),
                    "shared_blks_hit": int(row.get("shared_blks_hit", 0)),
                    "shared_blks_read": int(row.get("shared_blks_read", 0)),
                    "temp_blks_written": int(row.get("temp_blks_written", 0)),
                }
            else:
                g = grouped[h]
                g["calls"] += int(row.get("calls", 0))
                g["total_exec_time_ms"] += float(row.get("total_exec_time_ms", 0.0))
                g["rows"] += int(row.get("rows", 0))
                g["shared_blks_hit"] += int(row.get("shared_blks_hit", 0))
                g["shared_blks_read"] += int(row.get("shared_blks_read", 0))
                g["temp_blks_written"] += int(row.get("temp_blks_written", 0))
                if row.get("min_exec_time_ms") is not None:
                    v = float(row["min_exec_time_ms"])
                    g["min_exec_time_ms"] = v if g["min_exec_time_ms"] is None else min(g["min_exec_time_ms"], v)
                if row.get("max_exec_time_ms") is not None:
                    v = float(row["max_exec_time_ms"])
                    g["max_exec_time_ms"] = v if g["max_exec_time_ms"] is None else max(g["max_exec_time_ms"], v)

        fingerprints_upserted = 0
        snapshots_created = 0
        windowed_deltas = 0

        for h, data in grouped.items():
            fp_res = data["fp_res"]
            fp_model = (
                db.query(QueryFingerprint)
                .filter(
                    QueryFingerprint.connection_id == conn_model.id,
                    QueryFingerprint.fingerprint_hash == h,
                )
                .first()
            )
            if fp_model is None:
                fp_model = QueryFingerprint(
                    connection_id=conn_model.id,
                    fingerprint_hash=h,
                    normalized_sql=fp_res.normalized_sql,
                    sample_sql=data["sample_sql"],
                    query_type=fp_res.query_type,
                    tables_referenced=fp_res.tables_referenced,
                    first_seen_at=now,
                    last_seen_at=now,
                )
                db.add(fp_model)
                db.flush()
            else:
                fp_model.last_seen_at = now
                if not fp_model.tables_referenced and fp_res.tables_referenced:
                    fp_model.tables_referenced = fp_res.tables_referenced
            fingerprints_upserted += 1

            # Fetch most recent snapshot for time-window delta computation
            prev = (
                db.query(QueryStatSnapshot)
                .filter(QueryStatSnapshot.fingerprint_id == fp_model.id)
                .order_by(desc(QueryStatSnapshot.captured_at))
                .first()
            )

            calls = data["calls"]
            total_ms = data["total_exec_time_ms"]
            mean_ms = (total_ms / calls) if calls > 0 else 0.0

            delta_calls: Optional[int] = None
            delta_total_ms: Optional[float] = None
            delta_rows: Optional[int] = None
            window_seconds: Optional[float] = None
            measurement_type = "cumulative"

            if prev is not None and calls >= prev.calls and total_ms >= prev.total_exec_time_ms:
                prev_ts = prev.captured_at
                if prev_ts.tzinfo is None:
                    prev_ts = prev_ts.replace(tzinfo=timezone.utc)
                elapsed = (now - prev_ts).total_seconds()
                if elapsed > 0:
                    delta_calls = calls - prev.calls
                    delta_total_ms = round(total_ms - prev.total_exec_time_ms, 4)
                    delta_rows = max(0, data["rows"] - prev.rows)
                    window_seconds = round(elapsed, 3)
                    measurement_type = "window_delta"
                    windowed_deltas += 1

            snap = QueryStatSnapshot(
                connection_id=conn_model.id,
                fingerprint_id=fp_model.id,
                pg_queryid=data["pg_queryid"],
                captured_at=now,
                measurement_type=measurement_type,
                calls=calls,
                total_exec_time_ms=round(total_ms, 4),
                mean_exec_time_ms=round(mean_ms, 4),
                min_exec_time_ms=data["min_exec_time_ms"],
                max_exec_time_ms=data["max_exec_time_ms"],
                rows=data["rows"],
                shared_blks_hit=data["shared_blks_hit"],
                shared_blks_read=data["shared_blks_read"],
                temp_blks_written=data["temp_blks_written"],
                delta_calls=delta_calls,
                delta_total_exec_time_ms=delta_total_ms,
                delta_rows=delta_rows,
                window_seconds=window_seconds,
            )
            db.add(snap)
            snapshots_created += 1

        db.commit()
        logger.info(
            "Workload collection completed",
            extra={"connection_id": conn_model.id, "status": "success"},
        )
        return CollectionSummary(
            connection_id=conn_model.id,
            captured_at=now,
            queries_observed=len(rows),
            fingerprints_upserted=fingerprints_upserted,
            snapshots_created=snapshots_created,
            windowed_deltas_computed=windowed_deltas,
        )
