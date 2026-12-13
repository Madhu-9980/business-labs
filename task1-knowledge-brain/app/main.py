from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.config import settings
from app.db import (
    create_escalation,
    get_active_prompt,
    get_db,
    init_db,
    rollback_prompt,
    utc_now,
)
from app.llm import KnowledgeLLMClient, parse_json_object
from app.models import (
    EscalationCreate,
    EscalationRecord,
    EscalationResolve,
    ImageRef,
    IngestionRunReport,
    IngestionRunRequest,
    PromptRollbackRequest,
    QueryRequest,
    QueryResponse,
    SourceCitation,
)
from ingestion.crawler import ensure_seed_data_loaded, run_ingestion_job
from retrieval.search import hybrid_search

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
llm_client = KnowledgeLLMClient()


async def _daily_sync_loop() -> None:
    interval = max(3600.0, settings.daily_sync_hours * 3600.0)
    while True:
        await asyncio.sleep(interval)
        try:
            await run_ingestion_job(
                llm=llm_client,
                incremental=True,
                max_pages=30,
                analyze_images=True,
                use_seed_on_network_error=True,
            )
        except Exception:
            pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    await ensure_seed_data_loaded(llm_client)
    task = asyncio.create_task(_daily_sync_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="Task 1 — Knowledge Brain API",
    description=(
        "Shared multimodal RAG Knowledge Brain over the Brilliant Directories Solution Center. "
        "Used by Task 2 (Inbox Agent) and Task 3 (Meeting-to-Scope)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", include_in_schema=False)
async def serve_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, object]:
    db = await get_db()
    try:
        cur_a = await db.execute("SELECT COUNT(*) AS cnt FROM articles WHERE active = 1")
        articles_cnt = int((await cur_a.fetchone())["cnt"])
        cur_c = await db.execute("SELECT COUNT(*) AS cnt FROM chunks WHERE active = 1")
        chunks_cnt = int((await cur_c.fetchone())["cnt"])
        cur_i = await db.execute("SELECT COUNT(*) AS cnt FROM article_images WHERE active = 1")
        images_cnt = int((await cur_i.fetchone())["cnt"])
        cur_e = await db.execute("SELECT COUNT(*) AS cnt FROM escalations WHERE status = 'open'")
        open_esc = int((await cur_e.fetchone())["cnt"])
    finally:
        await db.close()

    return {
        "status": "ok",
        "service": "task1-knowledge-brain",
        "live_claude_enabled": llm_client.has_live_claude,
        "live_gemini_enabled": llm_client.has_live_gemini,
        "active_provider": llm_client.active_provider,
        "articles_indexed": articles_cnt,
        "chunks_indexed": chunks_cnt,
        "images_indexed": images_cnt,
        "open_escalations": open_esc,
    }


@app.post("/query", response_model=QueryResponse)
async def query_knowledge(req: QueryRequest) -> QueryResponse:
    request_id = f"KB-{uuid.uuid4().hex[:10].upper()}"
    prompt_version, system_prompt = await get_active_prompt("rag_answer")
    evidence = await hybrid_search(
        question=req.question,
        top_k=req.top_k,
        include_images=req.include_images,
    )

    # Guard: abstain when top relevance is below threshold
    top_rel = evidence[0]["relevance"] if evidence else 0.0
    if not evidence or top_rel < settings.abstention_threshold:
        escalation_id = await create_escalation(
            question=req.question,
            reason=f"Insufficient evidence (top relevance {top_rel:.3f} < threshold {settings.abstention_threshold})",
            retrieved_context=[f"{e['title']} ({e['url']})" for e in evidence[:3]],
            caller=req.caller,
        )
        resp = QueryResponse(
            request_id=request_id,
            answer=(
                "I could not find reliable documentation in the Knowledge Brain to answer this question. "
                f"I have created human expert escalation {escalation_id} so an expert can verify and add the answer."
            ),
            status="needs_human",
            sources=[],
            images=[],
            confidence=round(top_rel, 3),
            needs_human=True,
            escalation_id=escalation_id,
            model_used="abstention-guard",
            latency_ms=1.0,
            cost_usd=0.0,
            prompt_version=prompt_version,
        )
    else:
        llm_res = await llm_client.generate_grounded_answer(
            question=req.question,
            evidence_blocks=evidence,
            system_prompt=system_prompt,
            model_override=req.model_override,
        )
        parsed = parse_json_object(llm_res.text) or {}
        answer_text = str(parsed.get("answer") or llm_res.text).strip()
        raw_status = str(parsed.get("status") or "answered")
        needs_human = raw_status != "answered"
        confidence = float(parsed.get("confidence") or top_rel)
        confidence = max(0.0, min(1.0, round(confidence, 3)))

        escalation_id = None
        if needs_human:
            escalation_id = await create_escalation(
                question=req.question,
                reason=str(parsed.get("missing_info") or "Model flagged insufficient evidence"),
                retrieved_context=[f"{e['title']} ({e['url']})" for e in evidence[:3]],
                caller=req.caller,
            )

        sources: list[SourceCitation] = []
        all_images: list[ImageRef] = []
        seen_img_ids: set[str] = set()
        for ev in evidence:
            ev_imgs = [
                ImageRef(
                    image_id=im["image_id"],
                    image_url=im["image_url"],
                    alt_text=im.get("alt_text", ""),
                    surrounding_text=im.get("surrounding_text", ""),
                    vision_description=im.get("vision_description", ""),
                )
                for im in ev.get("images", [])
            ]
            for im_ref in ev_imgs:
                if im_ref.image_id not in seen_img_ids:
                    seen_img_ids.add(im_ref.image_id)
                    all_images.append(im_ref)

            sources.append(
                SourceCitation(
                    article_id=ev["article_id"],
                    title=ev["title"],
                    url=ev["url"],
                    section_heading=ev.get("section_heading", ""),
                    snippet=ev["content"][:260],
                    relevance=round(min(1.0, max(0.0, float(ev["relevance"]))), 3),
                    image_refs=ev_imgs,
                )
            )

        resp = QueryResponse(
            request_id=request_id,
            answer=answer_text,
            status="needs_human" if needs_human else "answered",
            sources=sources,
            images=all_images,
            confidence=confidence,
            needs_human=needs_human,
            escalation_id=escalation_id,
            model_used=llm_res.model_used,
            latency_ms=llm_res.latency_ms,
            cost_usd=llm_res.cost_usd,
            prompt_version=prompt_version,
        )

    db = await get_db()
    try:
        await db.execute(
            """
            INSERT INTO query_logs (
                request_id, caller, question, status, model_used, latency_ms, cost_usd, prompt_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resp.request_id,
                req.caller,
                req.question,
                resp.status,
                resp.model_used,
                resp.latency_ms,
                resp.cost_usd,
                resp.prompt_version,
                utc_now(),
            ),
        )
        await db.commit()
    finally:
        await db.close()

    return resp


@app.post("/ingestion/run", response_model=IngestionRunReport)
async def trigger_ingestion(req: IngestionRunRequest) -> IngestionRunReport:
    return await run_ingestion_job(
        llm=llm_client,
        incremental=req.incremental,
        max_pages=req.max_pages,
        analyze_images=req.analyze_images,
        use_seed_on_network_error=req.use_seed_on_network_error,
    )


@app.get("/ingestion/status")
async def get_ingestion_status() -> dict[str, object]:
    db = await get_db()
    try:
        cur_runs = await db.execute(
            "SELECT * FROM ingestion_runs ORDER BY started_at DESC LIMIT 10"
        )
        runs = [dict(r) for r in await cur_runs.fetchall()]
        cur_man = await db.execute(
            "SELECT status, COUNT(*) AS cnt FROM ingestion_manifest GROUP BY status"
        )
        manifest_counts = {r["status"]: r["cnt"] for r in await cur_man.fetchall()}
        return {"runs": runs, "manifest_counts": manifest_counts}
    finally:
        await db.close()


@app.get("/articles")
async def list_articles(limit: int = 50) -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute(
            """
            SELECT a.article_id, a.url, a.title, a.category, a.folder, a.lastmod, a.updated_at,
                   (SELECT COUNT(*) FROM chunks c WHERE c.article_id = a.article_id AND c.active = 1) AS chunk_count,
                   (SELECT COUNT(*) FROM article_images i WHERE i.article_id = a.article_id AND i.active = 1) AS image_count
            FROM articles a
            WHERE a.active = 1
            ORDER BY a.updated_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        return {"articles": [dict(r) for r in await cur.fetchall()]}
    finally:
        await db.close()


@app.get("/articles/{article_id}")
async def get_article(article_id: str) -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute("SELECT * FROM articles WHERE article_id = ?", (article_id,))
        art = await cur.fetchone()
        if not art:
            raise HTTPException(status_code=404, detail="Article not found")
        cur_img = await db.execute(
            "SELECT * FROM article_images WHERE article_id = ? AND active = 1", (article_id,)
        )
        images = [dict(r) for r in await cur_img.fetchall()]
        return {"article": dict(art), "images": images}
    finally:
        await db.close()


@app.get("/escalations")
async def list_escalations(status: str | None = None) -> dict[str, object]:
    db = await get_db()
    try:
        if status:
            cur = await db.execute(
                "SELECT * FROM escalations WHERE status = ? ORDER BY created_at DESC", (status,)
            )
        else:
            cur = await db.execute("SELECT * FROM escalations ORDER BY created_at DESC")
        return {"escalations": [dict(r) for r in await cur.fetchall()]}
    finally:
        await db.close()


@app.post("/escalations", response_model=EscalationRecord)
async def manual_escalation(req: EscalationCreate) -> EscalationRecord:
    esc_id = await create_escalation(
        question=req.question,
        reason=req.reason,
        retrieved_context=req.retrieved_context,
        caller=req.caller,
    )
    db = await get_db()
    try:
        cur = await db.execute("SELECT * FROM escalations WHERE escalation_id = ?", (esc_id,))
        row = dict(await cur.fetchone())
        return EscalationRecord(**row)
    finally:
        await db.close()


@app.post("/escalations/{escalation_id}/resolve")
async def resolve_escalation(escalation_id: str, req: EscalationResolve) -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT * FROM escalations WHERE escalation_id = ?", (escalation_id,)
        )
        esc = await cur.fetchone()
        if not esc:
            raise HTTPException(status_code=404, detail="Escalation not found")

        now = utc_now()
        await db.execute(
            """
            UPDATE escalations
            SET status = 'resolved', expert_name = ?, expert_answer = ?, source_url = ?, resolved_at = ?
            WHERE escalation_id = ?
            """,
            (req.expert_name, req.answer, req.source_url or "", now, escalation_id),
        )

        record_id = None
        if req.approve_for_retrieval:
            record_id = f"EXP-{uuid.uuid4().hex[:8].upper()}"
            expires_at = (
                (datetime.now(timezone.utc) + timedelta(days=req.expires_days)).isoformat()
                if req.expires_days
                else None
            )
            await db.execute(
                """
                INSERT INTO expert_knowledge (
                    record_id, escalation_id, question, answer, source_url, version, active, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (
                    record_id,
                    escalation_id,
                    esc["question"],
                    req.answer,
                    req.source_url or "",
                    expires_at,
                    now,
                ),
            )
        await db.commit()
        return {
            "escalation_id": escalation_id,
            "status": "resolved",
            "expert_record_id": record_id,
            "indexed_for_retrieval": req.approve_for_retrieval,
        }
    finally:
        await db.close()


@app.get("/prompts")
async def list_prompts() -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT prompt_name, version, notes, active, created_at, template FROM prompt_versions ORDER BY prompt_name, version"
        )
        return {"prompts": [dict(r) for r in await cur.fetchall()]}
    finally:
        await db.close()


@app.post("/prompts/rollback")
async def api_rollback_prompt(req: PromptRollbackRequest) -> dict[str, object]:
    ok = await rollback_prompt(req.prompt_name, req.version)
    if not ok:
        raise HTTPException(status_code=404, detail="Prompt version not found")
    return {"status": "rolled_back", "prompt_name": req.prompt_name, "active_version": req.version}


@app.get("/metrics")
async def get_metrics() -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute(
            """
            SELECT COUNT(*) AS total_queries,
                   SUM(CASE WHEN status = 'answered' THEN 1 ELSE 0 END) AS answered,
                   SUM(CASE WHEN status = 'needs_human' THEN 1 ELSE 0 END) AS escalated,
                   ROUND(AVG(latency_ms), 2) AS avg_latency_ms,
                   ROUND(SUM(cost_usd), 6) AS total_cost_usd
            FROM query_logs
            """
        )
        row = dict(await cur.fetchone())
        cur_m = await db.execute(
            "SELECT model_used, COUNT(*) AS calls, ROUND(AVG(latency_ms), 2) AS avg_ms, ROUND(SUM(cost_usd), 6) AS cost_usd FROM query_logs GROUP BY model_used"
        )
        by_model = [dict(r) for r in await cur_m.fetchall()]
        return {"summary": row, "by_model": by_model}
    finally:
        await db.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=settings.port, reload=False)
