import pytest
from app.core.security import CredentialCipher
from app.services.safety import SafetyGuard, SafetyViolationError
from app.services.schema_extractor import SchemaExtractor


def test_credential_encryption_roundtrip():
    cipher = CredentialCipher()
    secret = "super-secret-pg-pass!@#"
    enc = cipher.encrypt(secret)
    assert enc != secret
    assert cipher.decrypt(enc) == secret


def test_safety_guard_blocks_mutating_and_multi_statement_sql():
    SafetyGuard.assert_read_only_sql("SELECT * FROM orders WHERE id = 1")
    with pytest.raises(SafetyViolationError):
        SafetyGuard.assert_read_only_sql("DELETE FROM orders WHERE id = 1")
    with pytest.raises(SafetyViolationError):
        SafetyGuard.assert_read_only_sql("SELECT 1; DROP TABLE orders")


def test_safety_guard_validates_connection_params():
    SafetyGuard.validate_connection_params("localhost", 5432, "app_db", "monitor")
    with pytest.raises(SafetyViolationError):
        SafetyGuard.validate_connection_params("localhost", 99999, "app_db", "monitor")
    with pytest.raises(SafetyViolationError):
        SafetyGuard.validate_connection_params("localhost", 5432, "app_db", "monitor", ssl_mode="invalid")


def test_schema_extractor_assembles_hierarchy():
    payload = SchemaExtractor.assemble_schema(
        tables=[
            {
                "schema_name": "public",
                "table_name": "orders",
                "approx_row_count": 50000,
                "total_bytes": 8192000,
                "table_bytes": 6144000,
                "index_bytes": 2048000,
                "seq_scan": 120,
                "seq_tup_read": 500000,
                "idx_scan": 10,
                "idx_tup_fetch": 100,
                "n_live_tup": 50000,
                "n_dead_tup": 50,
            }
        ],
        columns=[
            {
                "schema_name": "public",
                "table_name": "orders",
                "column_name": "id",
                "ordinal_position": 1,
                "data_type": "integer",
                "udt_name": "int4",
                "is_nullable": False,
            },
            {
                "schema_name": "public",
                "table_name": "orders",
                "column_name": "status",
                "ordinal_position": 2,
                "data_type": "character varying",
                "udt_name": "varchar",
                "is_nullable": False,
            },
        ],
        constraints=[
            {
                "schema_name": "public",
                "table_name": "orders",
                "constraint_name": "orders_pkey",
                "constraint_type": "PRIMARY KEY",
                "columns": ["id"],
                "definition": "PRIMARY KEY (id)",
            }
        ],
        indexes=[
            {
                "schema_name": "public",
                "table_name": "orders",
                "index_name": "orders_pkey",
                "columns": ["id"],
                "is_unique": True,
                "is_primary": True,
                "access_method": "btree",
                "definition": "CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (id)",
                "index_bytes": 1024000,
                "idx_scan": 10,
            }
        ],
    )

    assert payload["summary"] == {"schema_count": 1, "table_count": 1, "index_count": 1}
    tbl = payload["schemas"][0]["tables"][0]
    assert tbl["name"] == "orders"
    assert tbl["primary_key"] == ["id"]
    assert len(tbl["columns"]) == 2
    assert len(tbl["indexes"]) == 1
