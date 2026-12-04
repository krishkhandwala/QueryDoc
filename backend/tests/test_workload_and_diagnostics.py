import time
from app.core.security import get_cipher
from app.db.models import DatabaseConnection, QueryStatSnapshot, SchemaSnapshot
from app.services.diagnostics import DiagnosticEngine
from app.services.workload_collector import WorkloadCollector


def _make_connection(db_session) -> DatabaseConnection:
    conn = DatabaseConnection(
        name="test-bench-pg",
        host="localhost",
        port=5434,
        database="ecommerce_bench",
        username="qd_monitor",
        encrypted_password=get_cipher().encrypt("secret"),
    )
    db_session.add(conn)
    db_session.commit()
    db_session.refresh(conn)
    return conn


def test_workload_collector_groups_and_computes_window_deltas(db_session):
    conn = _make_connection(db_session)
    collector = WorkloadCollector()

    # First baseline capture (cumulative)
    batch1 = [
        {
            "pg_queryid": "101",
            "query": "SELECT id FROM orders WHERE status = 'paid' ORDER BY created_at DESC",
            "calls": 100,
            "total_exec_time_ms": 2500.0,
            "mean_exec_time_ms": 25.0,
            "min_exec_time_ms": 10.0,
            "max_exec_time_ms": 80.0,
            "rows": 5000,
            "shared_blks_hit": 40000,
            "shared_blks_read": 2000,
            "temp_blks_written": 150,
        },
        {
            "pg_queryid": "102",
            "query": "SELECT id FROM orders WHERE status = 'pending' ORDER BY created_at DESC",
            "calls": 50,
            "total_exec_time_ms": 1250.0,
            "mean_exec_time_ms": 25.0,
            "min_exec_time_ms": 12.0,
            "max_exec_time_ms": 70.0,
            "rows": 2500,
            "shared_blks_hit": 20000,
            "shared_blks_read": 1000,
            "temp_blks_written": 50,
        },
    ]
    res1 = collector.collect_and_store(db_session, conn, raw_rows=batch1)
    assert res1.fingerprints_upserted == 1  # Equivalent queries grouped!
    assert res1.windowed_deltas_computed == 0

    time.sleep(0.05)

    # Second capture with increased cumulative counters -> produces window_delta
    batch2 = [
        {
            "pg_queryid": "101",
            "query": "SELECT id FROM orders WHERE status = 'paid' ORDER BY created_at DESC",
            "calls": 210,
            "total_exec_time_ms": 5250.0,
            "mean_exec_time_ms": 25.0,
            "min_exec_time_ms": 10.0,
            "max_exec_time_ms": 95.0,
            "rows": 10500,
            "shared_blks_hit": 80000,
            "shared_blks_read": 4000,
            "temp_blks_written": 300,
        }
    ]
    res2 = collector.collect_and_store(db_session, conn, raw_rows=batch2)
    assert res2.windowed_deltas_computed == 1

    snaps = db_session.query(QueryStatSnapshot).order_by(QueryStatSnapshot.captured_at.asc()).all()
    assert len(snaps) == 2
    assert snaps[0].measurement_type == "cumulative"
    assert snaps[1].measurement_type == "window_delta"
    assert snaps[1].delta_calls == 60
    assert snaps[1].delta_total_exec_time_ms == 1500.0


def test_diagnostic_engine_detects_known_bottlenecks(db_session):
    conn = _make_connection(db_session)
    # Seed schema snapshot with unindexed orders.status & orders.created_at
    schema_payload = {
        "schemas": [
            {
                "name": "public",
                "tables": [
                    {
                        "schema": "public",
                        "name": "orders",
                        "approx_row_count": 50000,
                        "seq_scan": 200,
                        "idx_scan": 5,
                        "seq_tup_read": 1000000,
                        "columns": [
                            {"name": "id", "data_type": "integer", "is_nullable": False},
                            {"name": "status", "data_type": "varchar", "is_nullable": False},
                            {"name": "created_at", "data_type": "timestamptz", "is_nullable": False},
                        ],
                        "primary_key": ["id"],
                        "foreign_keys": [],
                        "indexes": [{"name": "orders_pkey", "columns": ["id"]}],
                    }
                ],
            }
        ],
        "summary": {"schema_count": 1, "table_count": 1, "index_count": 1},
    }
    db_session.add(
        SchemaSnapshot(
            connection_id=conn.id,
            schema_count=1,
            table_count=1,
            index_count=1,
            schema_payload=schema_payload,
        )
    )
    db_session.commit()

    WorkloadCollector().collect_and_store(
        db_session,
        conn,
        raw_rows=[
            {
                "pg_queryid": "900",
                "query": "SELECT id, status FROM orders WHERE status = 'pending' ORDER BY created_at DESC",
                "calls": 120,
                "total_exec_time_ms": 4800.0,
                "mean_exec_time_ms": 40.0,
                "rows": 240000,
                "shared_blks_hit": 100000,
                "shared_blks_read": 5000,
                "temp_blks_written": 400,
            }
        ],
    )

    findings = DiagnosticEngine().run_for_connection(db_session, conn)
    codes = {f.rule_code for f in findings}
    assert "HIGH_TOTAL_EXEC_TIME" in codes
    assert "HIGH_FREQ_EXPENSIVE_QUERY" in codes
    assert "POTENTIAL_SEQ_SCAN" in codes
    assert "MISSING_INDEX_CANDIDATE" in codes
    assert "EXPENSIVE_SORTING" in codes
    assert "EXCESSIVE_ROW_SCANNING" in codes
