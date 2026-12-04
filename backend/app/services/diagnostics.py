from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from sqlalchemy import desc
from sqlalchemy.orm import Session
from app.core.logging import get_logger
from app.db.models import (
    DatabaseConnection,
    DiagnosticFinding,
    QueryFingerprint,
    QueryStatSnapshot,
    SchemaSnapshot,
)
from app.services.fingerprinter import QueryFingerprinter

logger = get_logger(__name__)


@dataclass
class DiagnosticCandidate:
    rule_code: str
    severity: str
    category: str
    title: str
    summary: str
    evidence: Dict[str, Any] = field(default_factory=dict)
    recommendation: str = ""
    fingerprint_id: Optional[str] = None


class DiagnosticEngine:
    """
    Deterministic, evidence-backed performance diagnostic engine.
    Evaluates observed workload statistics, SQL AST structure, and schema metadata.
    Never emits unsupported claims when required evidence is absent.
    """

    def __init__(self, fingerprinter: QueryFingerprinter | None = None) -> None:
        self.fingerprinter = fingerprinter or QueryFingerprinter()

    def run_for_connection(
        self, db: Session, conn_model: DatabaseConnection
    ) -> List[DiagnosticFinding]:
        # Load latest schema snapshot (if available)
        latest_schema = (
            db.query(SchemaSnapshot)
            .filter(SchemaSnapshot.connection_id == conn_model.id)
            .order_by(desc(SchemaSnapshot.captured_at))
            .first()
        )
        schema_payload = latest_schema.schema_payload if latest_schema else None

        # Load all fingerprints and their latest stat snapshots
        fingerprints = (
            db.query(QueryFingerprint)
            .filter(QueryFingerprint.connection_id == conn_model.id)
            .all()
        )
        latest_stats: Dict[str, QueryStatSnapshot] = {}
        for fp in fingerprints:
            snap = (
                db.query(QueryStatSnapshot)
                .filter(QueryStatSnapshot.fingerprint_id == fp.id)
                .order_by(desc(QueryStatSnapshot.captured_at))
                .first()
            )
            if snap is not None:
                latest_stats[fp.id] = snap

        candidates = self.evaluate(
            fingerprints=fingerprints,
            latest_stats=latest_stats,
            schema_payload=schema_payload,
        )

        # Replace previous findings for this connection with fresh deterministic run
        db.query(DiagnosticFinding).filter(
            DiagnosticFinding.connection_id == conn_model.id
        ).delete()

        now = datetime.now(timezone.utc)
        persisted: List[DiagnosticFinding] = []
        for c in candidates:
            finding = DiagnosticFinding(
                connection_id=conn_model.id,
                fingerprint_id=c.fingerprint_id,
                rule_code=c.rule_code,
                severity=c.severity,
                category=c.category,
                title=c.title,
                summary=c.summary,
                evidence=c.evidence,
                recommendation=c.recommendation,
                detected_at=now,
            )
            db.add(finding)
            persisted.append(finding)

        db.commit()
        for f in persisted:
            db.refresh(f)

        logger.info(
            "Diagnostics completed",
            extra={"connection_id": conn_model.id, "status": "success"},
        )
        return persisted

    def evaluate(
        self,
        fingerprints: List[QueryFingerprint],
        latest_stats: Dict[str, QueryStatSnapshot],
        schema_payload: Optional[Dict[str, Any]] = None,
    ) -> List[DiagnosticCandidate]:
        findings: List[DiagnosticCandidate] = []
        table_index_map = self._build_table_lookup(schema_payload) if schema_payload else {}

        total_workload_ms = sum(
            s.total_exec_time_ms for s in latest_stats.values() if s.total_exec_time_ms > 0
        )

        # 1. Table-level sequential scan diagnostics (requires schema metadata)
        for t_name, t_meta in table_index_map.items():
            approx_rows = int(t_meta.get("approx_row_count", 0))
            seq_scan = int(t_meta.get("seq_scan", 0))
            idx_scan = int(t_meta.get("idx_scan", 0))
            if approx_rows >= 5000 and seq_scan >= 20 and seq_scan > idx_scan * 2:
                findings.append(
                    DiagnosticCandidate(
                        rule_code="POTENTIAL_SEQ_SCAN",
                        severity="high" if approx_rows >= 25000 else "medium",
                        category="table_access",
                        title=f"High sequential scan ratio on table '{t_name}'",
                        summary=(
                            f"Table '{t_name}' (~{approx_rows:,} rows) recorded {seq_scan:,} sequential scans "
                            f"versus {idx_scan:,} index scans."
                        ),
                        evidence={
                            "table": t_name,
                            "approx_row_count": approx_rows,
                            "seq_scan": seq_scan,
                            "idx_scan": idx_scan,
                            "seq_tup_read": int(t_meta.get("seq_tup_read", 0)),
                        },
                        recommendation=(
                            f"Inspect frequent predicates filtering '{t_name}' and consider adding B-tree "
                            f"indexes on high-selectivity filter or join columns."
                        ),
                    )
                )

        # 2. Query-level deterministic rules
        for fp in fingerprints:
            stat = latest_stats.get(fp.id)
            if stat is None or stat.calls <= 0:
                continue

            parsed = self.fingerprinter.fingerprint(fp.sample_sql)
            share_pct = (stat.total_exec_time_ms / total_workload_ms * 100.0) if total_workload_ms > 0 else 0.0
            avg_rows = stat.rows / stat.calls
            total_blks = stat.shared_blks_hit + stat.shared_blks_read
            blks_per_call = total_blks / stat.calls
            cache_hit_ratio = (stat.shared_blks_hit / total_blks) if total_blks > 0 else None

            # Rule A: High total execution time
            if stat.total_exec_time_ms >= 500.0 or (total_workload_ms >= 100.0 and share_pct >= 25.0):
                findings.append(
                    DiagnosticCandidate(
                        rule_code="HIGH_TOTAL_EXEC_TIME",
                        severity="critical" if share_pct >= 40.0 or stat.total_exec_time_ms >= 5000.0 else "high",
                        category="workload_cost",
                        title="Query dominates total database execution time",
                        summary=(
                            f"Consumed {stat.total_exec_time_ms:.1f} ms across {stat.calls:,} calls "
                            f"({share_pct:.1f}% of observed workload)."
                        ),
                        evidence={
                            "total_exec_time_ms": round(stat.total_exec_time_ms, 2),
                            "mean_exec_time_ms": round(stat.mean_exec_time_ms, 2),
                            "calls": stat.calls,
                            "workload_share_pct": round(share_pct, 2),
                        },
                        recommendation=(
                            "Prioritize optimizing this query first; reducing its latency or call frequency "
                            "will yield the highest overall database relief."
                        ),
                        fingerprint_id=fp.id,
                    )
                )

            # Rule B: High-frequency expensive query
            if stat.calls >= 50 and stat.mean_exec_time_ms >= 10.0:
                findings.append(
                    DiagnosticCandidate(
                        rule_code="HIGH_FREQ_EXPENSIVE_QUERY",
                        severity="high" if stat.mean_exec_time_ms >= 50.0 else "medium",
                        category="frequency",
                        title="High-frequency query with elevated per-call latency",
                        summary=(
                            f"Executed {stat.calls:,} times with a mean latency of {stat.mean_exec_time_ms:.2f} ms."
                        ),
                        evidence={
                            "calls": stat.calls,
                            "mean_exec_time_ms": round(stat.mean_exec_time_ms, 2),
                            "total_exec_time_ms": round(stat.total_exec_time_ms, 2),
                        },
                        recommendation=(
                            "Verify index coverage for the lookup predicate, or batch/cache repeated lookups "
                            "(check for N+1 query patterns in the application layer)."
                        ),
                        fingerprint_id=fp.id,
                    )
                )

            # Rule C: Leading wildcard LIKE / ILIKE causing non-sargable scan
            if parsed.has_leading_wildcard_like and stat.mean_exec_time_ms >= 5.0:
                findings.append(
                    DiagnosticCandidate(
                        rule_code="POTENTIAL_SEQ_SCAN",
                        severity="high" if stat.mean_exec_time_ms >= 50.0 else "medium",
                        category="index_usage",
                        title="Leading-wildcard LIKE/ILIKE prevents standard B-tree index usage",
                        summary=(
                            f"Query uses a leading-wildcard pattern ('%...') with mean execution time "
                            f"{stat.mean_exec_time_ms:.2f} ms."
                        ),
                        evidence={
                            "mean_exec_time_ms": round(stat.mean_exec_time_ms, 2),
                            "tables": parsed.tables_referenced,
                        },
                        recommendation=(
                            "Consider a pg_trgm GIN/GiST index for substring search, or PostgreSQL "
                            "full-text search (tsvector + GIN) instead of leading-wildcard LIKE."
                        ),
                        fingerprint_id=fp.id,
                    )
                )

            # Rule D: Excessive row scanning / buffer touches
            if avg_rows >= 1000 or (blks_per_call >= 500 and avg_rows <= 50):
                findings.append(
                    DiagnosticCandidate(
                        rule_code="EXCESSIVE_ROW_SCANNING",
                        severity="high" if blks_per_call >= 2000 or avg_rows >= 5000 else "medium",
                        category="row_scanning",
                        title="Excessive rows returned or buffers scanned per execution",
                        summary=(
                            f"Averages {avg_rows:.1f} rows/call and {blks_per_call:.1f} shared blocks touched/call."
                        ),
                        evidence={
                            "avg_rows_per_call": round(avg_rows, 2),
                            "shared_blks_per_call": round(blks_per_call, 2),
                            "cache_hit_ratio": round(cache_hit_ratio, 4) if cache_hit_ratio is not None else None,
                            "has_offset": parsed.has_offset,
                        },
                        recommendation=(
                            "Add selective predicates or keyset pagination instead of large scans/OFFSET, "
                            "and verify supporting indexes reduce heap page reads."
                        ),
                        fingerprint_id=fp.id,
                    )
                )

            # Rule E: Expensive sorting (temp disk spill or unindexed ORDER BY)
            if stat.temp_blks_written > 0 or (parsed.order_by_columns and stat.mean_exec_time_ms >= 25.0):
                unindexed_order_cols = self._find_unindexed_columns(
                    parsed.tables_referenced, parsed.order_by_columns, table_index_map
                )
                if stat.temp_blks_written > 0 or unindexed_order_cols:
                    findings.append(
                        DiagnosticCandidate(
                            rule_code="EXPENSIVE_SORTING",
                            severity="high" if stat.temp_blks_written > 0 else "medium",
                            category="sorting",
                            title=(
                                "Sort/hash spilled to temporary disk blocks"
                                if stat.temp_blks_written > 0
                                else "Potentially expensive ORDER BY on unindexed column(s)"
                            ),
                            summary=(
                                f"Temp blocks written: {stat.temp_blks_written:,}; "
                                f"mean execution time: {stat.mean_exec_time_ms:.2f} ms."
                            ),
                            evidence={
                                "temp_blks_written": stat.temp_blks_written,
                                "order_by_columns": parsed.order_by_columns,
                                "unindexed_order_columns": unindexed_order_cols,
                                "mean_exec_time_ms": round(stat.mean_exec_time_ms, 2),
                            },
                            recommendation=(
                                "Consider a composite index matching the WHERE + ORDER BY columns to enable "
                                "index-ordered scans, or evaluate work_mem for large analytical sorts."
                            ),
                            fingerprint_id=fp.id,
                        )
                    )

            # Rule F: Missing or ineffective index candidates (only when schema metadata is present)
            if table_index_map and (stat.mean_exec_time_ms >= 5.0 or stat.total_exec_time_ms >= 50.0):
                candidate_cols = self._find_unindexed_columns(
                    parsed.tables_referenced,
                    parsed.where_columns,
                    table_index_map,
                    min_rows=1000,
                )
                if candidate_cols:
                    findings.append(
                        DiagnosticCandidate(
                            rule_code="MISSING_INDEX_CANDIDATE",
                            severity="high" if stat.total_exec_time_ms >= 200.0 else "medium",
                            category="indexing",
                            title="Filter predicate references unindexed column(s) on large table",
                            summary=(
                                f"Unindexed WHERE column(s) detected: {', '.join(candidate_cols)} "
                                f"(mean latency {stat.mean_exec_time_ms:.2f} ms)."
                            ),
                            evidence={
                                "unindexed_where_columns": candidate_cols,
                                "tables": parsed.tables_referenced,
                                "mean_exec_time_ms": round(stat.mean_exec_time_ms, 2),
                                "total_exec_time_ms": round(stat.total_exec_time_ms, 2),
                            },
                            recommendation=(
                                f"Validate selectivity with EXPLAIN (ANALYZE, BUFFERS) in a non-production "
                                f"environment before adding B-tree index(es) on: {', '.join(candidate_cols)}."
                            ),
                            fingerprint_id=fp.id,
                        )
                    )

            # Rule G: Potentially inefficient joins
            if parsed.join_count >= 1 and stat.mean_exec_time_ms >= 15.0:
                unindexed_join_cols = self._find_unindexed_columns(
                    parsed.tables_referenced,
                    parsed.join_columns,
                    table_index_map,
                    min_rows=1000,
                )
                if unindexed_join_cols or parsed.join_count >= 3:
                    findings.append(
                        DiagnosticCandidate(
                            rule_code="INEFFICIENT_JOIN_PATTERN",
                            severity="high" if unindexed_join_cols and stat.mean_exec_time_ms >= 50.0 else "medium",
                            category="joins",
                            title="Multi-table join with unindexed join key(s) or high join latency",
                            summary=(
                                f"Query joins {parsed.join_count + 1} tables with mean latency "
                                f"{stat.mean_exec_time_ms:.2f} ms."
                            ),
                            evidence={
                                "join_count": parsed.join_count,
                                "unindexed_join_columns": unindexed_join_cols,
                                "tables": parsed.tables_referenced,
                                "mean_exec_time_ms": round(stat.mean_exec_time_ms, 2),
                            },
                            recommendation=(
                                "Ensure foreign-key / join columns are indexed on the referencing side and "
                                "verify join order and filter pushdown via EXPLAIN."
                            ),
                            fingerprint_id=fp.id,
                        )
                    )

        return findings

    @staticmethod
    def _build_table_lookup(schema_payload: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        lookup: Dict[str, Dict[str, Any]] = {}
        if not schema_payload:
            return lookup
        for schema in schema_payload.get("schemas", []):
            s_name = schema.get("name", "public")
            for tbl in schema.get("tables", []):
                t_name = tbl.get("name", "").lower()
                if t_name:
                    lookup[t_name] = tbl
                    lookup[f"{s_name.lower()}.{t_name}"] = tbl
        return lookup

    @staticmethod
    def _find_unindexed_columns(
        tables: List[str],
        cols: List[str],
        table_index_map: Dict[str, Dict[str, Any]],
        min_rows: int = 0,
    ) -> List[str]:
        if not table_index_map or not cols:
            return []
        missing: List[str] = []
        seen: Set[str] = set()
        for t in tables:
            t_meta = table_index_map.get(t.lower()) or table_index_map.get(t.split(".")[-1].lower())
            if not t_meta:
                continue
            if int(t_meta.get("approx_row_count", 0)) < min_rows:
                continue
            table_col_names = {c["name"].lower() for c in t_meta.get("columns", [])}
            leading_indexed_cols: Set[str] = set()
            for idx in t_meta.get("indexes", []):
                idx_cols = idx.get("columns") or []
                if idx_cols:
                    leading_indexed_cols.add(str(idx_cols[0]).lower())
            for col in cols:
                c_low = col.lower()
                if c_low in table_col_names and c_low not in leading_indexed_cols:
                    fq = f"{t_meta['name']}.{c_low}"
                    if fq not in seen:
                        seen.add(fq)
                        missing.append(fq)
        return missing
