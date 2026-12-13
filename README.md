# Service Health Monitor
Containerized HTTP/TCP service health monitor with a C++17 socket latency probe, FastAPI REST API, SQL metrics, and incident webhooks.

![CI](https://github.com/farseba/service-health-monitor/actions/workflows/ci.yml/badge.svg)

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
