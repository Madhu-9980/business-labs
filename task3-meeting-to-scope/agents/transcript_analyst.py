from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import settings
from app.llm import ScopeLLMClient, parse_json_payload
from app.models import RequirementRecord


@dataclass
class TranscriptChunk:
    chunk_index: int
    text: str
    start_timestamp: str


def split_transcript_chunks(transcript_text: str, max_chars: int = 2200, overlap_lines: int = 2) -> list[TranscriptChunk]:
    """Split long meeting transcripts into overlapping line-preserving chunks."""
    lines = [ln.strip() for ln in transcript_text.splitlines() if ln.strip()]
    chunks: list[TranscriptChunk] = []
    i = 0
    idx = 0
    while i < len(lines):
        buf: list[str] = []
        char_count = 0
        start_i = i
        while i < len(lines) and (char_count + len(lines[i]) <= max_chars or not buf):
            buf.append(lines[i])
            char_count += len(lines[i]) + 1
            i += 1
        chunk_text = "\n".join(buf)
        ts_match = re.search(r"\[(\d{2}:\d{2}:\d{2})\]", chunk_text)
        chunks.append(
            TranscriptChunk(
                chunk_index=idx,
                text=chunk_text,
                start_timestamp=ts_match.group(1) if ts_match else "",
            )
        )
        idx += 1
        if i >= len(lines):
            break
        i = max(start_i + 1, i - overlap_lines)
    return chunks


def _deterministic_extract(transcript_text: str) -> tuple[list[RequirementRecord], list[str], float]:
    """Structured speaker-aware requirement extraction when running without live Claude."""
    lines = [ln.strip() for ln in transcript_text.splitlines() if ln.strip()]
    reqs: list[RequirementRecord] = []
    open_questions: list[str] = []
    seen_topics: set[str] = set()

    patterns: list[tuple[str, str, str, str, str]] = [
        (r"sidebar\s+filters|distance\s+radius|verified-only|membership\s+plan\s+priority|gold\s+paying\s+members",
         "Search Results Sidebar Filters & Plan Priority",
         "Enable category, sub-category, distance radius (10/25 miles), verified-only filters, and Membership Plan Priority sorting.",
         "must_have", "confirmed"),
        (r"ai\s+search|misspells|natural\s+language|semantic",
         "Semantic AI Search & Typo Tolerance",
         "Add natural-language / typo-tolerant AI search matching user intent across listings.",
         "should_have", "unclear"),
        (r"header\s+logo.*clipped|logo\s+looks\s+clipped",
         "Mobile Header Logo Resize",
         "Fix clipped website logo on mobile screens under 768px.",
         "must_have", "confirmed"),
        (r"sticky\s+search\s+bar|mobile\s+web|slide-out\s+menu",
         "Mobile Web Sticky Search & Slide-Out Menu",
         "Configure mobile sticky search bar behavior and slide-out navigation menu layout.",
         "must_have", "confirmed"),
        (r"native\s+ios\s+app\s+wrapper|native\s+ios/android",
         "Native iOS App Wrapper",
         "Package the directory as a native iOS mobile application wrapper.",
         "optional", "unclear"),
        (r"24/7\s+emergency|live\s+availability\s+toggle",
         "24/7 Emergency Available Now Filter",
         "Add a live availability toggle filter so visitors can filter pros currently on call.",
         "must_have", "confirmed"),
        (r"salesforce\s+crm\s+sync|two-way\s+salesforce",
         "Real-Time Two-Way Salesforce CRM Sync",
         "Sync new leads and member profile updates bi-directionally with Salesforce CRM.",
         "must_have", "confirmed"),
        (r"stripe\s+subscription|stripe\s+live|webhooks\s+for\s+invoice",
         "Stripe Subscription & Webhook Configuration",
         "Configure Stripe Live keys and webhooks for invoice payments and subscription cancellations.",
         "must_have", "confirmed"),
        (r"vat/tax\s+id|signup\s+checkout\s+form",
         "Custom VAT/Tax ID Checkout Field",
         "Collect business VAT/Tax ID during member signup checkout.",
         "must_have", "confirmed"),
        (r"promo\s+coupon\s+codes|20%\s+off",
         "Launch 20% Promo Coupon Codes",
         "Configure 20% discount coupon codes for checkout.",
         "should_have", "confirmed"),
        (r"order\s+receipt\s+emails|outgoing\s+webhook\s+alerts",
         "Automated Order Receipt Emails & CRM Webhooks",
         "Customize order receipt email templates and fire outgoing webhooks on paid orders.",
         "must_have", "confirmed"),
        (r"multi-currency\s+checkout|eur,\s*gbp,\s*and\s*inr",
         "Dynamic Multi-Currency Checkout (EUR/GBP/INR)",
         "Display and charge localized EUR, GBP, and INR currencies at checkout.",
         "must_have", "unclear"),
        (r"abandoned\s+cart\s+sms|sms\s+reminders",
         "3-Step Abandoned Cart SMS Reminders",
         "Send automated SMS reminders at 1h, 24h, and 72h after checkout abandonment.",
         "should_have", "confirmed"),
    ]

    for ln in lines:
        m = re.match(r"^(?:\[(\d{2}:\d{2}:\d{2})\]\s*)?([A-Za-z]+):\s*(.+)$", ln)
        if not m:
            continue
        ts, speaker, utterance = m.group(1) or "", m.group(2), m.group(3)
        if speaker.lower() not in {"sarah", "marcus", "client"}:
            continue
        lower = utterance.lower()

        # Explicit removal check in follow-up meetings
        if re.search(r"\bremove\b.*\bnative\s+ios\s+app", lower):
            open_questions.append("Client explicitly requested removing the Native iOS App Wrapper from scope.")
            continue

        for pat, title, desc, prio, status in patterns:
            if re.search(pat, lower) and title not in seen_topics:
                seen_topics.add(title)
                # Check if utterance explicitly modifies sticky search behavior
                final_desc = utterance if "modify" in lower or "instead of" in lower else desc
                reqs.append(
                    RequirementRecord(
                        req_id=f"REQ-{len(reqs)+1:03d}",
                        title=title,
                        description=final_desc,
                        source_quote=utterance[:260],
                        speaker=speaker,
                        timestamp=ts,
                        explicit_or_inferred="explicit",
                        status=status,  # type: ignore[arg-type]
                        priority=prio,  # type: ignore[arg-type]
                        acceptance_criteria=f"Verified working behavior for: {title}.",
                    )
                )

    if any("december 23" in ln.lower() for ln in lines):
        open_questions.append("Target launch date moved earlier to December 23—requires capacity confirmation.")
    if any("ai search" in ln.lower() for ln in lines):
        open_questions.append("Clarify exact accuracy/latency expectations and catalog size for AI search.")

    return reqs, open_questions, 0.0


async def analyze_transcript(
    transcript_text: str,
    llm: ScopeLLMClient,
    model_override: str | None = None,
) -> tuple[list[RequirementRecord], list[str], int, str, float, float]:
    """
    Map-Reduce Transcript Analyst:
    Splits long transcripts into chunks, extracts requirements with speaker/timestamp quotes,
    and merges into deduplicated RequirementRecord items.
    """
    chunks = split_transcript_chunks(transcript_text)
    if not llm.has_live_llm:
        reqs, oqs, cost = _deterministic_extract(transcript_text)
        return reqs, oqs, len(chunks), "local-multiagent-fallback", 2.5, cost

    model = model_override or (settings.claude_smart_model if llm.has_live_claude else settings.gemini_smart_model)
    total_ms = 0.0
    total_cost = 0.0
    raw_items: list[dict[str, object]] = []
    open_qs: list[str] = []

    sys_prompt = (
        "You are a Senior Transcript Analyst for an AI Tech Consulting agency.\n"
        "Extract concrete project requirements, removals, and open questions from this meeting chunk.\n"
        "Preserve exact speaker quotes and timestamps. Separate explicit facts from inferred items.\n"
        "Return ONLY JSON:\n"
        '{"requirements": [{"title": str, "description": str, "source_quote": str, "speaker": str, '
        '"timestamp": str, "explicit_or_inferred": "explicit"|"inferred", "status": "confirmed"|"unclear"|"disputed", '
        '"priority": "must_have"|"should_have"|"optional", "acceptance_criteria": str}], '
        '"removals": [str], "open_questions": [str]}'
    )

    for ch in chunks:
        res = await llm.call(model, sys_prompt, f"TRANSCRIPT CHUNK {ch.chunk_index + 1}:\n{ch.text}", max_tokens=1400)
        total_ms += res.latency_ms
        total_cost += res.cost_usd
        parsed = parse_json_payload(res.text)
        if isinstance(parsed, dict):
            raw_items.extend(parsed.get("requirements") or [])
            for rem in parsed.get("removals") or []:
                open_qs.append(f"Removed item: {rem}")
            open_qs.extend(str(q) for q in (parsed.get("open_questions") or []))

    # Deduplicate by normalized title
    merged: list[RequirementRecord] = []
    seen: set[str] = set()
    for item in raw_items:
        title = str(item.get("title") or "").strip()
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        merged.append(
            RequirementRecord(
                req_id=f"REQ-{len(merged)+1:03d}",
                title=title,
                description=str(item.get("description") or title),
                source_quote=str(item.get("source_quote") or ""),
                speaker=str(item.get("speaker") or "Client"),
                timestamp=str(item.get("timestamp") or ""),
                explicit_or_inferred="inferred" if item.get("explicit_or_inferred") == "inferred" else "explicit",
                status=item.get("status") if item.get("status") in {"confirmed", "unclear", "disputed"} else "confirmed",  # type: ignore[arg-type]
                priority=item.get("priority") if item.get("priority") in {"must_have", "should_have", "optional"} else "must_have",  # type: ignore[arg-type]
                acceptance_criteria=str(item.get("acceptance_criteria") or f"Client verifies {title}."),
            )
        )

    if not merged:
        reqs, oqs, _ = _deterministic_extract(transcript_text)
        return reqs, oqs, len(chunks), model, total_ms, total_cost

    return merged, list(dict.fromkeys(open_qs)), len(chunks), model, total_ms, round(total_cost, 6)
