from __future__ import annotations

from app.models import RequirementRecord, TaskEstimate


def estimate_tasks(requirements: list[RequirementRecord]) -> list[TaskEstimate]:
    """
    Produces Low / Likely / High hour estimates per requirement.
    Built-in product configurations take significantly fewer hours than custom code.
    """
    tasks: list[TaskEstimate] = []
    idx = 1

    for r in requirements:
        if r.feasibility == "existing_configuration":
            tasks.append(
                TaskEstimate(
                    task_id=f"TSK-{idx:03d}",
                    req_id=r.req_id,
                    deliverable=r.title,
                    task_name=f"Configure built-in settings & QA for {r.title}",
                    low_hours=1.0,
                    likely_hours=1.5,
                    high_hours=2.5,
                    reasoning="Supported natively in Brilliant Directories Admin Settings (verified via Task 1 Knowledge Brain).",
                    assumptions="Standard theme/settings compatibility without conflicting custom overrides.",
                    dependencies="Admin dashboard access",
                )
            )
            idx += 1
        elif r.feasibility == "existing_with_limitation":
            tasks.extend(
                [
                    TaskEstimate(
                        task_id=f"TSK-{idx:03d}",
                        req_id=r.req_id,
                        deliverable=r.title,
                        task_name=f"Base configuration & webhook setup for {r.title}",
                        low_hours=2.0,
                        likely_hours=3.0,
                        high_hours=4.5,
                        reasoning="Core event/setting exists natively, saving custom plumbing.",
                        assumptions="Webhook endpoint or integration credentials available.",
                        dependencies="Task 1 verified feature boundary",
                    ),
                    TaskEstimate(
                        task_id=f"TSK-{idx+1:03d}",
                        req_id=r.req_id,
                        deliverable=r.title,
                        task_name=f"Custom extension / integration layer for {r.title}",
                        low_hours=4.0,
                        likely_hours=6.5,
                        high_hours=10.0,
                        reasoning="Bridges documented platform limitation via custom code or middleware.",
                        assumptions="Third-party API rate limits allow sync.",
                        dependencies="External API sandbox keys",
                    ),
                ]
            )
            idx += 2
        else:
            # custom_development or needs_clarification
            high_mult = 1.6 if r.feasibility == "custom_development" else 1.85
            tasks.extend(
                [
                    TaskEstimate(
                        task_id=f"TSK-{idx:03d}",
                        req_id=r.req_id,
                        deliverable=r.title,
                        task_name=f"Technical design & discovery for {r.title}",
                        low_hours=2.0,
                        likely_hours=3.0,
                        high_hours=round(3.0 * high_mult, 1),
                        reasoning="Clarifies edge cases and integration contracts before coding.",
                        assumptions="Client clarifies open questions during kickoff.",
                        dependencies="Client sign-off",
                    ),
                    TaskEstimate(
                        task_id=f"TSK-{idx+1:03d}",
                        req_id=r.req_id,
                        deliverable=r.title,
                        task_name=f"Custom implementation & QA for {r.title}",
                        low_hours=6.0,
                        likely_hours=10.0,
                        high_hours=round(10.0 * high_mult, 1),
                        reasoning="Full custom widget/backend/UI work with automated and UAT testing.",
                        assumptions="Staging environment mirrors production.",
                        dependencies="Technical design completion",
                    ),
                ]
            )
            idx += 2

    return tasks
