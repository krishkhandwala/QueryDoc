from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generator, Optional
import psycopg2
import psycopg2.extras
from app.core.logging import get_logger
from app.core.security import get_cipher
from app.db.models import DatabaseConnection
from app.services.safety import SafetyGuard

logger = get_logger(__name__)


class TargetDatabaseError(RuntimeError):
    """Base error for target PostgreSQL connection or query failures."""


class TargetPermissionError(TargetDatabaseError):
    """Raised when the monitoring role lacks required PostgreSQL privileges."""


class ExtensionUnavailableError(TargetDatabaseError):
    """Raised when pg_stat_statements is not installed or not preloaded."""


@dataclass
class ConnectionTestResult:
    success: bool
    pg_version: Optional[str] = None
    pg_version_num: Optional[int] = None
    pg_stat_statements_available: bool = False
    pg_stat_statements_error: Optional[str] = None
    read_only_enforced: bool = True
    error: Optional[str] = None
    tested_at: datetime = datetime.now(timezone.utc)


class ConnectionManager:
    """Manages strictly read-only, timeout-guarded connections to monitored PostgreSQL instances."""

    @contextmanager
    def open_readonly_connection(
        self, conn_model: DatabaseConnection
    ) -> Generator[psycopg2.extensions.connection, None, None]:
        cipher = get_cipher()
        password = cipher.decrypt(conn_model.encrypted_password)
        SafetyGuard.validate_connection_params(
            host=conn_model.host,
            port=conn_model.port,
            database=conn_model.database,
            username=conn_model.username,
            ssl_mode=conn_model.ssl_mode,
            connect_timeout_sec=conn_model.connect_timeout_sec,
            statement_timeout_ms=conn_model.statement_timeout_ms,
        )

        pg_options = SafetyGuard.build_pg_options(
            statement_timeout_ms=conn_model.statement_timeout_ms,
            read_only=True,
        )

        pg_conn = None
        try:
            pg_conn = psycopg2.connect(
                host=conn_model.host,
                port=conn_model.port,
                dbname=conn_model.database,
                user=conn_model.username,
                password=password,
                sslmode=conn_model.ssl_mode,
                connect_timeout=conn_model.connect_timeout_sec,
                options=pg_options,
                application_name="QueryDoctor-Monitor",
            )
            pg_conn.set_session(readonly=True, autocommit=True)
            yield pg_conn
        except psycopg2.errors.InsufficientPrivilege as exc:
            raise TargetPermissionError(f"Insufficient PostgreSQL privileges: {exc}") from exc
        except psycopg2.OperationalError as exc:
            raise TargetDatabaseError(f"Could not connect to PostgreSQL instance: {exc}") from exc
        except psycopg2.Error as exc:
            raise TargetDatabaseError(f"PostgreSQL error: {exc}") from exc
        finally:
            if pg_conn is not None:
                try:
                    pg_conn.close()
                except Exception:
                    pass

    def test_connection(self, conn_model: DatabaseConnection) -> ConnectionTestResult:
        now = datetime.now(timezone.utc)
        try:
            with self.open_readonly_connection(conn_model) as pg_conn:
                with pg_conn.cursor() as cur:
                    cur.execute("SELECT version(), current_setting('server_version_num')::int, current_setting('transaction_read_only')")
                    version_str, version_num, ro_setting = cur.fetchone()

                    # Check pg_stat_statements extension & read access
                    pgss_available = False
                    pgss_error: Optional[str] = None
                    try:
                        cur.execute(
                            "SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'"
                        )
                        if cur.fetchone() is None:
                            pgss_error = "pg_stat_statements extension is not installed in this database."
                        else:
                            cur.execute("SELECT 1 FROM pg_stat_statements LIMIT 1")
                            pgss_available = True
                    except psycopg2.errors.InsufficientPrivilege:
                        pgss_error = "Monitoring role lacks permission to read pg_stat_statements (grant pg_read_all_stats)."
                    except psycopg2.Error as exc:
                        pgss_error = f"pg_stat_statements unavailable: {exc.pgerror or str(exc)}"

                    return ConnectionTestResult(
                        success=True,
                        pg_version=version_str,
                        pg_version_num=version_num,
                        pg_stat_statements_available=pgss_available,
                        pg_stat_statements_error=pgss_error,
                        read_only_enforced=(ro_setting == "on"),
                        tested_at=now,
                    )
        except TargetDatabaseError as exc:
            logger.warning("Connection test failed", extra={"connection_id": conn_model.id, "status": "failed"})
            return ConnectionTestResult(
                success=False,
                error=str(exc),
                tested_at=now,
            )
