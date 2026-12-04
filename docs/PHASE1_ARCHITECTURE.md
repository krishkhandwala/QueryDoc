# QueryDoctor — Phase 1 Architecture & Implementation Plan

## 1. Repository Audit
- **Repository:** `https://github.com/krishkhandwala/QueryDoc.git`
- **Initial State:** Empty repository (`main` branch, 0 commits, no pre-existing reusable code).
- **Goal:** Build a production-grade, modular PostgreSQL database performance intelligence foundation.

## 2. System Architecture

QueryDoctor strictly isolates its **internal metadata database** from **monitored customer PostgreSQL instances** and the **benchmark PostgreSQL instance**.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                      Frontend (React + TS + Tailwind)                   │
│   Connections │ Schema Explorer │ Query Explorer │ Diagnostics │ Audit  │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ HTTP / JSON (No DB credentials exposed)
┌───────────────────────────────────▼─────────────────────────────────────┐
│                     Backend API (FastAPI + Pydantic)                    │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌────────────────┐  │
│  │ Connection   │ │ Schema       │ │ Workload     │ │ Diagnostic     │  │
│  │ Manager      │ │ Intelligence │ │ Collector    │ │ Rules Engine   │  │
│  │ (Read-Only)  │ │ Extractor    │ │ + SQLGlot    │ │ (Deterministic)│  │
│  └──────┬───────┘ └──────┬───────┘ └──────┬───────┘ └────────────────┘  │
│         │                │                │                              │
│  ┌──────▼────────────────▼────────────────▼──────────────────────────┐  │
│  │       Safety Guard (Read-Only, Timeouts, Fernet, Audit Log)       │  │
│  └───────────────────────┬──────────────────────────┬────────────────┘  │
└──────────────────────────┼──────────────────────────┼───────────────────┘
                           │                          │
        ┌──────────────────▼──────────┐    ┌──────────▼───────────────┐
        │ QueryDoctor Internal DB     │    │ Redis + Celery Worker    │
        │ (PostgreSQL + Alembic)      │    │ (Async stats & schema)   │
        └─────────────────────────────┘    └──────────────────────────┘
                           │
        ┌──────────────────▼──────────────────────────────────────────┐
        │ Target / Benchmark PostgreSQL (pg_stat_statements enabled)  │
        │ Monitored via read-only transactions + statement_timeout    │
        └─────────────────────────────────────────────────────────────┘
```

## 3. Internal Database Models (SQLAlchemy + Alembic)

1. **`database_connections`**
   - `id` (UUID), `name`, `host`, `port`, `database`, `username`
   - `encrypted_password` (Fernet symmetric encryption — never returned in API responses)
   - `ssl_mode`, `is_read_only` (default `True`), `connect_timeout_sec`, `statement_timeout_ms`
   - `pg_version`, `pg_stat_statements_available`, `last_tested_at`, `status`, `created_at`, `updated_at`
2. **`schema_snapshots`**
   - `id` (UUID), `connection_id` (FK), `captured_at`, `schema_count`, `table_count`, `index_count`
   - `schema_payload` (JSONB/JSON structured representation of schemas, tables, columns, nullability, PK/FK constraints, index definitions, approximate row counts & table sizes)
3. **`query_fingerprints`**
   - `id` (UUID), `connection_id` (FK), `fingerprint_hash` (SHA-256 of normalized SQL)
   - `normalized_sql`, `sample_sql`, `query_type` (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `OTHER`)
   - `tables_referenced` (JSON list), `first_seen_at`, `last_seen_at`
4. **`query_stat_snapshots`**
   - `id` (UUID), `connection_id` (FK), `fingerprint_id` (FK), `pg_queryid` (BigInt/String)
   - `captured_at`, `measurement_type` (`cumulative` vs `window_delta`)
   - `calls`, `total_exec_time_ms`, `mean_exec_time_ms`, `min_exec_time_ms`, `max_exec_time_ms`
   - `rows`, `shared_blks_hit`, `shared_blks_read`, `temp_blks_written`
   - `delta_calls`, `delta_total_exec_time_ms`, `delta_rows`, `window_seconds`
5. **`diagnostic_findings`**
   - `id` (UUID), `connection_id` (FK), `fingerprint_id` (FK nullable), `rule_code`
   - `severity` (`critical`, `high`, `medium`, `low`, `info`), `category`, `title`, `summary`
   - `evidence` (JSON metrics & structural facts), `recommendation`, `detected_at`
6. **`audit_logs`**
   - `id` (UUID), `connection_id` (FK nullable), `action`, `actor`, `status`, `details` (JSON), `created_at`

## 4. Module Interfaces

- **`SafetyGuard`**: Validates connection parameters, enforces `default_transaction_read_only=on`, `statement_timeout`, `connect_timeout`, encrypts/decrypts credentials via Fernet, and writes structured audit logs.
- **`ConnectionManager`**: Tests connectivity, retrieves PostgreSQL version and `pg_stat_statements` availability, manages pooled read-only connections.
- **`SchemaExtractor`**: Queries `information_schema` and `pg_catalog` (`pg_class`, `pg_namespace`, `pg_index`, `pg_constraint`, `pg_stat_user_tables`) to build a structured `DatabaseSchemaModel`.
- **`QueryFingerprinter`**: Uses `sqlglot` (Postgres dialect) to parse, normalize literals/parameters, preserve structural semantics (JOINs, GROUP BY, ORDER BY, LIMIT, predicates, table names), and generate deterministic SHA-256 fingerprints.
- **`WorkloadCollector`**: Queries `pg_stat_statements` safely (handling missing extension, PG 12 vs 13+ column names, and permission errors), fingerprints SQL, stores cumulative snapshots, and computes time-windowed deltas from prior snapshots.
- **`DiagnosticEngine`**: Deterministic rule-based analyzer evaluating observed workload stats + schema metadata + AST structure to detect:
  - `HIGH_TOTAL_EXEC_TIME`
  - `HIGH_FREQ_EXPENSIVE_QUERY`
  - `POTENTIAL_SEQ_SCAN`
  - `MISSING_INDEX_CANDIDATE`
  - `EXCESSIVE_ROW_SCANNING`
  - `EXPENSIVE_SORTING`
  - `INEFFICIENT_JOIN_PATTERN`
  Never emits unsupported claims when evidence is insufficient.

## 5. Benchmark Environment
- Separate Dockerized PostgreSQL 16 instance (`benchmark-postgres`) with `shared_preload_libraries='pg_stat_statements'` and `pg_stat_statements.track=all`.
- Configurable synthetic e-commerce generator (`small`, `medium`, `large`) with `customers`, `products`, `orders`, `order_items`, `payments`, `inventory`, `transactions`.
- Deliberately inefficient SQL workload runner (missing indexes, unindexed FK joins, `OFFSET` pagination, leading-wildcard `LIKE`, large `ORDER BY` sorts, high-frequency N+1-style lookups).
