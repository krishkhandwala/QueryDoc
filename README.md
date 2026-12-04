# QueryDoctor

**Database Performance Intelligence & Autonomous SQL Optimization Platform**

Phase 1 delivers the PostgreSQL Database Intelligence Foundation: secure read-only connection management, deep schema extraction, `pg_stat_statements` workload collection (distinguishing cumulative vs. time-windowed metrics), SQLGlot structural query fingerprinting, deterministic performance diagnostics, a Dockerized e-commerce benchmark environment, and a React + TypeScript Query Explorer.

## Quick Start (Docker Compose)

```bash
docker compose up --build
```

Services:
- **Frontend (React + Vite):** `http://localhost:5173`
- **Backend API (FastAPI + Swagger):** `http://localhost:8000/docs`
- **QueryDoctor Internal PostgreSQL:** `localhost:5433`
- **Redis + Celery Worker:** `localhost:6379`
- **Benchmark PostgreSQL (`pg_stat_statements` enabled):** `localhost:5434`

## Benchmark Data & Workload

```bash
# Generate synthetic e-commerce dataset (small | medium | large)
python benchmark/generate_data.py --size small

# Run deliberately inefficient SQL workload
python benchmark/run_workload.py --iterations 15
```

## Running Tests

```bash
cd backend
pytest -v
```

See [docs/PHASE1_ARCHITECTURE.md](docs/PHASE1_ARCHITECTURE.md) for the complete architecture, data models, and module interfaces.
