from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import add_service, get_recent_results, init_db
from app.incidents import evaluate_incident_state, get_open_incident, list_incidents
from app.main import app
from app.probe_runner import probe_and_store, run_tcp_probe


def test_tcp_probe_reachable_and_refused():
    live = run_tcp_probe("1.1.1.1", 443, timeout_ms=2000)
    assert live["reachable"] is True
    assert live["latency_ms"] >= 0.0
    assert live["error_code"] == ""

    closed = run_tcp_probe("127.0.0.1", 59999, timeout_ms=500)
    assert closed["reachable"] is False
    assert closed["error_code"] == "CONNECTION_REFUSED"


def test_incident_lifecycle_opens_and_resolves(tmp_path: Path):
    db_file = tmp_path / "incident_test.db"
    init_db(db_file)
    svc = add_service(
        name="local-closed",
        host="127.0.0.1",
        port=59999,
        timeout_ms=300,
        failure_threshold=3,
        db_path=db_file,
    )

    for idx in range(3):
        res = probe_and_store(svc, db_path=db_file)
        assert res["reachable"] is False
        inc = evaluate_incident_state(svc, res, db_path=db_file)
        if idx < 2:
            assert inc is None
        else:
            assert inc is not None
            assert inc["status"] == "OPEN"
            assert inc["consecutive_failures"] == 3

    assert get_open_incident(svc["id"], db_path=db_file) is not None

    recovered_probe = {
        "host": "127.0.0.1",
        "port": 59999,
        "reachable": True,
        "latency_ms": 4.2,
        "error_code": "",
        "message": "OK",
    }
    resolved = evaluate_incident_state(svc, recovered_probe, db_path=db_file)
    assert resolved is not None
    assert resolved["status"] == "RESOLVED"
    assert resolved["resolved_at"] is not None
    assert get_open_incident(svc["id"], db_path=db_file) is None

    all_inc = list_incidents(db_path=db_file)
    assert len(all_inc) == 1
    assert len(get_recent_results(svc["id"], limit=10, db_path=db_file)) == 3


def test_fastapi_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "api_test.db"
    monkeypatch.setenv("HEALTH_MONITOR_DB", str(db_file))
    monkeypatch.setenv("DISABLE_SCHEDULER", "1")

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        created = client.post(
            "/services",
            json={
                "name": "cloudflare-dns",
                "host": "1.1.1.1",
                "port": 443,
                "timeout_ms": 2000,
                "interval_sec": 30,
                "failure_threshold": 3,
            },
        )
        assert created.status_code == 201
        svc_id = created.json()["id"]

        probed = client.post(f"/services/{svc_id}/probe")
        assert probed.status_code == 200
        assert probed.json()["probe"]["reachable"] is True

        metrics = client.get(f"/services/{svc_id}/metrics")
        assert metrics.status_code == 200
        assert metrics.json()["summary"]["sample_count"] == 1
        assert metrics.json()["summary"]["uptime_pct"] == 100.0
def test_unknown_service_returns_404():
    client = TestClient(app)
    response = client.get("/services/99999")
    assert response.status_code == 404