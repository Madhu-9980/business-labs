# System Design — AI Tech Consultant

## 1. The Business Problem

Agency software work that used to sell for \$2,000 now sells for roughly \$200 because coding tools make implementation fast. What still bottlenecks a small software or SaaS consulting team is everything around the code: knowing every setting and screenshot in the product, answering customer emails fast without making unauthorized promises, and turning messy client calls into accurate scopes without missing scope creep.

Instead of building three disconnected bots that each duplicate product documentation, we built **one shared Knowledge Brain API** (Task 1) consumed over HTTP by two specialized operational tools: **The Inbox Agent** (Task 2) and **Meeting to Scope** (Task 3). Any software business can swap in its own sitemap, inbox, and meeting transcripts without rewriting the downstream agents.

---

## 2. Architecture & Clean Handoffs

Tasks 2 and 3 never import Task 1's Python modules or read Task 1's SQLite file. Every knowledge lookup flows over HTTP (`POST /query`, `GET /health`, `POST /escalations`) with request IDs, timeouts, retries, and explicit unavailable states.

```mermaid
flowchart LR
    U1["Screen 1: Knowledge Chat (8001)"] --> T1["Task 1: Knowledge Brain (Python / FastAPI)"]
    U2["Screen 2: Inbox Review (8002)"] --> T2["Task 2: Inbox Agent (Strict TypeScript / Node 22)"]
    U3["Screen 3: Scope Builder (8003)"] --> T3["Task 3: Meeting to Scope (Python / FastAPI)"]

    T2 -->|"HTTP POST /query (client.ts)"| T1
    T3 -->|"HTTP POST /query (knowledge_client.py)"| T1

    T1 --> S1["SQLite + FTS5 + Float32 Vectors + Vision Index"]
    T1 --> EX["Human Expert Escalation Loop"]
    EX -->|"Resolved Answer Re-indexed"| S1

    T2 --> S2["node:sqlite + 20/20 Autonomy + Prompt Versions"]
    T3 --> S3["SQLite + Approved Baseline + Scope Diff"]
```

### Why Each Component Has Its Role

- **Task 1 (`task1-knowledge-brain/`):**
  - `ingestion/sitemap.py` + `ingestion/crawler.py`: Polite rate-limited crawler (`CRAWL_CONCURRENCY=2`, `0.5s` delay, exponential backoff retries, per-URL checkpointing in `ingestion_manifest`). Deactivates removed articles in `articles`, `chunks`, `chunks_fts`, and `article_images` so deleted docs stop appearing in answers.
  - `ingestion/parser.py` + `multimodal/vision.py`: Extracts headings, lists, markdown-normalized tables, and `<img>` elements bound to surrounding paragraph context. Claude Vision extracts UI labels, settings keys, and button names from screenshots so screenshot-only answers are searchable.
  - `retrieval/search.py`: Hybrid retrieval combining cosine similarity over float32 vectors (`retrieval/embeddings.py`), SQLite FTS5 BM25 keyword search, Reciprocal Rank Fusion (RRF), and verified `expert_knowledge` records.
  - `app/main.py`: Enforces abstention when top relevance falls below `ABSTENTION_THRESHOLD` (`0.22`) and auto-creates an escalation (`ESC-*`) for human experts.

- **Task 2 (`task2-inbox-agent/`):**
  - `src/email/classifier.ts`: Runs prompt-injection pattern checks (`detectPromptInjection`) and classifies emails into 7 categories (`how_to`, `troubleshooting`, `project_request`, `refund_cancellation`, `complaint`, `quote_request`, `follow_up`).
  - `src/knowledge-client/client.ts`: Calls Task 1 over HTTP with 6s timeout and 2 retries. If Task 1 is unreachable, `src/drafting/drafter.ts` explicitly flags `missingEvidence` and refuses to fabricate product steps.
  - `src/feedback/learning.ts`: Normalizes draft vs. final sent text (`normalizeReplyText`) rather than trusting an "Approve" click. Increments `consecutive_unchanged` only on exact normalized match; resets to `0` and revokes `auto_send_enabled` on any edit or rejection. Safety-locks `refund_cancellation`, `complaint`, and `quote_request` so they always require human review even at 20/20.

- **Task 3 (`task3-meeting-to-scope/`):**
  - `agents/transcript_analyst.py`: Splits long transcripts into overlapping chunks (`split_transcript_chunks`), preserving `[HH:MM:SS]` timestamps and speaker names, separating explicit client quotes from inferred details.
  - `agents/feasibility_agent.py`: Queries Task 1 API per requirement to classify `existing_configuration` vs. `existing_with_limitation` vs. `custom_development` vs. `needs_clarification`.
  - `agents/scope_agent.py`, `estimation_agent.py`, `proposal_agent.py`: Produce deliverables with testable acceptance criteria, Low/Likely/High hour estimates (showing much lower hours when a built-in BD setting exists), and configurable-rate proposals.
  - `scope_diff/comparator.py` + `app/main.py`: Compares follow-up transcripts strictly against the **human-approved baseline** (`approved_baseline_version`), flagging `ADDED`, `MODIFIED`, `REMOVED`, `UNCHANGED`, and `OUT_OF_SCOPE` items, and blocks unapproved exports with HTTP `403`.

---

## 3. Features Chosen vs. Features Dropped

### Chosen (High Business Value)
1. **Embedded SQLite + FTS5 + Float32 Vector Blobs** instead of external Postgres/Pinecone: Zero external services makes `python run_all.py` reliable on any machine while still supporting transactional updates and vector/chunk deletions when articles change.
2. **Deterministic Local Fallbacks Across All 3 Tasks**: Allows full verification of schemas, API contracts, UI workflows, 20/20 autonomy tracking, and scope diffing without blocking on API keys, while switching seamlessly to Claude when `ANTHROPIC_API_KEY` is set.
3. **Safety-Locked High-Risk Email Categories**: Refund, complaint, and quote emails remain human-gated permanently even after 20 consecutive approvals, preventing costly financial or reputational mistakes.
4. **Approved-Baseline Scope Diffing**: Prevents unapproved AI drafts from quietly turning into client commitments during follow-up meetings.

### Dropped (Explicitly Deferred)
1. **Live Gmail/IMAP Webhook Polling**: Replaced with a realistic 55-email JSON queue + custom email composer so reviewers can test all 7 categories and the 20/20 streak deterministically without OAuth setup.
2. **Audio-to-Text Whisper Pipeline**: Replaced with timestamped speaker-labeled text transcripts (`meeting_a`, `meeting_b`, `meeting_c`) so the multi-agent scoping, feasibility, and diff logic can be audited directly.
3. **Multi-Tenant Auth & RBAC**: Deferred to next phase; current APIs focus on clean single-agency operation and audit logging.

---

## 4. Model Routing Choices

Claude sits at the center of all three tasks, with task-complexity routing:
- **Fast / Low-Cost (`claude-haiku-4-5-20251001`, \$0.80/M in, \$4.00/M out)**: Used for Task 1 simple single-chunk lookups, Task 2 email classification (`classifier.ts`), and routine `how_to` draft replies.
- **Smart / Complex (`claude-sonnet-4-5-20250929`, \$3.00/M in, \$15.00/M out)**: Used for Task 1 multi-source synthesis & multimodal screenshot inspection (`vision.py`), Task 2 high-risk/complaint/project drafts, and Task 3 long-transcript requirement extraction.

---

## 5. What Breaks & What We Would Build Next

- **What breaks right now**:
  1. In offline fallback mode (`local-extractive-fallback`), keyword overlap can defeat abstention on out-of-domain queries that share a generic word (e.g., `"Wi-Fi password"` hitting `"password resets"` in `KB-021`). Live Claude semantic verification resolves this.
  2. Live crawling of `support.brilliantdirectories.com` requires outbound network access; when offline or rate-limited, Task 1 falls back to its 9-article Brilliant Directories seed snapshot (`ingestion/seed_data.py`).
  3. Live 2-model Claude evaluation (`Haiku` vs. `Sonnet`) requires setting `ANTHROPIC_API_KEY` in `.env` (not present in this build environment).
- **What we would build next**:
  1. Run nightly live sitemap diffs against all 400+ Brilliant Directories pages with Playwright fallback for JS-rendered screenshots.
  2. Connect real Gmail/HelpScout webhooks (Task 2) and Deepgram/Zoom transcript ingestion (Task 3).
  3. Add automated regression gating before promoting new Task 2 prompt versions (`v1.x`) from human feedback lessons.
