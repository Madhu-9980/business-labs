from __future__ import annotations

import difflib
from app.models import RequirementRecord, ScopeDiffItem, ScopeDiffReport, TaskEstimate


def _best_match(title: str, candidates: list[RequirementRecord]) -> RequirementRecord | None:
    t_norm = title.lower().strip()
    for c in candidates:
        if c.title.lower().strip() == t_norm:
            return c
    best: RequirementRecord | None = None
    best_ratio = 0.0
    for c in candidates:
        ratio = difflib.SequenceMatcher(None, t_norm, c.title.lower().strip()).ratio()
        if ratio > best_ratio and ratio >= 0.58:
            best_ratio = ratio
            best = c
    return best


def compare_against_baseline(
    baseline_version: int,
    new_version: int,
    baseline_reqs: list[RequirementRecord],
    baseline_tasks: list[TaskEstimate],
    new_reqs: list[RequirementRecord],
    new_tasks: list[TaskEstimate],
) -> ScopeDiffReport:
    """
    Compares a follow-up meeting's requirements against the APPROVED baseline.
    Identifies ADDED, MODIFIED, REMOVED, UNCHANGED, and OUT_OF_SCOPE items.
    """
    base_hours_by_req: dict[str, float] = {}
    for t in baseline_tasks:
        base_hours_by_req[t.req_id] = base_hours_by_req.get(t.req_id, 0.0) + t.likely_hours

    new_hours_by_req: dict[str, float] = {}
    for t in new_tasks:
        new_hours_by_req[t.req_id] = new_hours_by_req.get(t.req_id, 0.0) + t.likely_hours

    items: list[ScopeDiffItem] = []
    matched_base_ids: set[str] = set()

    for nr in new_reqs:
        match = _best_match(nr.title, baseline_reqs)
        nr_hours = new_hours_by_req.get(nr.req_id, 0.0)
        if match is None:
            # Brand-new net addition after approved baseline -> flag OUT_OF_SCOPE if custom/integration or large
            is_oos = nr.feasibility != "existing_configuration" or "salesforce" in nr.title.lower() or "emergency" in nr.title.lower()
            items.append(
                ScopeDiffItem(
                    req_id=nr.req_id,
                    change_type="OUT_OF_SCOPE" if is_oos else "ADDED",
                    summary=f"New post-baseline request: {nr.title}",
                    previous_text="",
                    new_text=nr.description,
                    delta_likely_hours=round(nr_hours, 1),
                    needs_extra_quote=is_oos,
                )
            )
        else:
            matched_base_ids.add(match.req_id)
            prev_hours = base_hours_by_req.get(match.req_id, 0.0)
            sim = difflib.SequenceMatcher(
                None, match.description.lower(), nr.description.lower()
            ).ratio()
            if sim < 0.85:
                items.append(
                    ScopeDiffItem(
                        req_id=nr.req_id,
                        change_type="MODIFIED",
                        summary=f"Modified from baseline {match.req_id}: {nr.title}",
                        previous_text=match.description,
                        new_text=nr.description,
                        delta_likely_hours=round(nr_hours - prev_hours, 1),
                        needs_extra_quote=nr_hours > prev_hours,
                    )
                )
            else:
                items.append(
                    ScopeDiffItem(
                        req_id=nr.req_id,
                        change_type="UNCHANGED",
                        summary=f"Unchanged: {nr.title}",
                        previous_text=match.description,
                        new_text=nr.description,
                        delta_likely_hours=0.0,
                        needs_extra_quote=False,
                    )
                )

    for br in baseline_reqs:
        if br.req_id not in matched_base_ids:
            prev_hours = base_hours_by_req.get(br.req_id, 0.0)
            items.append(
                ScopeDiffItem(
                    req_id=br.req_id,
                    change_type="REMOVED",
                    summary=f"Removed from baseline: {br.title}",
                    previous_text=br.description,
                    new_text="",
                    delta_likely_hours=round(-prev_hours, 1),
                    needs_extra_quote=False,
                )
            )

    net_delta = round(sum(i.delta_likely_hours for i in items), 1)
    oos_cnt = sum(1 for i in items if i.change_type == "OUT_OF_SCOPE")
    added_cnt = sum(1 for i in items if i.change_type in {"ADDED", "OUT_OF_SCOPE"})
    mod_cnt = sum(1 for i in items if i.change_type == "MODIFIED")
    rem_cnt = sum(1 for i in items if i.change_type == "REMOVED")

    return ScopeDiffReport(
        baseline_version=baseline_version,
        new_version=new_version,
        items=items,
        net_delta_likely_hours=net_delta,
        out_of_scope_count=oos_cnt,
        summary=(
            f"Compared v{new_version} vs approved baseline v{baseline_version}: "
            f"{added_cnt} added ({oos_cnt} out-of-scope), {mod_cnt} modified, {rem_cnt} removed; "
            f"net effort change {net_delta:+.1f} likely hours."
        ),
    )
