from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import settings
from app.db import get_db, utc_now
from app.llm import KnowledgeLLMClient
from app.models import IngestionRunReport
from ingestion.parser import ParsedArticle, parse_article_html
from ingestion.seed_data import SEED_ARTICLES, SeedArticle
from ingestion.sitemap import SitemapEntry, fetch_sitemap_entries
from multimodal.vision import analyze_article_image
from retrieval.chunker import chunk_article
from retrieval.embeddings import embed_text


def _stable_article_id(url: str) -> str:
    return "ART-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12].upper()


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=5), reraise=True)
async def _fetch_page_html(client: httpx.AsyncClient, url: str) -> str:
    resp = await client.get(url)
    if 400 <= resp.status_code < 500 and resp.status_code != 429:
        raise ValueError(f"Permanent HTTP {resp.status_code} for {url}")
    resp.raise_for_status()
    return resp.text


async def _index_parsed_article(
    article: ParsedArticle,
    lastmod: str,
    run_id: str,
    llm: KnowledgeLLMClient,
    analyze_images: bool,
    preset_images: dict[str, str] | None = None,
) -> None:
    article_id = _stable_article_id(article.url)
    now = utc_now()
    image_descriptions: dict[str, str] = {}

    db = await get_db()
    try:
        # Remove old chunks / FTS / images for idempotent re-indexing
        cur = await db.execute("SELECT chunk_id FROM chunks WHERE article_id = ?", (article_id,))
        old_chunk_ids = [r["chunk_id"] for r in await cur.fetchall()]
        for cid in old_chunk_ids:
            await db.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (cid,))
        await db.execute("DELETE FROM chunks WHERE article_id = ?", (article_id,))
        await db.execute("DELETE FROM article_images WHERE article_id = ?", (article_id,))

        await db.execute(
            """
            INSERT INTO articles (
                article_id, url, title, category, folder, raw_text, content_hash, lastmod, active, run_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT(article_id) DO UPDATE SET
                title=excluded.title,
                category=excluded.category,
                folder=excluded.folder,
                raw_text=excluded.raw_text,
                content_hash=excluded.content_hash,
                lastmod=excluded.lastmod,
                active=1,
                run_id=excluded.run_id,
                updated_at=excluded.updated_at
            """,
            (
                article_id,
                article.url,
                article.title,
                article.category,
                article.folder,
                article.raw_text,
                article.content_hash,
                lastmod,
                run_id,
                now,
            ),
        )

        # Analyze & store images
        for idx, img in enumerate(article.images):
            preset_desc = (preset_images or {}).get(img.image_url, "")
            if analyze_images:
                desc, local_path = await analyze_article_image(
                    llm=llm,
                    image_url=img.image_url,
                    alt_text=img.alt_text,
                    surrounding_text=img.surrounding_text,
                    preset_description=preset_desc,
                )
            else:
                desc, local_path = preset_desc or img.alt_text, ""
            image_descriptions[img.image_url] = desc
            image_id = f"IMG-{article_id[4:]}-{idx}"
            await db.execute(
                """
                INSERT INTO article_images (
                    image_id, article_id, image_url, alt_text, surrounding_text,
                    vision_description, local_path, active, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    image_id,
                    article_id,
                    img.image_url,
                    img.alt_text,
                    img.surrounding_text,
                    desc,
                    local_path,
                    now,
                ),
            )

        # Chunk & embed
        text_chunks = chunk_article(article, image_descriptions)
        for ch in text_chunks:
            chunk_id = f"CHK-{article_id[4:]}-{ch.chunk_index}"
            embed_input = f"{article.title}\n{ch.section_heading}\n{ch.content}"
            emb_blob = await embed_text(embed_input)
            await db.execute(
                """
                INSERT INTO chunks (
                    chunk_id, article_id, chunk_index, section_heading, content,
                    image_refs_json, embedding_blob, active, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    chunk_id,
                    article_id,
                    ch.chunk_index,
                    ch.section_heading,
                    ch.content,
                    json.dumps(ch.image_urls),
                    emb_blob,
                    now,
                ),
            )
            await db.execute(
                "INSERT INTO chunks_fts (chunk_id, title, section_heading, content) VALUES (?, ?, ?, ?)",
                (chunk_id, article.title, ch.section_heading, ch.content),
            )

        await db.execute(
            """
            INSERT INTO ingestion_manifest (
                url, status, lastmod, content_hash, attempts, last_error, category, folder, updated_at
            ) VALUES (?, 'indexed', ?, ?, 1, '', ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                status='indexed',
                lastmod=excluded.lastmod,
                content_hash=excluded.content_hash,
                attempts=ingestion_manifest.attempts + 1,
                last_error='',
                category=excluded.category,
                folder=excluded.folder,
                updated_at=excluded.updated_at
            """,
            (article.url, lastmod, article.content_hash, article.category, article.folder, now),
        )
        await db.commit()
    finally:
        await db.close()


async def deactivate_removed_urls(removed_urls: list[str]) -> int:
    if not removed_urls:
        return 0
    now = utc_now()
    db = await get_db()
    try:
        for url in removed_urls:
            await db.execute(
                "UPDATE ingestion_manifest SET status = 'removed', updated_at = ? WHERE url = ?",
                (now, url),
            )
            cur = await db.execute("SELECT article_id FROM articles WHERE url = ?", (url,))
            row = await cur.fetchone()
            if row:
                aid = row["article_id"]
                await db.execute("UPDATE articles SET active = 0, updated_at = ? WHERE article_id = ?", (now, aid))
                await db.execute("UPDATE chunks SET active = 0, updated_at = ? WHERE article_id = ?", (now, aid))
                await db.execute("UPDATE article_images SET active = 0, updated_at = ? WHERE article_id = ?", (now, aid))
                cur2 = await db.execute("SELECT chunk_id FROM chunks WHERE article_id = ?", (aid,))
                for cr in await cur2.fetchall():
                    await db.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (cr["chunk_id"],))
        await db.commit()
        return len(removed_urls)
    finally:
        await db.close()


async def ensure_seed_data_loaded(llm: KnowledgeLLMClient) -> int:
    """Populate representative Brilliant Directories articles if none of the seed articles are loaded."""
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT COUNT(*) AS cnt FROM articles WHERE url LIKE 'https://support.brilliantdirectories.com/%' AND active = 1"
        )
        row = await cur.fetchone()
        if row and int(row["cnt"]) > 0:
            return 0
    finally:
        await db.close()

    run_id = f"RUN-SEED-{uuid.uuid4().hex[:6].upper()}"
    now = utc_now()
    db = await get_db()
    try:
        await db.execute(
            "INSERT INTO ingestion_runs (run_id, status, mode, started_at, notes) VALUES (?, 'running', 'seed', ?, ?)",
            (run_id, now, "Initial seed snapshot of Brilliant Directories help articles + screenshots"),
        )
        await db.commit()
    finally:
        await db.close()

    added = 0
    for seed in SEED_ARTICLES:
        parsed = parse_article_html(seed.url, seed.html)
        if seed.category and not parsed.category:
            parsed.category = seed.category
        if seed.folder and not parsed.folder:
            parsed.folder = seed.folder
        preset_imgs = {im.image_url: im.vision_description for im in seed.images_meta}
        await _index_parsed_article(
            article=parsed,
            lastmod=seed.lastmod,
            run_id=run_id,
            llm=llm,
            analyze_images=True,
            preset_images=preset_imgs,
        )
        added += 1

    db = await get_db()
    try:
        await db.execute(
            "UPDATE ingestion_runs SET status='completed', finished_at=?, added=? WHERE run_id=?",
            (utc_now(), added, run_id),
        )
        await db.commit()
    finally:
        await db.close()
    return added


async def run_ingestion_job(
    llm: KnowledgeLLMClient,
    incremental: bool = True,
    max_pages: int = 30,
    analyze_images: bool = True,
    use_seed_on_network_error: bool = True,
    simulated_entries: list[tuple[SitemapEntry, str]] | None = None,
) -> IngestionRunReport:
    """Polite, resumable, incremental sitemap ingestion with rate-limiting and failure isolation."""
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
    started_at = utc_now()
    mode = "incremental" if incremental else "full"

    db = await get_db()
    try:
        await db.execute(
            "INSERT INTO ingestion_runs (run_id, status, mode, started_at) VALUES (?, 'running', ?, ?)",
            (run_id, mode, started_at),
        )
        await db.commit()
    finally:
        await db.close()

    added = updated = unchanged = removed = failed = 0
    notes = ""

    try:
        if simulated_entries is not None:
            entries = [e for e, _ in simulated_entries]
            html_map = {e.url: html for e, html in simulated_entries}
        else:
            html_map = {}
            try:
                entries = await fetch_sitemap_entries(settings.sitemap_url)
            except Exception as net_err:
                if use_seed_on_network_error:
                    seeded = await ensure_seed_data_loaded(llm)
                    notes = f"Sitemap unreachable ({net_err}); served seed snapshot ({seeded} new)."
                    db = await get_db()
                    try:
                        await db.execute(
                            "UPDATE ingestion_runs SET status='completed', finished_at=?, added=?, notes=? WHERE run_id=?",
                            (utc_now(), seeded, notes, run_id),
                        )
                        cur = await db.execute("SELECT COUNT(*) AS cnt FROM ingestion_manifest")
                        total = int((await cur.fetchone())["cnt"])
                        await db.commit()
                    finally:
                        await db.close()
                    return IngestionRunReport(
                        run_id=run_id,
                        status="completed",
                        mode=mode,
                        started_at=started_at,
                        finished_at=utc_now(),
                        added=seeded,
                        total_manifest=total,
                        notes=notes,
                    )
                raise

        # Load current manifest
        db = await get_db()
        try:
            cur = await db.execute("SELECT url, status, lastmod, content_hash FROM ingestion_manifest")
            manifest = {r["url"]: dict(r) for r in await cur.fetchall()}
        finally:
            await db.close()

        sitemap_urls = {e.url for e in entries}
        # Only mark removed if we inspected the full sitemap (not capped below total) or in simulated mode
        if simulated_entries is not None or len(entries) <= max_pages:
            removed_urls = [
                u for u, row in manifest.items()
                if u not in sitemap_urls and row["status"] != "removed"
            ]
            removed = await deactivate_removed_urls(removed_urls)

        to_process: list[SitemapEntry] = []
        for entry in entries[:max_pages]:
            prev = manifest.get(entry.url)
            if (
                incremental
                and prev
                and prev["status"] == "indexed"
                and (not entry.lastmod or entry.lastmod == prev["lastmod"])
            ):
                unchanged += 1
                continue
            to_process.append(entry)

        sem = asyncio.Semaphore(max(1, settings.crawl_concurrency))
        db_write_lock = asyncio.Lock()
        headers = {"User-Agent": "AI-Tech-Consultant-KnowledgeBrain/1.0"}

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            async def process_one(entry: SitemapEntry) -> str:
                async with sem:
                    if entry.url not in html_map:
                        await asyncio.sleep(settings.crawl_delay_seconds)
                    try:
                        html = html_map[entry.url] if entry.url in html_map else await _fetch_page_html(client, entry.url)
                        parsed = parse_article_html(entry.url, html)
                        prev = manifest.get(entry.url)
                        if prev and prev["status"] == "indexed" and prev["content_hash"] == parsed.content_hash:
                            return "unchanged"
                        async with db_write_lock:
                            await _index_parsed_article(
                                article=parsed,
                                lastmod=entry.lastmod,
                                run_id=run_id,
                                llm=llm,
                                analyze_images=analyze_images,
                            )
                        return "updated" if prev else "added"
                    except Exception as exc:
                        async with db_write_lock:
                            db_err = await get_db()
                            try:
                                await db_err.execute(
                                    """
                                    INSERT INTO ingestion_manifest (url, status, lastmod, attempts, last_error, updated_at)
                                    VALUES (?, 'failed', ?, 1, ?, ?)
                                    ON CONFLICT(url) DO UPDATE SET
                                        status='failed',
                                        attempts=ingestion_manifest.attempts + 1,
                                        last_error=excluded.last_error,
                                        updated_at=excluded.updated_at
                                    """,
                                    (entry.url, entry.lastmod, str(exc)[:300], utc_now()),
                                )
                                await db_err.commit()
                            finally:
                                await db_err.close()
                        return "failed"

            outcomes = await asyncio.gather(*(process_one(e) for e in to_process))
            for out in outcomes:
                if out == "added":
                    added += 1
                elif out == "updated":
                    updated += 1
                elif out == "unchanged":
                    unchanged += 1
                else:
                    failed += 1

        finished_at = utc_now()
        db = await get_db()
        try:
            await db.execute(
                """
                UPDATE ingestion_runs
                SET status='completed', finished_at=?, added=?, updated=?, unchanged=?, removed=?, failed=?, notes=?
                WHERE run_id=?
                """,
                (finished_at, added, updated, unchanged, removed, failed, notes, run_id),
            )
            cur = await db.execute("SELECT COUNT(*) AS cnt FROM ingestion_manifest")
            total = int((await cur.fetchone())["cnt"])
            await db.commit()
        finally:
            await db.close()

        return IngestionRunReport(
            run_id=run_id,
            status="completed",
            mode=mode,
            started_at=started_at,
            finished_at=finished_at,
            added=added,
            updated=updated,
            unchanged=unchanged,
            removed=removed,
            failed=failed,
            total_manifest=total,
            notes=notes,
        )
    except Exception as exc:
        db = await get_db()
        try:
            await db.execute(
                "UPDATE ingestion_runs SET status='failed', finished_at=?, notes=? WHERE run_id=?",
                (utc_now(), str(exc)[:400], run_id),
            )
            await db.commit()
        finally:
            await db.close()
        raise
