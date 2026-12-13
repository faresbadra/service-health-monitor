from __future__ import annotations

from pathlib import Path
from typing import Any

from app.db import DEFAULT_DB_PATH, get_connection, init_db


def get_open_incident(
    service_id: int,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM incidents
            WHERE service_id = ? AND status = 'OPEN'
            ORDER BY id DESC
            LIMIT 1
            """,
            (service_id,),
        ).fetchone()
        return dict(row) if row else None


def count_consecutive_failures(
    service_id: int,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> int:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT reachable FROM probe_results
            WHERE service_id = ?
            ORDER BY id DESC
            LIMIT 50
            """,
            (service_id,),
        ).fetchall()

    streak = 0
    for r in rows:
        if int(r["reachable"]) == 0:
            streak += 1
        else:
            break
    return streak


def evaluate_incident_state(
    service: dict[str, Any],
    probe_result: dict[str, Any],
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    init_db(db_path)
    service_id = int(service["id"])
    threshold = int(service.get("failure_threshold", 3))
    reachable = bool(probe_result.get("reachable", False))
    open_inc = get_open_incident(service_id=service_id, db_path=db_path)

    if reachable:
        if open_inc is not None:
            with get_connection(db_path) as conn:
                conn.execute(
                    """
                    UPDATE incidents
                    SET status = 'RESOLVED', resolved_at = datetime('now')
                    WHERE id = ?
                    """,
                    (open_inc["id"],),
                )
                conn.commit()
                updated = conn.execute(
                    "SELECT * FROM incidents WHERE id = ?",
                    (open_inc["id"],),
                ).fetchone()
                return dict(updated)
        return None

    failures = count_consecutive_failures(service_id=service_id, db_path=db_path)
    err_code = str(probe_result.get("error_code") or "PROBE_FAILED")
    err_msg = str(probe_result.get("message") or "Target unreachable")
    reason = f"{err_code}: {err_msg}"

    if open_inc is None and failures >= threshold:
        with get_connection(db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO incidents (service_id, status, trigger_reason, consecutive_failures)
                VALUES (?, 'OPEN', ?, ?)
                """,
                (service_id, reason, failures),
            )
            conn.commit()
            created = conn.execute(
                "SELECT * FROM incidents WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
            return dict(created)

    if open_inc is not None:
        with get_connection(db_path) as conn:
            conn.execute(
                """
                UPDATE incidents
                SET consecutive_failures = ?, trigger_reason = ?
                WHERE id = ?
                """,
                (failures, reason, open_inc["id"]),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM incidents WHERE id = ?",
                (open_inc["id"],),
            ).fetchone()
            return dict(updated)

    return None


def list_incidents(
    status: str | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        if status in ("OPEN", "RESOLVED"):
            rows = conn.execute(
                "SELECT * FROM incidents WHERE status = ? ORDER BY id DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM incidents ORDER BY id DESC",
            ).fetchall()
        return [dict(r) for r in rows]