from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.main import app
from ingestion.crawler import run_ingestion_job
from ingestion.parser import parse_article_html
from ingestion.sitemap import SitemapEntry, parse_sitemap_xml
from app.llm import KnowledgeLLMClient


def test_sitemap_parser_extracts_unique_urls() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://support.brilliantdirectories.com/a1</loc><lastmod>2026-12-01</lastmod></url>
      <url><loc>https://support.brilliantdirectories.com/a1</loc><lastmod>2026-12-01</lastmod></url>
      <url><loc>https://support.brilliantdirectories.com/a2</loc><lastmod>2026-12-02</lastmod></url>
    </urlset>"""
    children, entries = parse_sitemap_xml(xml)
    assert children == []
    assert len(entries) == 2
    assert entries[0].url.endswith("/a1")


def test_html_parser_preserves_headings_tables_and_images() -> None:
    html = """
    <html><body>
      <nav>Site Nav Ignore Me</nav>
      <h1>Custom Guide</h1>
      <article class="article-body">
        <h2>Step One</h2>
        <p>Open Finance settings.</p>
        <img src="/img/panel.png" alt="Finance Panel" />
        <table><tr><th>Key</th><th>Val</th></tr><tr><td>Mode</td><td>Live</td></tr></table>
      </article>
    </body></html>
    """
    parsed = parse_article_html("https://example.com/guide", html)
    assert parsed.title == "Custom Guide"
    assert len(parsed.images) == 1
    assert parsed.images[0].image_url == "https://example.com/img/panel.png"
    assert "Key: Mode | Val: Live" in parsed.raw_text


@pytest.mark.asyncio
async def test_incremental_ingestion_update_and_removal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config as cfg_mod
    from app.db import init_db
    monkeypatch.setattr(cfg_mod.settings, "db_path", tmp_path / "inc_test.db")
    await init_db()
    llm = KnowledgeLLMClient()
    url1 = "https://example.com/test-doc-1"
    url2 = "https://example.com/test-doc-2"

    r1 = await run_ingestion_job(
        llm=llm,
        incremental=True,
        simulated_entries=[
            (SitemapEntry(url1, "2026-12-01"), "<html><body><h1>Doc One</h1><article class='article-body'><p>Alpha feature toggle.</p></article></body></html>"),
            (SitemapEntry(url2, "2026-12-01"), "<html><body><h1>Doc Two</h1><article class='article-body'><p>Beta secret setting.</p></article></body></html>"),
        ],
    )
    assert r1.added >= 2

    # Second run removes url2 and leaves url1 unchanged
    r2 = await run_ingestion_job(
        llm=llm,
        incremental=True,
        simulated_entries=[
            (SitemapEntry(url1, "2026-12-01"), "<html><body><h1>Doc One</h1><article class='article-body'><p>Alpha feature toggle.</p></article></body></html>"),
        ],
    )
    assert r2.removed >= 1
    assert r2.unchanged >= 1


def test_api_query_screenshot_and_escalation_feedback_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config as cfg_mod
    monkeypatch.setattr(cfg_mod.settings, "db_path", tmp_path / "api_test.db")
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["articles_indexed"] >= 9

        # Screenshot-aware query
        q1 = client.post(
            "/query",
            json={"question": "What webhook field prefix appears in the Stripe Payment Settings screenshot?"},
        )
        assert q1.status_code == 200
        body1 = q1.json()
        assert body1["status"] == "answered"
        assert len(body1["sources"]) >= 1
        assert len(body1["images"]) >= 1

        # Unsupported query triggers escalation
        q2 = client.post(
            "/query",
            json={"question": "What is the exact quantum encryption SLA fee for Mars colonies?"},
        )
        assert q2.status_code == 200
        body2 = q2.json()
        assert body2["needs_human"] is True
        esc_id = body2["escalation_id"]
        assert esc_id is not None

        # Human expert resolves escalation and feeds back into memory
        res = client.post(
            f"/escalations/{esc_id}/resolve",
            json={
                "expert_name": "Alex Senior",
                "answer": "Mars colony quantum encryption SLA is custom quoted at $450/month.",
                "approve_for_retrieval": True,
            },
        )
        assert res.status_code == 200
        assert res.json()["indexed_for_retrieval"] is True

        # Prompt version rollback works
        rb = client.post("/prompts/rollback", json={"prompt_name": "rag_answer", "version": "v1.0"})
        assert rb.status_code == 200
        client.post("/prompts/rollback", json={"prompt_name": "rag_answer", "version": "v1.1"})
