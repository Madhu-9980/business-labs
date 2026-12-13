from __future__ import annotations

from app.models import RequirementRecord, ScopeOfWork


def build_scope_of_work(
    project_name: str,
    requirements: list[RequirementRecord],
    open_questions: list[str],
) -> ScopeOfWork:
    """Builds a structured Scope of Work separating configuration from custom work and exclusions."""
    agreed = [f"[{r.req_id}] {r.title} ({r.feasibility.replace('_', ' ')}): {r.description}" for r in requirements]

    config_items = [r for r in requirements if r.feasibility == "existing_configuration"]
    custom_items = [r for r in requirements if r.feasibility != "existing_configuration"]

    deliverables = [
        f"D-{i+1}: {r.title} — "
        + (
            "Configure built-in Brilliant Directories settings & verify"
            if r.feasibility == "existing_configuration"
            else "Custom implementation, integration & QA"
        )
        for i, r in enumerate(requirements)
    ]

    exclusions = [
        "Third-party SaaS subscription fees (e.g., Stripe transaction fees, Zapier, Twilio, Salesforce licenses).",
        "Unlisted requirements or new post-baseline integrations (billed via Change Request).",
    ]
    if not any("native ios" in r.title.lower() for r in requirements):
        exclusions.append("Native iOS/Android mobile app packaging (mobile responsive web only).")

    acceptance = [
        f"{r.req_id} ({r.title}): {r.acceptance_criteria}" for r in requirements
    ]

    risks = list(open_questions)
    for r in requirements:
        if r.status == "unclear":
            risks.append(f"{r.req_id} ({r.title}) needs client clarification on exact behavior before build.")
        if r.feasibility == "needs_clarification":
            risks.append(f"{r.req_id} ({r.title}) could not be verified in Knowledge Brain; verify manually.")

    return ScopeOfWork(
        project_objective=f"Deliver {project_name} leveraging built-in product settings first and targeted custom engineering only where needed.",
        current_problem=f"Client reported gaps across {len(requirements)} areas requiring structured configuration and/or custom development.",
        agreed_requirements=agreed,
        proposed_solution=(
            f"Use built-in configuration for {len(config_items)} requirement(s) to minimize cost, "
            f"and scoped custom development/integrations for {len(custom_items)} requirement(s)."
        ),
        deliverables=deliverables,
        explicit_exclusions=exclusions,
        assumptions_and_dependencies=[
            "Client provides admin credentials and third-party API/webhook keys within 2 business days of kickoff.",
            "All product capability checks were grounded against the Task 1 Knowledge Brain.",
        ],
        acceptance_criteria=acceptance,
        client_responsibilities=[
            "Approve baseline Scope of Work before development starts.",
            "Provide timely UAT sign-off on staging environment.",
        ],
        open_questions_and_risks=list(dict.fromkeys(risks)),
    )
