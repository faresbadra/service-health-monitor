# Containerized TCP service health monitor with a C++17 non-blocking POSIX socket latency probe, FastAPI REST API, SQLite persistence, and automated incident lifecycle tracking. ![CI](https://github.com)


![CI](https://github.com/faresbadra/service-health-monitor/actions/workflows/ci.yml/badge.svg)

A polyglot service health monitoring system combining a **C++17 non-blocking POSIX TCP probe** with a **Python FastAPI control plane**, **SQLite persistence**, and an **automated incident lifecycle state machine**.

## Architecture

```text
Client (curl / API)
       │
       ▼
FastAPI Control Plane (app/main.py)
       ├──► Subprocess Runner (app/probe_runner.py) ──► C++17 TCP Probe (cpp_probe/tcp_probe)
       ├──► SQLite Persistence (app/db.py)
       └──► Incident State Machine (app/incidents.py)
```

- **`cpp_probe/tcp_probe.cpp`**: Opens a non-blocking POSIX TCP socket (`O_NONBLOCK` + `select`/`poll`), enforces connection timeouts, checks `SO_ERROR`, and prints JSON latency/reachability output.
- **`app/probe_runner.py`**: Executes the compiled C++ probe binary via `subprocess`, validates stdout JSON, and handles timeouts safely.
- **`app/db.py`**: Manages SQLite tables for monitored services, probe history, and incidents.
- **`app/incidents.py`**: Opens incidents after consecutive failures and resolves them automatically upon recovery.
- **`app/main.py`**: Exposes REST endpoints for service registration, on-demand probing, stats, and incident tracking.
```
```

## Quickstart (Docker)

```bash
docker compose up --build
```

## Local Build & Test (Linux / WSL2)

```bash
g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic cpp_probe/tcp_probe.cpp -o cpp_probe/tcp_probe
pip install -r requirements.txt
python3 -m pytest -v
uvicorn app.main:app --reload
```

## Example API Usage

```bash
# Register a service
curl -X POST http://localhost:8000/services \
  -H "Content-Type: application/json" \
  -d '{"name": "local-api", "host": "127.0.0.1", "port": 8000}'

# Run an on-demand TCP probe
curl -X POST http://localhost:8000/services/1/probe

# View service uptime & latency stats
curl http://localhost:8000/services/1/stats

# List open/resolved incidents
curl http://localhost:8000/incidents
```

## Design Trade-offs & Future Improvements
- **Subprocess vs. Long-Lived Worker**: Spawning `tcp_probe` per check isolates socket errors cleanly at high scale, a long-lived worker or thread pool would reduce process spawn overhead.
- **SQLite vs. PostgreSQL**: SQLite keeps deployment zero-dependency for a single node multi-instance deployments would switch to PostgreSQL.
- **Next Steps**: Background periodic scheduler, Prometheus `/metrics` export, and webhook alerting on incident open/resolve.
