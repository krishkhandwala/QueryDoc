-- Enable pg_stat_statements on the benchmark PostgreSQL instance
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- Create a dedicated read-only monitoring role for QueryDoctor
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'qd_monitor') THEN
        CREATE ROLE qd_monitor WITH LOGIN PASSWORD 'qd_monitor_pass';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE ecommerce_bench TO qd_monitor;
GRANT USAGE ON SCHEMA public TO qd_monitor;
GRANT pg_read_all_stats TO qd_monitor;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO qd_monitor;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO qd_monitor;
