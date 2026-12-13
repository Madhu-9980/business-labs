from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class ImageRef(BaseModel):
    image_id: str
    image_url: str
    alt_text: str = ""
    surrounding_text: str = ""
    vision_description: str = ""


class SourceCitation(BaseModel):
    article_id: str
    title: str
    url: str
    section_heading: str = ""
    snippet: str = ""
    relevance: float = Field(ge=0.0, le=1.0)
    image_refs: list[ImageRef] = Field(default_factory=list)


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=15)
    include_images: bool = True
    model_override: str | None = None
    caller: str = "api"


class QueryResponse(BaseModel):
    request_id: str
    answer: str
    status: Literal["answered", "needs_human", "insufficient_evidence"]
    sources: list[SourceCitation] = Field(default_factory=list)
    images: list[ImageRef] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human: bool
    escalation_id: str | None = None
    model_used: str
    latency_ms: float
    cost_usd: float
    prompt_version: str


class IngestionRunRequest(BaseModel):
    incremental: bool = True
    max_pages: int = Field(default=30, ge=1, le=500)
    analyze_images: bool = True
    use_seed_on_network_error: bool = True


class IngestionRunReport(BaseModel):
    run_id: str
    status: Literal["running", "completed", "failed", "rolled_back"]
    mode: str
    started_at: str
    finished_at: str | None = None
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    failed: int = 0
    total_manifest: int = 0
    notes: str = ""


class EscalationCreate(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    reason: str = Field(..., min_length=2, max_length=500)
    retrieved_context: list[str] = Field(default_factory=list)
    caller: str = "api"


class EscalationResolve(BaseModel):
    expert_name: str = Field(..., min_length=1, max_length=120)
    answer: str = Field(..., min_length=5, max_length=4000)
    source_url: str | None = None
    expires_days: int | None = Field(default=None, ge=1, le=365)
    approve_for_retrieval: bool = True


class EscalationRecord(BaseModel):
    escalation_id: str
    question: str
    reason: str
    caller: str
    status: Literal["open", "resolved"]
    expert_name: str | None = None
    expert_answer: str | None = None
    source_url: str | None = None
    created_at: str
    resolved_at: str | None = None


class PromptRollbackRequest(BaseModel):
    prompt_name: str = "rag_answer"
    version: str
