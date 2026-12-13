from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from agents.estimation_agent import estimate_tasks
from agents.feasibility_agent import check_product_feasibility
from agents.proposal_agent import generate_client_proposal
from agents.scope_agent import build_scope_of_work
from agents.transcript_analyst import analyze_transcript
from app.config import settings
from app.db import get_db, init_db, log_audit, utc_now
from app.knowledge_client import Task1KnowledgeClient
from app.llm import ScopeLLMClient
from app.models import (
    ApprovalRequest,
    GenerateScopeRequest,
    RequirementRecord,
    TaskEstimate,
)
from scope_diff.comparator import compare_against_baseline

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
llm_client = ScopeLLMClient()
kb_client = Task1KnowledgeClient()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="Task 3 — Meeting to Scope of Work API",
    description=(
        "Multi-agent team turning client meeting transcripts into structured requirements, "
        "Task 1 Knowledge Brain feasibility checks, Low/Likely/High hour estimates, "
        "client proposals, and follow-up scope diffs with mandatory human approval."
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
    kb = await kb_client.health()
    db = await get_db()
    try:
        cur = await db.execute("SELECT COUNT(*) AS cnt FROM projects")
        cnt = int((await cur.fetchone())["cnt"])
    finally:
        await db.close()
    return {
        "status": "ok",
        "service": "task3-meeting-to-scope",
        "live_claude_enabled": llm_client.has_live_claude,
        "live_gemini_enabled": llm_client.has_live_gemini,
        "active_provider": llm_client.active_provider,
        "knowledge_brain": kb,
        "projects_count": cnt,
    }


@app.get("/api/transcripts")
async def list_sample_transcripts() -> dict[str, object]:
    files = sorted(settings.transcripts_dir.glob("*.txt"))
    out = []
    for f in files:
        text = f.read_text(encoding="utf-8")
        first_line = text.splitlines()[0] if text else f.stem
        out.append({"filename": f.name, "title": first_line, "text": text})
    return {"transcripts": out}


@app.get("/api/projects")
async def list_projects() -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute("SELECT * FROM projects ORDER BY updated_at DESC")
        projects = [dict(r) for r in await cur.fetchall()]
        return {"projects": projects}
    finally:
        await db.close()


@app.get("/api/projects/{project_id}")
async def get_project(project_id: str) -> dict[str, object]:
    db = await get_db()
    try:
        cur = await db.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,))
        proj = await cur.fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        cur_v = await db.execute(
            "SELECT * FROM project_versions WHERE project_id = ? ORDER BY version_num DESC",
            (project_id,),
        )
        versions = []
        for r in await cur_v.fetchall():
            item = dict(r)
            item["artifact"] = json.loads(item.pop("artifact_json"))
            item["diff"] = json.loads(item.pop("diff_json")) if item.get("diff_json") else None
            versions.append(item)
        cur_l = await db.execute(
            "SELECT * FROM audit_logs WHERE project_id = ? ORDER BY created_at DESC LIMIT 20",
            (project_id,),
        )
        logs = [dict(r) for r in await cur_l.fetchall()]
        return {"project": dict(proj), "versions": versions, "audit_logs": logs}
    finally:
        await db.close()


@app.post("/api/scope/generate")
async def generate_scope(req: GenerateScopeRequest) -> dict[str, object]:
    now = utc_now()
    project_id = req.project_id or f"PRJ-{uuid.uuid4().hex[:8].upper()}"

    # 1. Transcript Analyst (map-reduce chunking preserving speaker & timestamp quotes)
    reqs, open_qs, chunk_count, model_used, latency_ms, cost_usd = await analyze_transcript(
        req.transcript_text, llm_client, req.model_override
    )

    # 2. Feasibility Agent (calls Task 1 Knowledge Brain API)
    reqs, kb_available = await check_product_feasibility(reqs, kb_client)

    # 3. Scope Agent
    scope = build_scope_of_work(req.project_name, reqs, open_qs)

    # 4. Estimation Agent (Low / Likely / High)
    tasks = estimate_tasks(reqs)

    # 5. Proposal Agent
    proposal = generate_client_proposal(
        project_name=req.project_name,
        scope=scope,
        tasks=tasks,
        hourly_rate=req.hourly_rate,
        currency=req.currency,
    )

    db = await get_db()
    try:
        cur = await db.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,))
        proj_row = await cur.fetchone()
        if not proj_row:
            await db.execute(
                "INSERT INTO projects (project_id, project_name, approved_baseline_version, created_at, updated_at) VALUES (?, ?, NULL, ?, ?)",
                (project_id, req.project_name, now, now),
            )
            next_version = 1
            baseline_version = None
        else:
            baseline_version = proj_row["approved_baseline_version"]
            cur_max = await db.execute(
                "SELECT COALESCE(MAX(version_num), 0) AS m FROM project_versions WHERE project_id = ?",
                (project_id,),
            )
            next_version = int((await cur_max.fetchone())["m"]) + 1
            await db.execute(
                "UPDATE projects SET updated_at = ? WHERE project_id = ?", (now, project_id)
            )

        # Compare against APPROVED baseline if one exists
        diff_report = None
        if baseline_version is not None:
            cur_base = await db.execute(
                "SELECT artifact_json FROM project_versions WHERE project_id = ? AND version_num = ?",
                (project_id, baseline_version),
            )
            base_row = await cur_base.fetchone()
            if base_row:
                base_art = json.loads(base_row["artifact_json"])
                base_reqs = [RequirementRecord(**r) for r in base_art["requirements"]]
                base_tasks = [TaskEstimate(**t) for t in base_art["tasks"]]
                diff_report = compare_against_baseline(
                    baseline_version=int(baseline_version),
                    new_version=next_version,
                    baseline_reqs=base_reqs,
                    baseline_tasks=base_tasks,
                    new_reqs=reqs,
                    new_tasks=tasks,
                )

        transcript_id = f"TRN-{uuid.uuid4().hex[:8].upper()}"
        await db.execute(
            "INSERT INTO transcripts (transcript_id, project_id, meeting_title, raw_text, chunk_count, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (transcript_id, project_id, req.meeting_title, req.transcript_text, chunk_count, now),
        )

        artifact = {
            "meeting_title": req.meeting_title,
            "kb_available": kb_available,
            "chunk_count": chunk_count,
            "requirements": [r.model_dump() for r in reqs],
            "scope": scope.model_dump(),
            "tasks": [t.model_dump() for t in tasks],
            "proposal": proposal.model_dump(),
        }
        diff_dict = diff_report.model_dump() if diff_report else None
        version_id = f"VER-{uuid.uuid4().hex[:8].upper()}"
        await db.execute(
            """
            INSERT INTO project_versions (
                version_id, project_id, version_num, transcript_id, artifact_json, diff_json,
                approved, model_used, latency_ms, cost_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
            """,
            (
                version_id,
                project_id,
                next_version,
                transcript_id,
                json.dumps(artifact),
                json.dumps(diff_dict) if diff_dict else None,
                model_used,
                latency_ms,
                cost_usd,
                now,
            ),
        )
        await db.commit()
    finally:
        await db.close()

    await log_audit(
        project_id,
        "scope_generated",
        "multi-agent-team",
        json.dumps({"version": next_version, "reqs": len(reqs), "kb_available": kb_available}),
    )

    return {
        "project_id": project_id,
        "project_name": req.project_name,
        "version_num": next_version,
        "approved": False,
        "kb_available": kb_available,
        "model_used": model_used,
        "latency_ms": latency_ms,
        "cost_usd": cost_usd,
        "artifact": artifact,
        "diff": diff_dict,
    }


@app.post("/api/projects/{project_id}/versions/{version_num}/approve")
async def approve_version(project_id: str, version_num: int, req: ApprovalRequest) -> dict[str, object]:
    now = utc_now()
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT * FROM project_versions WHERE project_id = ? AND version_num = ?",
            (project_id, version_num),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Project version not found")

        await db.execute(
            "UPDATE project_versions SET approved = 1, reviewer = ?, approval_notes = ?, approved_at = ? WHERE project_id = ? AND version_num = ?",
            (req.reviewer, req.notes, now, project_id, version_num),
        )
        await db.execute(
            "UPDATE projects SET approved_baseline_version = ?, updated_at = ? WHERE project_id = ?",
            (version_num, now, project_id),
        )
        await db.commit()
    finally:
        await db.close()

    await log_audit(
        project_id,
        "version_approved",
        req.reviewer,
        json.dumps({"version_num": version_num, "notes": req.notes}),
    )
    return {
        "project_id": project_id,
        "version_num": version_num,
        "approved": True,
        "approved_baseline_version": version_num,
        "reviewer": req.reviewer,
        "approved_at": now,
    }


@app.get("/api/projects/{project_id}/versions/{version_num}/export")
async def export_proposal(project_id: str, version_num: int) -> dict[str, object]:
    """Enforces human approval gate before any proposal can be exported/sent to a client."""
    db = await get_db()
    try:
        cur = await db.execute(
            "SELECT * FROM project_versions WHERE project_id = ? AND version_num = ?",
            (project_id, version_num),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Version not found")
        if int(row["approved"]) != 1:
            raise HTTPException(
                status_code=403,
                detail="Human approval required: unapproved scope/proposal cannot reach the client.",
            )
        return {
            "project_id": project_id,
            "version_num": version_num,
            "approved_by": row["reviewer"],
            "approved_at": row["approved_at"],
            "artifact": json.loads(row["artifact_json"]),
        }
    finally:
        await db.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=settings.port, reload=False)
