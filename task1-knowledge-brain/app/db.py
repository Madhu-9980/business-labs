from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.prompts import DEFAULT_PROMPTS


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
            CREATE TABLE IF NOT EXISTS ingestion_manifest (
                url TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'pending',
                lastmod TEXT DEFAULT '',
                content_hash TEXT DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                category TEXT DEFAULT '',
                folder TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ingestion_runs (
                run_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                mode TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                added INTEGER NOT NULL DEFAULT 0,
                updated INTEGER NOT NULL DEFAULT 0,
                unchanged INTEGER NOT NULL DEFAULT 0,
                removed INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS articles (
                article_id TEXT PRIMARY KEY,
                url TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                category TEXT DEFAULT '',
                folder TEXT DEFAULT '',
                raw_text TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                lastmod TEXT DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                run_id TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                article_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                section_heading TEXT DEFAULT '',
                content TEXT NOT NULL,
                image_refs_json TEXT NOT NULL DEFAULT '[]',
                embedding_blob BLOB,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (article_id) REFERENCES articles(article_id) ON DELETE CASCADE
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED,
                title,
                section_heading,
                content
            );

            CREATE TABLE IF NOT EXISTS article_images (
                image_id TEXT PRIMARY KEY,
                article_id TEXT NOT NULL,
                image_url TEXT NOT NULL,
                alt_text TEXT DEFAULT '',
                surrounding_text TEXT DEFAULT '',
                vision_description TEXT DEFAULT '',
                local_path TEXT DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (article_id) REFERENCES articles(article_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS escalations (
                escalation_id TEXT PRIMARY KEY,
                question TEXT NOT NULL,
                reason TEXT NOT NULL,
                retrieved_context_json TEXT NOT NULL DEFAULT '[]',
                caller TEXT NOT NULL DEFAULT 'api',
                status TEXT NOT NULL DEFAULT 'open',
                expert_name TEXT,
                expert_answer TEXT,
                source_url TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );

            CREATE TABLE IF NOT EXISTS expert_knowledge (
                record_id TEXT PRIMARY KEY,
                escalation_id TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                source_url TEXT DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1,
                active INTEGER NOT NULL DEFAULT 1,
                expires_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS prompt_versions (
                prompt_name TEXT NOT NULL,
                version TEXT NOT NULL,
                template TEXT NOT NULL,
                notes TEXT DEFAULT '',
                active INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                PRIMARY KEY (prompt_name, version)
            );

            CREATE TABLE IF NOT EXISTS query_logs (
                request_id TEXT PRIMARY KEY,
                caller TEXT NOT NULL,
                question TEXT NOT NULL,
                status TEXT NOT NULL,
                model_used TEXT NOT NULL,
                latency_ms REAL NOT NULL,
                cost_usd REAL NOT NULL,
                prompt_version TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        # Seed default versioned prompts if absent
        for idx, spec in enumerate(DEFAULT_PROMPTS):
            cursor = await db.execute(
                "SELECT 1 FROM prompt_versions WHERE prompt_name = ? AND version = ?",
                (spec.name, spec.version),
            )
            exists = await cursor.fetchone()
            if not exists:
                # Activate the latest version by default for each prompt_name
                is_latest = 1 if (
                    (spec.name == "rag_answer" and spec.version == "v1.1")
                    or (spec.name == "vision_screenshot" and spec.version == "v1.0")
                ) else 0
                await db.execute(
                    """
                    INSERT INTO prompt_versions (prompt_name, version, template, notes, active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (spec.name, spec.version, spec.template, spec.notes, is_latest, utc_now()),
                )

        await db.commit()
    finally:
        await db.close()


async def get_active_prompt(prompt_name: str) -> tuple[str, str]:
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT version, template FROM prompt_versions WHERE prompt_name = ? AND active = 1 LIMIT 1",
            (prompt_name,),
        )
        row = await cur.fetchone()
        if row:
            return str(row["version"]), str(row["template"])
        return "v1.0", ""
    finally:
        await db.close()


async def rollback_prompt(prompt_name: str, version: str) -> bool:
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT 1 FROM prompt_versions WHERE prompt_name = ? AND version = ?",
            (prompt_name, version),
        )
        if not await cur.fetchone():
            return False
        await db.execute(
            "UPDATE prompt_versions SET active = 0 WHERE prompt_name = ?",
            (prompt_name,),
        )
        await db.execute(
            "UPDATE prompt_versions SET active = 1 WHERE prompt_name = ? AND version = ?",
            (prompt_name, version),
        )
        await db.commit()
        return True
    finally:
        await db.close()


async def create_escalation(
    question: str,
    reason: str,
    retrieved_context: list[str],
    caller: str = "api",
) -> str:
    escalation_id = f"ESC-{uuid.uuid4().hex[:8].upper()}"
    db = await get_db()
    try:
        await db.execute(
            """
            INSERT INTO escalations (
                escalation_id, question, reason, retrieved_context_json, caller, status, created_at
            ) VALUES (?, ?, ?, ?, ?, 'open', ?)
            """,
            (
                escalation_id,
                question,
                reason,
                json.dumps(retrieved_context),
                caller,
                utc_now(),
            ),
        )
        await db.commit()
        return escalation_id
    finally:
        await db.close()
