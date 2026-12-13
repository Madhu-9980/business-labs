from __future__ import annotations

from app.models import ClientProposal, ScopeOfWork, TaskEstimate


def generate_client_proposal(
    project_name: str,
    scope: ScopeOfWork,
    tasks: list[TaskEstimate],
    hourly_rate: float,
    currency: str,
) -> ClientProposal:
    total_low = round(sum(t.low_hours for t in tasks), 1)
    total_likely = round(sum(t.likely_hours for t in tasks), 1)
    total_high = round(sum(t.high_hours for t in tasks), 1)

    low_cost = round(total_low * hourly_rate, 2)
    likely_cost = round(total_likely * hourly_rate, 2)
    high_cost = round(total_high * hourly_rate, 2)

    return ClientProposal(
        executive_summary=(
            f"This proposal outlines the scoped delivery plan for {project_name}. "
            f"By reusing built-in Brilliant Directories configuration where verified, total estimated effort is "
            f"{total_likely} likely hours ({total_low}–{total_high} hrs range)."
        ),
        problem_and_solution=f"{scope.current_problem} {scope.proposed_solution}",
        deliverables_summary=scope.deliverables,
        timeline_milestones=[
            "Milestone 1 (Days 1–3): Baseline sign-off, built-in settings configuration, and discovery clarifications.",
            "Milestone 2 (Days 4–10): Custom feature/integration build and staging deployment.",
            "Milestone 3 (Days 11–14): Client UAT, acceptance sign-off, and production launch.",
        ],
        total_low_hours=total_low,
        total_likely_hours=total_likely,
        total_high_hours=total_high,
        hourly_rate=hourly_rate,
        currency=currency,
        estimated_price_range=f"{currency} {low_cost:,.2f} – {high_cost:,.2f} (Likely: {currency} {likely_cost:,.2f})",
        pricing_assumptions=(
            f"Calculated at configurable rate of {currency} {hourly_rate:.2f}/hr, excluding taxes and third-party SaaS fees. "
            "Not a binding commercial quote until human consultant approval."
        ),
        next_steps=[
            "Review and resolve open questions listed in the Scope of Work.",
            "Human Consultant approves this proposal before sending to client.",
            "Client signs Scope Baseline to lock deliverables.",
        ],
    )
