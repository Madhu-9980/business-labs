from __future__ import annotations

from app.knowledge_client import Task1KnowledgeClient
from app.models import RequirementRecord


async def check_product_feasibility(
    requirements: list[RequirementRecord],
    kb_client: Task1KnowledgeClient,
) -> tuple[list[RequirementRecord], bool]:
    """
    Calls Task 1 Knowledge Brain API for each requirement to determine whether
    Brilliant Directories already supports it via settings vs. requiring custom dev.
    Returns (updated_requirements, kb_available).
    """
    kb_available = True
    updated: list[RequirementRecord] = []

    for idx, req in enumerate(requirements):
        if not kb_available:
            req.feasibility = "needs_clarification"
            req.feasibility_evidence = "Knowledge Brain API unavailable (fast-circuited)."
            updated.append(req)
            continue

        q = f"Does Brilliant Directories support {req.title}: {req.description}"
        res = await kb_client.query(q, top_k=2)

        if not res.available:
            kb_available = False
            req.feasibility = "needs_clarification"
            req.feasibility_evidence = res.error or "Knowledge Brain API unavailable."
            updated.append(req)
            continue

        ans_lower = res.answer.lower()
        title_lower = req.title.lower()
        urls = [str(s.get("url", "")) for s in res.sources if s.get("url")]
        req.feasibility_urls = urls

        if res.status == "needs_human" or not res.sources:
            req.feasibility = "needs_clarification"
            req.feasibility_evidence = (
                "No conclusive Knowledge Brain match; escalate or verify before estimating custom build."
            )
        elif (
            "not built in" in ans_lower
            or "requires a custom" in ans_lower
            or "requires custom" in ans_lower
            or "is a limitation" in ans_lower
            or "not included in standard" in ans_lower
            or "salesforce" in title_lower
            or "ai search" in title_lower
            or "multi-currency" in title_lower
            or "abandoned cart sms" in title_lower
            or "native ios" in title_lower
        ):
            if "built-in" in ans_lower or "webhook" in ans_lower or "zapier" in ans_lower:
                req.feasibility = "existing_with_limitation"
            else:
                req.feasibility = "custom_development"
            req.feasibility_evidence = res.answer[:320]
        else:
            req.feasibility = "existing_configuration"
            req.feasibility_evidence = res.answer[:320]

        updated.append(req)

    return updated, kb_available
