from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

from app.db import DEFAULT_DB_PATH, get_recent_results, init_db, record_probe_result

DEFAULT_PROBE_BIN = Path("cpp_probe/tcp_probe")


def run_tcp_probe(
    host: str,
    port: int,
    timeout_ms: int = 2000,
    probe_bin: Path | str = DEFAULT_PROBE_BIN,
) -> dict[str, Any]:
    binary_path = Path(probe_bin)
    if not binary_path.exists():
        return {
            "host": host,
            "port": port,
            "reachable": False,
            "latency_ms": 0.0,
            "error_code": "MISSING_PROBE_BINARY",
            "message": f"Probe binary not found at {binary_path}",
        }

    start = time.perf_counter()
    sub_timeout_sec = max(1.0, (timeout_ms / 1000.0) + 2.0)

    try:
        proc = subprocess.run(
            [str(binary_path), host, str(port), str(timeout_ms)],
            capture_output=True,
            text=True,
            timeout=sub_timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return {
            "host": host,
            "port": port,
            "reachable": False,
            "latency_ms": round(elapsed_ms, 2),
            "error_code": "RUNNER_TIMEOUT",
            "message": "Probe subprocess exceeded timeout",
        }

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    raw_out = (proc.stdout or "").strip()

    if raw_out:
        try:
            parsed = json.loads(raw_out)
            return {
                "host": str(parsed.get("host", host)),
                "port": int(parsed.get("port", port)),
                "reachable": bool(parsed.get("reachable", False)),
                "latency_ms": float(parsed.get("latency_ms", elapsed_ms)),
                "error_code": str(parsed.get("error_code", "")),
                "message": str(parsed.get("message", "")),
            }
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    err_msg = (proc.stderr or raw_out or f"Probe exited with code {proc.returncode}").strip()
    return {
        "host": host,
        "port": port,
        "reachable": False,
        "latency_ms": round(elapsed_ms, 2),
        "error_code": "PROBE_OUTPUT_ERROR",
        "message": err_msg,
    }


def probe_and_store(
    service: dict[str, Any],
    db_path: Path | str = DEFAULT_DB_PATH,
    probe_bin: Path | str = DEFAULT_PROBE_BIN,
) -> dict[str, Any]:
    init_db(db_path)
    result = run_tcp_probe(
        host=service["host"],
        port=int(service["port"]),
        timeout_ms=int(service.get("timeout_ms", 2000)),
        probe_bin=probe_bin,
    )
    saved = record_probe_result(
        service_id=int(service["id"]),
        reachable=result["reachable"],
        latency_ms=result["latency_ms"],
        error_code=result["error_code"],
        message=result["message"],
        db_path=db_path,
    )
    return {**result, "probe_result_id": saved["id"], "probed_at": saved["probed_at"]}


if __name__ == "__main__":
    from app.db import add_service

    test_db = Path("test_monitor.db")
    if test_db.exists():
        test_db.unlink()

    svc = add_service(name="cloudflare-dns", host="1.1.1.1", port=443, timeout_ms=2000, db_path=test_db)
    out = probe_and_store(svc, db_path=test_db)
    rows = get_recent_results(svc["id"], limit=5, db_path=test_db)
    print("Probe output:", out)
    print("Stored rows:", len(rows), rows[0])
    test_db.unlink(missing_ok=True)