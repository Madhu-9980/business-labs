from __future__ import annotations

import json
import re
from typing import Any

from app.db import get_db, utc_now
from retrieval.embeddings import cosine_similarity, embed_text


def _fts_query(question: str) -> str:
    tokens = re.findall(r"[a-zA-Z0-9]{2,}", question.lower())
    stop = {
        "how", "what", "where", "when", "why", "who", "does", "do", "is", "are",
        "can", "the", "a", "an", "to", "for", "of", "in", "on", "my", "our", "i", "we",
    }
    terms = [t for t in tokens if t not in stop][:10]
    if not terms:
        terms = tokens[:6]
    return " OR ".join(f'"{t}"' for t in terms) if terms else '""'


async def hybrid_search(question: str, top_k: int = 5, include_images: bool = True) -> list[dict[str, Any]]:
    """
    Hybrid retrieval combining:
    1) Vector cosine similarity over chunks
    2) SQLite FTS5 BM25 keyword search over chunks + screenshot descriptions
    3) Verified expert_knowledge records (human escalation resolutions)
    Fused via Reciprocal Rank Fusion (RRF) + lexical coverage signal.
    """
    q_emb = await embed_text(question)
    q_terms = {
        t
        for t in re.findall(r"[a-z0-9]{3,}", question.lower())
        if t not in {"how", "what", "where", "when", "does", "with", "from", "this", "that", "your", "have"}
    }
    fts_expr = _fts_query(question)
    now = utc_now()

    db = await get_db()
    try:
        # 1. Fetch active chunks + article metadata
        cur = await db.execute(
            """
            SELECT c.chunk_id, c.article_id, c.section_heading, c.content, c.image_refs_json, c.embedding_blob,
                   a.title, a.url, a.category, a.folder
            FROM chunks c
            JOIN articles a ON a.article_id = c.article_id
            WHERE c.active = 1 AND a.active = 1
            """
        )
        rows = [dict(r) for r in await cur.fetchall()]

        # 2. Vector ranking
        vec_scored: list[tuple[str, float]] = []
        row_map: dict[str, dict[str, Any]] = {}
        for r in rows:
            cid = r["chunk_id"]
            row_map[cid] = r
            sim = cosine_similarity(q_emb, r["embedding_blob"])
            vec_scored.append((cid, sim))
        vec_scored.sort(key=lambda x: x[1], reverse=True)
        vec_rank = {cid: idx + 1 for idx, (cid, _) in enumerate(vec_scored)}
        vec_sim_map = {cid: sim for cid, sim in vec_scored}

        # 3. FTS5 BM25 ranking
        fts_rank: dict[str, int] = {}
        if fts_expr != '""':
            try:
                cur_fts = await db.execute(
                    "SELECT chunk_id, bm25(chunks_fts) AS score FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY score LIMIT 40",
                    (fts_expr,),
                )
                for idx, r in enumerate(await cur_fts.fetchall()):
                    if r["chunk_id"] in row_map:
                        fts_rank[r["chunk_id"]] = idx + 1
            except Exception:
                pass

        # 4. Fuse scores
        candidates: list[dict[str, Any]] = []
        for cid, r in row_map.items():
            vr = vec_rank.get(cid, 999)
            fr = fts_rank.get(cid, 999)
            rrf = (1.0 / (20 + vr)) + (1.2 / (20 + fr) if cid in fts_rank else 0.0)
            v_sim = vec_sim_map.get(cid, 0.0)
            haystack = f"{r['title']} {r['section_heading']} {r['content']}".lower()
            lex_cov = (sum(1 for t in q_terms if t in haystack) / max(1, len(q_terms))) if q_terms else 0.0
            fts_bonus = (0.25 * min(1.0, lex_cov * 2.0)) if cid in fts_rank else 0.0
            rrf_scaled = rrf * min(1.0, lex_cov * 2.0 + 0.15)
            # Weighted relevance normalized to [0, 1]
            relevance = min(1.0, round(0.45 * v_sim + 0.35 * lex_cov + fts_bonus + rrf_scaled, 4))

            imgs: list[dict[str, Any]] = []
            if include_images:
                cur_img = await db.execute(
                    """
                    SELECT image_id, image_url, alt_text, surrounding_text, vision_description
                    FROM article_images
                    WHERE article_id = ? AND active = 1
                    """,
                    (r["article_id"],),
                )
                imgs = [dict(im) for im in await cur_img.fetchall()]

            candidates.append(
                {
                    "chunk_id": cid,
                    "article_id": r["article_id"],
                    "title": r["title"],
                    "url": r["url"],
                    "section_heading": r["section_heading"],
                    "content": r["content"],
                    "relevance": relevance,
                    "images": imgs,
                }
            )

        # 5. Include approved, non-expired expert_knowledge records
        cur_exp = await db.execute(
            """
            SELECT record_id, escalation_id, question, answer, source_url, expires_at
            FROM expert_knowledge
            WHERE active = 1 AND (expires_at IS NULL OR expires_at > ?)
            """,
            (now,),
        )
        for exp in await cur_exp.fetchall():
            exp_text = f"Question: {exp['question']}\nExpert Answer: {exp['answer']}"
            exp_emb = await embed_text(exp_text)
            sim = cosine_similarity(q_emb, exp_emb)
            lex_cov = (sum(1 for t in q_terms if t in exp_text.lower()) / max(1, len(q_terms))) if q_terms else 0.0
            rel = min(1.0, round(0.50 * sim + 0.50 * lex_cov, 4))
            candidates.append(
                {
                    "chunk_id": exp["record_id"],
                    "article_id": exp["record_id"],
                    "title": f"Expert Verified Answer ({exp['escalation_id']})",
                    "url": exp["source_url"] or f"expert://knowledge/{exp['record_id']}",
                    "section_heading": "Human Expert Resolution",
                    "content": exp_text,
                    "relevance": rel,
                    "images": [],
                }
            )

        candidates.sort(key=lambda c: c["relevance"], reverse=True)
        # Deduplicate by article_id to return diverse supporting articles while keeping highest chunk
        deduped: list[dict[str, Any]] = []
        seen_articles: set[str] = set()
        for c in candidates:
            if c["article_id"] not in seen_articles:
                seen_articles.add(c["article_id"])
                deduped.append(c)
            if len(deduped) >= top_k:
                break
        return deduped
    finally:
        await db.close()
