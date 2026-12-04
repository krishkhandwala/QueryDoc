import re
from typing import Any, Dict, Optional
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import AuditLog

logger = get_logger(__name__)

# Disallowed keywords if plan inspection is ever requested on user-supplied SQL
MUTATING_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|VACUUM|COPY|CALL|DO)\b",
    re.IGNORECASE,
)

VALID_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


class SafetyViolationError(ValueError):
    """Raised when an operation violates QueryDoctor database safety policies."""


class SafetyGuard:
    """Enforces read-only monitoring, timeouts, input validation, and audit logging."""

    @staticmethod
    def validate_connection_params(
        host: str,
        port: int,
        database: str,
        username: str,
        ssl_mode: str = "prefer",
        connect_timeout_sec: int = 5,
        statement_timeout_ms: int = 5000,
    ) -> None:
        settings = get_settings()
        if not host or not host.strip():
            raise SafetyViolationError("Host must be a non-empty string.")
        if not (1 <= port <= 65535):
            raise SafetyViolationError("Port must be between 1 and 65535.")
        if not database or not database.strip():
            raise SafetyViolationError("Database name must be non-empty.")
        if not username or not username.strip():
            raise SafetyViolationError("Username must be non-empty.")
        if ssl_mode not in VALID_SSL_MODES:
            raise SafetyViolationError(f"Invalid ssl_mode '{ssl_mode}'. Must be one of {sorted(VALID_SSL_MODES)}.")
        if not (1 <= connect_timeout_sec <= 30):
            raise SafetyViolationError("connect_timeout_sec must be between 1 and 30 seconds.")
        if not (100 <= statement_timeout_ms <= settings.MAX_STATEMENT_TIMEOUT_MS):
            raise SafetyViolationError(
                f"statement_timeout_ms must be between 100 and {settings.MAX_STATEMENT_TIMEOUT_MS} ms."
            )

    @staticmethod
    def build_pg_options(statement_timeout_ms: int, read_only: bool = True) -> str:
        opts = [f"-c statement_timeout={int(statement_timeout_ms)}"]
        if read_only:
            opts.append("-c default_transaction_read_only=on")
        return " ".join(opts)

    @staticmethod
    def assert_read_only_sql(sql: str) -> None:
        """Guarantees that no mutating SQL is executed via plan inspection helpers."""
        stripped = sql.strip().rstrip(";")
        if ";" in stripped:
            raise SafetyViolationError("Multi-statement SQL is not permitted.")
        if MUTATING_SQL_PATTERN.search(stripped):
            raise SafetyViolationError("Mutating or DDL SQL statements are blocked by read-only safety policy.")

    @staticmethod
    def record_audit(
        db: Session,
        action: str,
        status: str = "success",
        connection_id: Optional[str] = None,
        actor: str = "api",
        details: Optional[Dict[str, Any]] = None,
    ) -> AuditLog:
        # Never persist passwords or raw secrets in audit logs
        safe_details = {
            k: v for k, v in (details or {}).items()
            if "password" not in k.lower() and "secret" not in k.lower()
        }
        entry = AuditLog(
            connection_id=connection_id,
            action=action,
            actor=actor,
            status=status,
            details=safe_details,
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        logger.info(
            "Audit event recorded",
            extra={"action": action, "status": status, "connection_id": connection_id},
        )
        return entry
