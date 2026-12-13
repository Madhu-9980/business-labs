# AI Tech Consultant

One connected system for software and service agencies to answer product questions, draft grounded customer email replies, and turn client meeting transcripts into scopes, estimates, and proposals.

## What It Does

1. **Task 1 — Knowledge Brain (`task1-knowledge-brain/`, Python/FastAPI, port `8001`)**
   Crawls the Brilliant Directories Solution Center sitemap politely, indexes article text and UI screenshot descriptions into SQLite (hybrid vector + FTS5 BM25 search), answers questions with citations, and routes unknown questions to human experts whose answers flow back into memory.
2. **Task 2 — Inbox Agent (`task2-inbox-agent/`, strict TypeScript/Node 22, port `8002`)**
   Classifies incoming emails across 7 categories, calls Task 1's HTTP API for product facts, generates Zod-validated drafts with safety locks, learns from human edits via versioned prompts, and tracks the 20-consecutive-unchanged-approval autonomy rule.
3. **Task 3 — Meeting to Scope (`task3-meeting-to-scope/`, Python/FastAPI, port `8003`)**
   Splits long meeting transcripts into speaker-tagged chunks, checks built-in product feasibility via Task 1's API, generates a Scope of Work, Low/Likely/High task estimates, and client proposal, and diffs follow-up meetings against the approved baseline.

## Prerequisites

- **Python 3.11+** (tested on Python 3.13.1)
- **Node.js 22+** (uses built-in `node:sqlite`, tested on Node v22.14.0)
- Optional: `ANTHROPIC_API_KEY` in `.env` for live Claude routing (`claude-haiku-4-5-20251001` + `claude-sonnet-4-5-20250929`). Without a key, all 3 services run in deterministic local-fallback mode so every workflow, API, UI screen, and test suite works out of the box.

## Setup (One-Time)

```powershell
copy .env.example .env
pip install -r requirements.txt
cd task2-inbox-agent
npm install
cd ..
```

## Run the Whole Project (One Command, One URL)

```powershell
python run_all.py
```

Open **http://127.0.0.1:8000** in your browser. All three workspaces (**Knowledge Base**, **Customer Inbox**, and **Scope & Proposals**) are integrated into this single unified web application via [gateway.py](file:///d:/ASSESSMENT/portal/gateway.py).

## Run Tests & Evaluations

```powershell
cd task1-knowledge-brain; pytest -v tests/test_task1.py; python evaluation/run_evals.py; cd ..
cd task2-inbox-agent; npm run build; npm test; npm run eval; cd ..
cd task3-meeting-to-scope; pytest -v tests/test_task3.py; python evaluation/run_evals.py; cd ..
```
