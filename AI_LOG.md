# AI Coding Log (`AI_LOG.md`)

**Tool Used:** Antigravity (Gemini 4 Hydrogen High) inside `d:\ASSESSMENT`.

## 5 Most Useful Prompts / Instructions

1. **Architecture & Clean API Boundary Prompt**
   *"Build Task 1 (Python FastAPI), Task 2 (strict TypeScript Node 22), and Task 3 (Python FastAPI) as three isolated folders where Tasks 2 and 3 consume Task 1 exclusively over HTTP (`POST /query`), never copying Task 1 code or touching its SQLite file."*
   - **Why it helped:** Enforced clean API contracts (`KnowledgeBrainClient` in TS, `Task1KnowledgeClient` in Python), typed schemas (Pydantic + Zod), and graceful degraded behavior when Task 1 is offline.

2. **Hybrid Retrieval + Screenshot Context Binding**
   *"Extract `<img>` tags with their surrounding heading/paragraph text, store Claude Vision UI descriptions in `article_images`, and combine float32 vector cosine similarity with SQLite FTS5 BM25 via Reciprocal Rank Fusion."*
   - **Why it helped:** Ensured screenshot-only UI facts (e.g., `280x80px`, `whsec_`, `enable_search_sidebar_filters`) are directly searchable and cited alongside article text.

3. **20-Consecutive-Approval Autonomy & Safety Lock**
   *"Track consecutive unchanged approvals per email category using normalized text comparison (`normalizeReplyText`), reset to 0 and revoke autonomy on any human edit, and keep `refund_cancellation`, `complaint`, and `quote_request` permanently safety-locked."*
   - **Why it helped:** Prevented accidental auto-sending of refunds or price quotes and ensured an "Approve" click after editing still counts as an edit.

4. **Follow-Up Scope Diff Against Approved Baseline**
   *"Store project versions with an explicit `approved_baseline_version` pointer, block unapproved proposal exports with HTTP 403, and diff Meeting C against the approved baseline rather than unapproved drafts."*
   - **Why it helped:** Caught `REMOVED`, `MODIFIED`, and `OUT_OF_SCOPE` items cleanly and prevented unapproved AI suggestions from becoming commitments.

5. **Real Evaluation Harness & Honest Failure Logging**
   *"Write 20+ runnable eval cases per task outputting `results.csv` and `summary.json`, run them end-to-end, and report actual measured results and failures honestly without inventing scores."*
   - **Why it helped:** Surfaced real bugs (Task 1 FTS `OR` false positives and Task 2 `follow_up` vs. `quote_request` rule ordering) that improved the system measurably.

---

## One Time We Rejected / Overrode an Approach & Why

**Rejected:** Using `aiosqlite` + eager top-level `anthropic` imports in Python Task 1 and Task 3, and unscaled FTS5 `OR` bonuses in `retrieval/search.py`.

**Why we rejected and replaced them:**
1. Under Python 3.13 on Windows, `aiosqlite` and top-level `anthropic` resource imports stalled test startup, and `search.py`'s flat `+0.25` FTS `OR` bonus allowed unrelated single-word matches (`"fee"` in `"SLA fee"`) to pass the `0.22` abstention threshold instead of escalating.
2. **Fix applied:** Replaced `aiosqlite` with a lightweight `asyncio.to_thread` wrapper over stdlib `sqlite3`, lazy-loaded `AsyncAnthropic` only when `ANTHROPIC_API_KEY` is set, and scaled FTS bonuses by lexical query coverage (`lex_cov`) in `retrieval/search.py`. Task 1 tests dropped from hanging to **1.33s (4/4 passing)**.
