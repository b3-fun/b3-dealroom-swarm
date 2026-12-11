from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memos (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    domain TEXT NOT NULL,
    company_name TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'Series A',
    status TEXT NOT NULL DEFAULT 'queued',
    verdict TEXT,
    conviction_score REAL,
    p50_arr_m REAL,
    swarm_latency_ms REAL,
    executive_summary TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_memos_created ON memos (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_memos_domain ON memos (domain);

CREATE TABLE IF NOT EXISTS memo_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    memo_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    message TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (memo_id) REFERENCES memos (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_memo_events_mid ON memo_events (memo_id, seq);
"""


class DealroomStore:
    """Thread-safe SQLite WAL store for VC diligence memos and live SSE swarm events."""

    def __init__(self, db_path: Path, artifacts_dir: Path | None = None) -> None:
        self.db_path = db_path
        self.artifacts_dir = artifacts_dir or (db_path.parent / "artifacts")
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        self._conn = conn

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SQLite database connection is closed")
        return self._conn

    def health_check(self) -> bool:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)

    def checkpoint_and_fsync(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except sqlite3.Error:
                pass
            try:
                fd = os.open(str(self.db_path), os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError:
                pass

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                except sqlite3.Error:
                    pass
                self._conn.close()
                self._conn = None

    def _row_to_memo(self, row: sqlite3.Row, *, include_events: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except json.JSONDecodeError:
            payload = {}

        error_obj = None
        if row["error_json"]:
            try:
                error_obj = json.loads(row["error_json"])
            except json.JSONDecodeError:
                error_obj = {"detail": row["error_json"]}

        item: dict[str, Any] = {
            "id": row["id"],
            "url": row["url"],
            "domain": row["domain"],
            "company_name": row["company_name"],
            "stage": row["stage"],
            "status": row["status"],
            "verdict": row["verdict"],
            "conviction_score": row["conviction_score"],
            "p50_arr_m": row["p50_arr_m"],
            "swarm_latency_ms": row["swarm_latency_ms"],
            "executive_summary": row["executive_summary"],
            "payload": payload,
            "error": error_obj,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }
        if include_events:
            item["events"] = self.list_events(row["id"])
        return item

    def create_memo(
        self,
        *,
        memo_id: str,
        url: str,
        domain: str,
        company_name: str,
        stage: str,
        initial_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO memos (
                    id, url, domain, company_name, stage, status,
                    payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    memo_id,
                    url,
                    domain,
                    company_name,
                    stage,
                    json.dumps(initial_payload or {}),
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_memo(memo_id) or {}

    def update_memo(
        self,
        memo_id: str,
        *,
        company_name: str | None = None,
        status: str | None = None,
        verdict: str | None = None,
        conviction_score: float | None = None,
        p50_arr_m: float | None = None,
        swarm_latency_ms: float | None = None,
        executive_summary: str | None = None,
        payload: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        completed: bool = False,
    ) -> None:
        now = utc_now_iso()
        sets: list[str] = ["updated_at = ?"]
        params: list[Any] = [now]

        if company_name is not None:
            sets.append("company_name = ?")
            params.append(company_name)
        if status is not None:
            sets.append("status = ?")
            params.append(status)
        if verdict is not None:
            sets.append("verdict = ?")
            params.append(verdict)
        if conviction_score is not None:
            sets.append("conviction_score = ?")
            params.append(round(float(conviction_score), 1))
        if p50_arr_m is not None:
            sets.append("p50_arr_m = ?")
            params.append(round(float(p50_arr_m), 2))
        if swarm_latency_ms is not None:
            sets.append("swarm_latency_ms = ?")
            params.append(round(float(swarm_latency_ms), 1))
        if executive_summary is not None:
            sets.append("executive_summary = ?")
            params.append(executive_summary)
        if payload is not None:
            sets.append("payload_json = ?")
            params.append(json.dumps(payload))
        if error is not None:
            sets.append("error_json = ?")
            params.append(json.dumps(error))
        if completed:
            sets.append("completed_at = ?")
            params.append(now)

        params.append(memo_id)
        with self._lock:
            conn = self._require_conn()
            conn.execute(f"UPDATE memos SET {', '.join(sets)} WHERE id = ?", params)
            conn.commit()
        if completed:
            self.checkpoint_and_fsync()

    def get_memo(self, memo_id: str, *, include_events: bool = False) -> dict[str, Any] | None:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute("SELECT * FROM memos WHERE id = ?", (memo_id,)).fetchone()
            if row is None:
                return None
            return self._row_to_memo(row, include_events=include_events)

    def list_memos(self, *, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT id, url, domain, company_name, stage, status, verdict,
                       conviction_score, p50_arr_m, swarm_latency_ms,
                       executive_summary, created_at, updated_at, completed_at
                FROM memos
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_memo(self, memo_id: str) -> bool:
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute("DELETE FROM memos WHERE id = ?", (memo_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            memo_art_dir = self.artifacts_dir / memo_id
            if memo_art_dir.exists():
                shutil.rmtree(memo_art_dir, ignore_errors=True)
        return deleted

    def append_event(
        self,
        memo_id: str,
        *,
        event_type: str,
        agent_id: str,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                """
                INSERT INTO memo_events (memo_id, event_type, agent_id, message, data_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (memo_id, event_type, agent_id, message, json.dumps(data or {}), now),
            )
            seq = int(cur.lastrowid or 0)
            conn.commit()
        return {
            "seq": seq,
            "memo_id": memo_id,
            "event_type": event_type,
            "agent_id": agent_id,
            "message": message,
            "data": data or {},
            "created_at": now,
        }

    def list_events(self, memo_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT seq, memo_id, event_type, agent_id, message, data_json, created_at
                FROM memo_events
                WHERE memo_id = ? AND seq > ?
                ORDER BY seq ASC
                """,
                (memo_id, after_seq),
            ).fetchall()
            events: list[dict[str, Any]] = []
            for r in rows:
                try:
                    data = json.loads(r["data_json"] or "{}")
                except json.JSONDecodeError:
                    data = {}
                events.append(
                    {
                        "seq": int(r["seq"]),
                        "memo_id": r["memo_id"],
                        "event_type": r["event_type"],
                        "agent_id": r["agent_id"],
                        "message": r["message"],
                        "data": data,
                        "created_at": r["created_at"],
                    }
                )
            return events

    def save_artifact_bytes(self, memo_id: str, filename: str, raw: bytes) -> Path:
        memo_dir = self.artifacts_dir / memo_id
        memo_dir.mkdir(parents=True, exist_ok=True)
        dest = memo_dir / filename
        dest.write_bytes(raw)
        return dest

    def get_artifact_path(self, memo_id: str, filename: str) -> Path | None:
        dest = self.artifacts_dir / memo_id / filename
        return dest if dest.is_file() else None
