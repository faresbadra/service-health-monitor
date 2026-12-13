from __future__ import annotations

import asyncio
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import (
    DEFAULT_DB_PATH,
    add_service,
    get_connection,
    get_recent_results,
    init_db,
)
from app.incidents import evaluate_incident_state, list_incidents
from app.probe_runner import DEFAULT_PROBE_BIN, probe_and_store


class ServiceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    host: str = Field(..., min_length=1, max_length=255)
    port: int = Field(..., ge=1, le=65535)
    timeout_ms: int = Field(default=2000, ge=10, le=60000)
    interval_sec: int = Field(default=15, ge=1, le=3600)
    failure_threshold: int = Field(default=3, ge=1, le=20)


def get_db_path() -> Path:
    env_path = os.getenv("HEALTH_MONITOR_DB")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def get_probe_bin() -> Path:
    env_bin = os.getenv("HEALTH_MONITOR_PROBE_BIN")
    return Path(env_bin) if env_bin else DEFAULT_PROBE_BIN


def _list_services(db_path: Path) -> list[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM services ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def _get_service(service_id: int, db_path: Path) -> dict[str, Any] | None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
        return dict(row) if row else None


def execute_service_probe(service: dict[str, Any], db_path: Path, probe_bin: Path) -> dict[str, Any]:
    probe_res = probe_and_store(service=service, db_path=db_path, probe_bin=probe_bin)
    incident = evaluate_incident_state(service=service, probe_result=probe_res, db_path=db_path)
    return {"probe": probe_res, "incident": incident}


async def _scheduler_loop(stop_event: asyncio.Event, poll_interval_sec: float = 1.0) -> None:
    last_run: dict[int, float] = {}
    loop = asyncio.get_running_loop()

    while not stop_event.is_set():
        db_path = get_db_path()
        probe_bin = get_probe_bin()
        now = loop.time()

        try:
            services = _list_services(db_path)
            for svc in services:
                svc_id = int(svc["id"])
                interval = float(svc.get("interval_sec", 15))
                prev = last_run.get(svc_id)
                if prev is None or (now - prev) >= interval:
                    last_run[svc_id] = now
                    await loop.run_in_executor(None, execute_service_probe, svc, db_path, probe_bin)
        except Exception:
            pass

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_sec)
        except asyncio.TimeoutError:
            continue


@asynccontextmanager
async def lifespan(_: FastAPI):
    db_path = get_db_path()
    init_db(db_path)
    enable_scheduler = os.getenv("DISABLE_SCHEDULER", "0").lower() not in ("1", "true", "yes")
    stop_event = asyncio.Event()
    task: asyncio.Task[None] | None = None

    if enable_scheduler:
        task = asyncio.create_task(_scheduler_loop(stop_event))

    try:
        yield
    finally:
        stop_event.set()
        if task is not None:
            await task


app = FastAPI(title="Service Health Monitor", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def healthcheck() -> dict[str, Any]:
    return {
        "status": "ok",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "probe_binary_present": get_probe_bin().exists(),
    }


@app.post("/services", status_code=201)
def create_service(payload: ServiceCreate) -> dict[str, Any]:
    db_path = get_db_path()
    try:
        return add_service(
            name=payload.name,
            host=payload.host,
            port=payload.port,
            timeout_ms=payload.timeout_ms,
            interval_sec=payload.interval_sec,
            failure_threshold=payload.failure_threshold,
            db_path=db_path,
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"Service '{payload.name}' already exists") from exc


@app.get("/services")
def list_monitored_services() -> list[dict[str, Any]]:
    return _list_services(get_db_path())


@app.post("/services/{service_id}/probe")
def trigger_probe(service_id: int) -> dict[str, Any]:
    db_path = get_db_path()
    svc = _get_service(service_id, db_path)
    if svc is None:
        raise HTTPException(status_code=404, detail="Service not found")
    return execute_service_probe(service=svc, db_path=db_path, probe_bin=get_probe_bin())


@app.get("/services/{service_id}/metrics")
def service_metrics(
    service_id: int,
    limit: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    db_path = get_db_path()
    svc = _get_service(service_id, db_path)
    if svc is None:
        raise HTTPException(status_code=404, detail="Service not found")

    results = get_recent_results(service_id=service_id, limit=limit, db_path=db_path)
    latencies = [float(r["latency_ms"]) for r in results if int(r["reachable"]) == 1]
    avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else None
    up_count = sum(1 for r in results if int(r["reachable"]) == 1)
    uptime_pct = round((up_count / len(results)) * 100.0, 2) if results else None

    return {
        "service": svc,
        "summary": {
            "sample_count": len(results),
            "uptime_pct": uptime_pct,
            "avg_latency_ms": avg_latency,
        },
        "results": results,
    }


@app.get("/incidents")
def incidents_endpoint(status: str | None = Query(default=None)) -> list[dict[str, Any]]:
    if status is not None and status not in ("OPEN", "RESOLVED"):
        raise HTTPException(status_code=400, detail="status must be OPEN or RESOLVED")
    return list_incidents(status=status, db_path=get_db_path())