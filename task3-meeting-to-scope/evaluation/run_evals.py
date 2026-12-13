from __future__ import annotations

import asyncio
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx

from agents.estimation_agent import estimate_tasks
from agents.feasibility_agent import check_product_feasibility
from agents.transcript_analyst import analyze_transcript
from app.config import settings
from app.db import init_db
from app.knowledge_client import KBQueryResult
from app.llm import ScopeLLMClient
from app.main import app
from scope_diff.comparator import compare_against_baseline


class StubKBClient:
    """Deterministic stub replicating Task 1 API responses for offline standalone eval."""

    async def query(self, question: str, top_k: int = 2) -> KBQueryResult:
        q = question.lower()
        if "sidebar" in q or "logo" in q or "stripe" in q or "vat" in q or "coupon" in q or "sticky search" in q:
            return KBQueryResult(
                available=True,
                status="answered",
                answer="Supported via built-in Brilliant Directories settings.",
                sources=[{"title": "BD Guide", "url": "https://support.brilliantdirectories.com/guide"}],
            )
        if "abandoned cart sms" in q or "receipt emails" in q:
            return KBQueryResult(
                available=True,
                status="answered",
                answer="Outgoing webhooks exist natively, but multi-step SMS reminders are not built in natively and require Zapier.",
                sources=[{"title": "Email Templates & Webhooks", "url": "https://support.brilliantdirectories.com/webhooks"}],
            )
        return KBQueryResult(
            available=True,
            status="answered",
            answer="Not built in natively; requires custom integration or development.",
            sources=[{"title": "BD Limitations", "url": "https://support.brilliantdirectories.com/limitations"}],
        )


async def evaluate() -> None:
    await init_db()
    llm = ScopeLLMClient()
    stub_kb = StubKBClient()

    tx_a = (settings.transcripts_dir / "meeting_a_website_search.txt").read_text(encoding="utf-8")
    tx_b = (settings.transcripts_dir / "meeting_b_ecommerce_checkout.txt").read_text(encoding="utf-8")
    tx_c = (settings.transcripts_dir / "meeting_c_followup_change_request.txt").read_text(encoding="utf-8")

    cases = json.loads((Path(__file__).resolve().parent / "dataset.json").read_text(encoding="utf-8"))
    models = (
        [settings.claude_fast_model, settings.claude_smart_model]
        if llm.has_live_claude
        else ["local-multiagent-fallback"]
    )

    rows: list[dict[str, object]] = []
    summary: dict[str, dict[str, object]] = {}

    for model in models:
        override = None if model == "local-multiagent-fallback" else model
        t0 = time.perf_counter()
        reqs_a, _, _, m_a, ms_a, cost_a = await analyze_transcript(tx_a, llm, override)
        reqs_a, _ = await check_product_feasibility(reqs_a, stub_kb)  # type: ignore[arg-type]
        tasks_a = estimate_tasks(reqs_a)

        reqs_b, _, _, m_b, ms_b, cost_b = await analyze_transcript(tx_b, llm, override)
        reqs_b, _ = await check_product_feasibility(reqs_b, stub_kb)  # type: ignore[arg-type]

        reqs_c, _, _, m_c, ms_c, cost_c = await analyze_transcript(tx_c, llm, override)
        reqs_c, _ = await check_product_feasibility(reqs_c, stub_kb)  # type: ignore[arg-type]
        tasks_c = estimate_tasks(reqs_c)

        diff_ac = compare_against_baseline(1, 2, reqs_a, tasks_a, reqs_c, tasks_c)
        avg_ms = round((ms_a + ms_b + ms_c) / 3.0, 2)
        total_cost = round(cost_a + cost_b + cost_c, 6)

        passed = 0
        for case in cases:
            cid = case["case_id"]
            chk = case["check"]
            tgt = case["target"].lower()
            exp = case["expected"]
            actual: object = None
            ok = False

            if case["meeting"] in {"meeting_a", "meeting_b"}:
                pool = reqs_a if case["meeting"] == "meeting_a" else reqs_b
                match = next((r for r in pool if tgt in r.title.lower()), None)
                if chk == "req_present":
                    actual = match is not None
                    ok = actual == exp
                elif chk == "feasibility":
                    actual = match.feasibility if match else "missing"
                    ok = actual == exp
            elif case["meeting"] == "meeting_c_diff":
                dmatch = next((d for d in diff_ac.items if tgt in d.summary.lower()), None)
                actual = dmatch.change_type if dmatch else "missing"
                ok = actual == exp
            elif case["meeting"] == "approval_gate":
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://test",
                ) as client:
                    gen_res = await client.post(
                        "/api/scope/generate",
                        json={
                            "project_name": "Eval Gate",
                            "meeting_title": "Eval Meeting",
                            "transcript_text": tx_a,
                        },
                    )
                    gen = gen_res.json()
                    ex_res = await client.get(
                        f"/api/projects/{gen['project_id']}/versions/{gen['version_num']}/export"
                    )
                    actual = ex_res.status_code == 403
                    ok = actual == exp

            if ok:
                passed += 1
            rows.append(
                {
                    "task": "scope",
                    "case_id": cid,
                    "model": m_a,
                    "expected": exp,
                    "actual": actual,
                    "quality": 1.0 if ok else 0.0,
                    "latency_ms": avg_ms,
                    "cost": round(total_cost / len(cases), 6),
                    "passed": ok,
                    "failure_reason": "" if ok else f"expected={exp}, got={actual}",
                }
            )

        summary[model] = {
            "cases": len(cases),
            "passed": passed,
            "accuracy_pct": round((passed / len(cases)) * 100, 1),
            "avg_latency_ms": avg_ms,
            "total_cost_usd": total_cost,
        }

    csv_path = Path(__file__).resolve().parent / "results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    (Path(__file__).resolve().parent / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(evaluate())
