from __future__ import annotations

import asyncio
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AsyncCursor:
    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self._cursor = cursor

    async def fetchone(self) -> sqlite3.Row | None:
        return await asyncio.to_thread(self._cursor.fetchone)

    async def fetchall(self) -> list[sqlite3.Row]:
        return await asyncio.to_thread(self._cursor.fetchall)


class AsyncDB:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    async def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> AsyncCursor:
        cur = await asyncio.to_thread(self._conn.execute, sql, params)
        return AsyncCursor(cur)

    async def executescript(self, sql: str) -> None:
        await asyncio.to_thread(self._conn.executescript, sql)

    async def commit(self) -> None:
        await asyncio.to_thread(self._conn.commit)

    async def close(self) -> None:
        await asyncio.to_thread(self._conn.close)


async def get_db() -> AsyncDB:
    conn = await asyncio.to_thread(
        lambda: sqlite3.connect(
            str(settings.db_path),
            timeout=15.0,
            check_same_thread=False,
        )
    )
    conn.row_factory = sqlite3.Row
    db = AsyncDB(conn)
    await db.execute("PRAGMA journal_mode=WAL;")
    await db.execute("PRAGMA busy_timeout=15000;")
    await db.execute("PRAGMA foreign_keys=ON;")
    return db


async def init_db() -> None:
    db = await get_db()
    try:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                approved_baseline_version INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transcripts (
                transcript_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                meeting_title TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                chunk_count INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS project_versions (
                version_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version_num INTEGER NOT NULL,
                transcript_id TEXT NOT NULL,
                artifact_json TEXT NOT NULL,
                diff_json TEXT,
                approved INTEGER NOT NULL DEFAULT 0,
                reviewer TEXT,
                approval_notes TEXT DEFAULT '',
                approved_at TEXT,
                model_used TEXT NOT NULL,
                latency_ms REAL NOT NULL,
                cost_usd REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                log_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            """
        )
        await db.commit()
    finally:
        await db.close()


async def log_audit(project_id: str, event_type: str, actor: str, details_json: str) -> None:
    db = await get_db()
    try:
        await db.execute(
            "INSERT INTO audit_logs (log_id, project_id, event_type, actor, details_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (f"LOG-{uuid.uuid4().hex[:8].upper()}", project_id, event_type, actor, details_json, utc_now()),
        )
        await db.commit()
    finally:
        await db.close()
