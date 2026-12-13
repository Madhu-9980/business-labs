from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents.transcript_analyst import split_transcript_chunks
from app import config as cfg_mod
from app.main import app


def test_long_transcript_chunking_preserves_speakers() -> None:
    lines = "\n".join(f"[00:00:{i:02d}] Sarah: Requirement line {i}" for i in range(60))
    chunks = split_transcript_chunks(lines, max_chars=400, overlap_lines=2)
    assert len(chunks) >= 3
    assert chunks[0].start_timestamp == "00:00:00"


def test_scope_generation_followup_diff_and_approval_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cfg_mod.settings, "db_path", tmp_path / "scope_test.db")
    tx_a = (cfg_mod.settings.transcripts_dir / "meeting_a_website_search.txt").read_text(encoding="utf-8")
    tx_c = (cfg_mod.settings.transcripts_dir / "meeting_c_followup_change_request.txt").read_text(encoding="utf-8")

    with TestClient(app) as client:
        # 1. Generate v1 from Meeting A
        r1 = client.post(
            "/api/scope/generate",
            json={
                "project_name": "LocalHomePros",
                "meeting_title": "Meeting A",
                "transcript_text": tx_a,
                "hourly_rate": 100,
                "currency": "USD",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        pid = d1["project_id"]
        assert len(d1["artifact"]["requirements"]) >= 4
        assert len(d1["artifact"]["tasks"]) >= 4

        # 2. Unapproved export MUST be blocked (403)
        ex_blocked = client.get(f"/api/projects/{pid}/versions/1/export")
        assert ex_blocked.status_code == 403

        # 3. Approve baseline v1
        ap = client.post(
            f"/api/projects/{pid}/versions/1/approve",
            json={"reviewer": "Lead Consultant", "notes": "Baseline approved"},
        )
        assert ap.status_code == 200
        assert ap.json()["approved_baseline_version"] == 1

        # 4. Approved export succeeds
        ex_ok = client.get(f"/api/projects/{pid}/versions/1/export")
        assert ex_ok.status_code == 200

        # 5. Follow-up Meeting C produces diff against approved baseline v1
        r2 = client.post(
            "/api/scope/generate",
            json={
                "project_id": pid,
                "project_name": "LocalHomePros",
                "meeting_title": "Meeting C Follow-Up",
                "transcript_text": tx_c,
                "hourly_rate": 100,
                "currency": "USD",
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        diff = d2["diff"]
        assert diff is not None
        change_types = {item["change_type"] for item in diff["items"]}
        assert "REMOVED" in change_types
        assert "OUT_OF_SCOPE" in change_types
