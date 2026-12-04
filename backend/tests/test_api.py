from unittest.mock import patch
from app.services.connection_manager import ExtensionUnavailableError, TargetPermissionError


def test_connection_crud_hides_credentials_and_records_audit(client):
    payload = {
        "name": "Local Bench",
        "host": "localhost",
        "port": 5434,
        "database": "ecommerce_bench",
        "username": "qd_monitor",
        "password": "top-secret-password",
    }
    res = client.post("/api/v1/connections", json=payload)
    assert res.status_code == 201
    body = res.json()
    assert body["name"] == "Local Bench"
    assert body["is_read_only"] is True
    assert "password" not in body
    assert "encrypted_password" not in body

    # Duplicate name -> 409
    dup = client.post("/api/v1/connections", json=payload)
    assert dup.status_code == 409

    # Audit log recorded without leaking password
    audits = client.get("/api/v1/audit-logs").json()
    assert len(audits) >= 1
    assert audits[0]["action"] == "connection_create"
    assert "top-secret-password" not in str(audits)


def test_workload_permission_and_extension_errors(client):
    created = client.post(
        "/api/v1/connections",
        json={
            "name": "Perm Test DB",
            "host": "localhost",
            "port": 5432,
            "database": "app",
            "username": "limited_user",
            "password": "pw",
        },
    ).json()
    conn_id = created["id"]

    with patch("app.api.routes.WorkloadCollector.collect_and_store", side_effect=TargetPermissionError("No pg_read_all_stats")):
        r = client.post(f"/api/v1/connections/{conn_id}/workload/collect")
        assert r.status_code == 403

    with patch("app.api.routes.WorkloadCollector.collect_and_store", side_effect=ExtensionUnavailableError("Missing pg_stat_statements")):
        r = client.post(f"/api/v1/connections/{conn_id}/workload/collect")
        assert r.status_code == 412
