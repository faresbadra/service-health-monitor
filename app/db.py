from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path("health_monitor.db")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    host TEXT NOT NULL,
    port INTEGER NOT NULL CHECK (port BETWEEN 1 AND 65535),
    timeout_ms INTEGER NOT NULL DEFAULT 2000 CHECK (timeout_ms BETWEEN 10 AND 60000),
    interval_sec INTEGER NOT NULL DEFAULT 15 CHECK (interval_sec BETWEEN 1 AND 3600),
    failure_threshold INTEGER NOT NULL DEFAULT 3 CHECK (failure_threshold BETWEEN 1 AND 20),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS probe_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id INTEGER NOT NULL,
    reachable INTEGER NOT NULL CHECK (reachable IN (0, 1)),
    latency_ms REAL NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    probed_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (service_id) REFERENCES services(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_probe_results_service_time
    ON probe_results(service_id, id DESC);

CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'RESOLVED')),
    trigger_reason TEXT NOT NULL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    opened_at TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at TEXT,
    FOREIGN KEY (service_id) REFERENCES services(id) ON DELETE CASCADE
);
"""


def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    if path != Path(":memory:"):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


def add_service(
    name: str,
    host: str,
    port: int,
    timeout_ms: int = 2000,
    interval_sec: int = 15,
    failure_threshold: int = 3,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO services (name, host, port, timeout_ms, interval_sec, failure_threshold)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, host, port, timeout_ms, interval_sec, failure_threshold),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM services WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def record_probe_result(
    service_id: int,
    reachable: bool,
    latency_ms: float,
    error_code: str = "",
    message: str = "",
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO probe_results (service_id, reachable, latency_ms, error_code, message)
            VALUES (?, ?, ?, ?, ?)
            """,
            (service_id, 1 if reachable else 0, latency_ms, error_code, message),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM probe_results WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def get_recent_results(
    service_id: int,
    limit: int = 20,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM probe_results
            WHERE service_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (service_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]