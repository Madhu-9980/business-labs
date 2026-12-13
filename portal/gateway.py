from __future__ import annotations

import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

PORTAL_DIR = Path(__file__).resolve().parent
TASK1_URL = f"http://127.0.0.1:{os.getenv('TASK1_PORT', '8001')}"
TASK2_URL = f"http://127.0.0.1:{os.getenv('TASK2_PORT', '8002')}"
TASK3_URL = f"http://127.0.0.1:{os.getenv('TASK3_PORT', '8003')}"

app = FastAPI(title="AI Tech Consultant", docs_url=None, redoc_url=None)


@app.get("/")
async def serve_app() -> FileResponse:
    return FileResponse(PORTAL_DIR / "index.html")


@app.get("/api/overview")
async def get_overview() -> dict[str, object]:
    async with httpx.AsyncClient(timeout=3.0) as client:
        async def probe(url: str) -> dict[str, object]:
            try:
                r = await client.get(f"{url}/health")
                return {"online": r.status_code == 200, "data": r.json()}
            except Exception as exc:
                return {"online": False, "error": str(exc)}

        kb = await probe(TASK1_URL)
        inbox = await probe(TASK2_URL)
        scope = await probe(TASK3_URL)
    return {"knowledge": kb, "inbox": inbox, "scope": scope}


async def _proxy(request: Request, target_base: str, subpath: str) -> Response:
    url = f"{target_base}/{subpath.lstrip('/')}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    body = await request.body()
    headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in {"host", "content-length", "connection"}
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            upstream = await client.request(
                method=request.method,
                url=url,
                headers=headers,
                content=body,
            )
        resp_headers = {
            k: v
            for k, v in upstream.headers.items()
            if k.lower() not in {"content-encoding", "transfer-encoding", "connection"}
        }
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=resp_headers,
        )
    except Exception as exc:
        return Response(
            content=f'{{"error":"Service temporarily unavailable: {exc}"}}',
            status_code=503,
            media_type="application/json",
        )


@app.api_route("/kb/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_kb(request: Request, subpath: str) -> Response:
    return await _proxy(request, TASK1_URL, subpath)


@app.api_route("/inbox/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_inbox(request: Request, subpath: str) -> Response:
    return await _proxy(request, TASK2_URL, subpath)


@app.api_route("/scope/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_scope(request: Request, subpath: str) -> Response:
    return await _proxy(request, TASK3_URL, subpath)
