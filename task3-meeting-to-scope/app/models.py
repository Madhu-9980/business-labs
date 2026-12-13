from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class RequirementRecord(BaseModel):
    req_id: str
    title: str
    description: str
    source_quote: str
    speaker: str = "Client"
    timestamp: str = ""
    explicit_or_inferred: Literal["explicit", "inferred"] = "explicit"
    status: Literal["confirmed", "unclear", "disputed"] = "confirmed"
    priority: Literal["must_have", "should_have", "optional"] = "must_have"
    feasibility: Literal[
        "existing_configuration",
        "existing_with_limitation",
        "custom_development",
        "needs_clarification",
    ] = "needs_clarification"
    feasibility_evidence: str = ""
    feasibility_urls: list[str] = Field(default_factory=list)
    acceptance_criteria: str = ""
    dependencies: list[str] = Field(default_factory=list)
    estimate_status: Literal["not_estimated", "estimated", "needs_review"] = "estimated"


class TaskEstimate(BaseModel):
    task_id: str
    req_id: str
    deliverable: str
    task_name: str
    low_hours: float
    likely_hours: float
    high_hours: float
    reasoning: str
    assumptions: str = ""
    dependencies: str = ""


class ScopeOfWork(BaseModel):
    project_objective: str
    current_problem: str
    agreed_requirements: list[str] = Field(default_factory=list)
    proposed_solution: str
    deliverables: list[str] = Field(default_factory=list)
    explicit_exclusions: list[str] = Field(default_factory=list)
    assumptions_and_dependencies: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    client_responsibilities: list[str] = Field(default_factory=list)
    open_questions_and_risks: list[str] = Field(default_factory=list)


class ClientProposal(BaseModel):
    executive_summary: str
    problem_and_solution: str
    deliverables_summary: list[str] = Field(default_factory=list)
    timeline_milestones: list[str] = Field(default_factory=list)
    total_low_hours: float
    total_likely_hours: float
    total_high_hours: float
    hourly_rate: float
    currency: str
    estimated_price_range: str
    pricing_assumptions: str
    next_steps: list[str] = Field(default_factory=list)


class ScopeDiffItem(BaseModel):
    req_id: str
    change_type: Literal["ADDED", "MODIFIED", "REMOVED", "UNCHANGED", "OUT_OF_SCOPE"]
    summary: str
    previous_text: str = ""
    new_text: str = ""
    delta_likely_hours: float = 0.0
    needs_extra_quote: bool = False


class ScopeDiffReport(BaseModel):
    baseline_version: int
    new_version: int
    items: list[ScopeDiffItem] = Field(default_factory=list)
    net_delta_likely_hours: float = 0.0
    out_of_scope_count: int = 0
    summary: str = ""


class GenerateScopeRequest(BaseModel):
    project_id: str | None = None
    project_name: str = Field(..., min_length=2, max_length=200)
    meeting_title: str = Field(..., min_length=2, max_length=200)
    transcript_text: str = Field(..., min_length=20)
    hourly_rate: float = Field(default=85.0, ge=10.0, le=1000.0)
    currency: str = "USD"
    model_override: str | None = None


class ApprovalRequest(BaseModel):
    reviewer: str = Field(..., min_length=1, max_length=120)
    notes: str = ""
