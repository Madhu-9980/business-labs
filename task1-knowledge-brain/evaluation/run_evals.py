from __future__ import annotations

import asyncio
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import init_db
from app.llm import KnowledgeLLMClient
from app.models import QueryRequest
from app.main import query_knowledge
from ingestion.crawler import ensure_seed_data_loaded


async def evaluate() -> None:
    await init_db()
    llm = KnowledgeLLMClient()
    await ensure_seed_data_loaded(llm)

    dataset_path = Path(__file__).resolve().parent / "dataset.json"
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))

    if llm.has_live_claude:
        models = [settings.claude_fast_model, settings.claude_smart_model]
    else:
        models = ["local-extractive-fallback"]

    rows: list[dict[str, object]] = []
    summary: dict[str, dict[str, object]] = {}

    for model in models:
        passed = 0
        total_ms = 0.0
        total_cost = 0.0
        for case in cases:
            t0 = time.perf_counter()
            req = QueryRequest(
                question=case["question"],
                top_k=4,
                include_images=True,
                model_override=None if model == "local-extractive-fallback" else model,
                caller="eval",
            )
            resp = await query_knowledge(req)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

            status_ok = resp.status == case["expected_status"]
            ans_lower = resp.answer.lower()
            kw_hits = sum(1 for kw in case["expected_keywords"] if kw.lower() in ans_lower)
            kw_ok = (
                True
                if not case["expected_keywords"]
                else kw_hits >= max(1, len(case["expected_keywords"]) // 2)
            )
            url_frag = case["expected_url_fragment"]
            cite_ok = True if not url_frag else any(url_frag in s.url for s in resp.sources)
            case_passed = status_ok and kw_ok and cite_ok

            if case_passed:
                passed += 1
            total_ms += elapsed_ms
            total_cost += resp.cost_usd

            reason = ""
            if not case_passed:
                reason = f"status_ok={status_ok} (got {resp.status}), kw_ok={kw_ok} ({kw_hits}/{len(case['expected_keywords'])}), cite_ok={cite_ok}"

            rows.append(
                {
                    "task": "knowledge",
                    "case_id": case["case_id"],
                    "category": case["category"],
                    "model": resp.model_used,
                    "expected": case["expected_status"],
                    "actual": resp.status,
                    "quality": 1.0 if case_passed else 0.0,
                    "latency_ms": elapsed_ms,
                    "cost": resp.cost_usd,
                    "passed": case_passed,
                    "failure_reason": reason,
                }
            )

        summary[model] = {
            "cases": len(cases),
            "passed": passed,
            "accuracy_pct": round((passed / len(cases)) * 100, 1),
            "avg_latency_ms": round(total_ms / len(cases), 2),
            "total_cost_usd": round(total_cost, 6),
        }

    csv_path = Path(__file__).resolve().parent / "results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    sum_path = Path(__file__).resolve().parent / "summary.json"
    sum_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(evaluate())
