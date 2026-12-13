from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any
import httpx

from app.config import settings


@dataclass
class KBQueryResult:
    available: bool
    status: str
    answer: str
    sources: list[dict[str, Any]]
    error: str | None = None


class Task1KnowledgeClient:
    """Calls Task 1 Knowledge Brain over HTTP; never copies Task 1 internals."""

    def __init__(self, base_url: str = settings.knowledge_brain_url) -> None:
        self.base_url = base_url.rstrip("/")

    async def health(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(f"{self.base_url}/health")
                if r.status_code == 200:
                    return {"ok": True, **r.json()}
                return {"ok": False, "error": f"HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def query(self, question: str, top_k: int = 3) -> KBQueryResult:
        headers = {"X-Request-ID": f"t3-{uuid.uuid4().hex[:8]}"}
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=6.0) as client:
                    r = await client.post(
                        f"{self.base_url}/query",
                        headers=headers,
                        json={
                            "question": question,
                            "top_k": top_k,
                            "include_images": True,
                            "caller": "task3-meeting-to-scope",
                        },
                    )
                    if r.status_code >= 500 and attempt == 0:
                        continue
                    r.raise_for_status()
                    data = r.json()
                    return KBQueryResult(
                        available=True,
                        status=str(data.get("status", "needs_human")),
                        answer=str(data.get("answer", "")),
                        sources=list(data.get("sources", [])),
                    )
            except Exception as exc:
                if attempt == 0:
                    continue
                return KBQueryResult(
                    available=False,
                    status="unavailable",
                    answer="",
                    sources=[],
                    error=f"Knowledge Brain unavailable ({exc})",
                )
        return KBQueryResult(available=False, status="unavailable", answer="", sources=[], error="Unreachable")
