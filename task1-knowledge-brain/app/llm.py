from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import MODEL_PRICING, settings

if TYPE_CHECKING:
    from anthropic import AsyncAnthropic


@dataclass
class LLMResult:
    text: str
    model_used: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float


def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pricing = MODEL_PRICING.get(model)
    if not pricing:
        return 0.0
    return round(
        (input_tokens / 1_000_000) * pricing.input_per_million
        + (output_tokens / 1_000_000) * pricing.output_per_million,
        6,
    )


def parse_json_object(raw: str) -> dict[str, Any] | None:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if brace:
            cleaned = brace.group(1)
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


class KnowledgeLLMClient:
    def __init__(self) -> None:
        self.api_key = settings.anthropic_api_key
        self.gemini_key = settings.gemini_api_key
        if self.api_key:
            from anthropic import AsyncAnthropic

            self._client: AsyncAnthropic | None = AsyncAnthropic(
                api_key=self.api_key, timeout=settings.request_timeout_seconds
            )
        else:
            self._client = None

    @property
    def has_live_claude(self) -> bool:
        return self._client is not None

    @property
    def has_live_gemini(self) -> bool:
        return bool(self.gemini_key)

    @property
    def has_live_llm(self) -> bool:
        return self.has_live_claude or self.has_live_gemini

    @property
    def active_provider(self) -> str:
        if self.has_live_claude:
            return "claude"
        if self.has_live_gemini:
            return "gemini"
        return "local"

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=6), reraise=True)
    async def _call_gemini(
        self,
        model: str,
        system_prompt: str,
        parts: list[dict[str, Any]],
        max_tokens: int = 900,
    ) -> LLMResult:
        import httpx

        t0 = time.perf_counter()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.gemini_key}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": max_tokens},
        }
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        cands = data.get("candidates") or []
        text_parts = []
        if cands:
            for p in (cands[0].get("content", {}).get("parts") or []):
                if "text" in p:
                    text_parts.append(p["text"])
        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount", 0))
        out_tok = int(usage.get("candidatesTokenCount", 0))
        return LLMResult(
            text="\n".join(text_parts).strip(),
            model_used=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=calculate_cost(model, in_tok, out_tok),
            latency_ms=latency_ms,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=6), reraise=True)
    async def _call_anthropic(
        self,
        model: str,
        system_prompt: str,
        user_content: list[dict[str, Any]] | str,
        max_tokens: int = 900,
    ) -> LLMResult:
        assert self._client is not None
        t0 = time.perf_counter()
        resp = await self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=0.1,
            system=system_prompt,
            messages=[{"role": "user", "content": user_content}],
        )
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        text_parts = [b.text for b in resp.content if getattr(b, "type", "") == "text"]
        text = "\n".join(text_parts).strip()
        in_tok = int(getattr(resp.usage, "input_tokens", 0))
        out_tok = int(getattr(resp.usage, "output_tokens", 0))
        return LLMResult(
            text=text,
            model_used=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=calculate_cost(model, in_tok, out_tok),
            latency_ms=latency_ms,
        )

    async def generate_grounded_answer(
        self,
        question: str,
        evidence_blocks: list[dict[str, Any]],
        system_prompt: str,
        model_override: str | None = None,
    ) -> LLMResult:
        is_simple = len(evidence_blocks) <= 2 and len(question) < 90
        if self.has_live_llm:
            context_str = "\n\n".join(
                f"--- SOURCE [{i+1}] ---\n"
                f"Title: {b['title']}\n"
                f"URL: {b['url']}\n"
                f"Section: {b['section_heading']}\n"
                f"Relevance: {b['relevance']:.3f}\n"
                f"Content:\n{b['content']}\n"
                + (
                    "Screenshots:\n"
                    + "\n".join(
                        f"  [SCREENSHOT] {img['image_url']} -> {img['vision_description']}"
                        for img in b.get("images", [])
                        if img.get("vision_description")
                    )
                    if b.get("images")
                    else ""
                )
                for i, b in enumerate(evidence_blocks)
            )
            user_msg = (
                f"USER QUESTION: {question}\n\n"
                f"RETRIEVED CONTEXT:\n{context_str}\n\n"
                "Respond with the JSON schema specified in the system instructions."
            )
            if self._client is not None and not (model_override or "").startswith("gemini"):
                chosen_model = model_override or (
                    settings.claude_fast_model if is_simple else settings.claude_smart_model
                )
                return await self._call_anthropic(chosen_model, system_prompt, user_msg, max_tokens=1000)
            if self.has_live_gemini:
                chosen_model = (
                    model_override
                    if (model_override or "").startswith("gemini")
                    else (settings.gemini_fast_model if is_simple else settings.gemini_smart_model)
                )
                return await self._call_gemini(
                    chosen_model, system_prompt, [{"text": user_msg}], max_tokens=1000
                )

        # Deterministic local extractive fallback (when ANTHROPIC_API_KEY is not configured)
        t0 = time.perf_counter()
        if not evidence_blocks or evidence_blocks[0]["relevance"] < settings.abstention_threshold:
            payload = {
                "answer": (
                    "I do not have enough verified evidence in the Knowledge Brain to answer this "
                    "question reliably. I have created an escalation task for a human expert."
                ),
                "status": "needs_human",
                "confidence": round(evidence_blocks[0]["relevance"], 3) if evidence_blocks else 0.0,
                "cited_urls": [],
                "missing_info": "No high-confidence matching article or screenshot found.",
            }
        else:
            q_terms = {
                w
                for w in re.findall(r"[a-z0-9]{3,}", question.lower())
                if w not in {"how", "what", "where", "when", "does", "with", "from", "this", "that", "your", "have"}
            }
            best_lines: list[str] = []
            cited_urls: list[str] = []
            for blk in evidence_blocks[:3]:
                if blk["url"] not in cited_urls:
                    cited_urls.append(blk["url"])
                sentences = re.split(r"(?<=[.!?])\s+|\n+", blk["content"])
                scored_sents = []
                for s in sentences:
                    s_clean = s.strip()
                    if len(s_clean) < 18:
                        continue
                    s_lower = s_clean.lower()
                    overlap = sum(1 for t in q_terms if t in s_lower)
                    scored_sents.append((overlap, s_clean))
                scored_sents.sort(key=lambda x: x[0], reverse=True)
                for _, s_clean in scored_sents[:2]:
                    if s_clean not in best_lines:
                        best_lines.append(s_clean)
                for img in blk.get("images", []):
                    desc = img.get("vision_description", "").strip()
                    if desc and any(t in desc.lower() for t in q_terms):
                        best_lines.append(f"Screenshot detail ({blk['title']}): {desc}")

            answer_text = " ".join(best_lines[:4]) if best_lines else evidence_blocks[0]["content"][:380]
            top_rel = float(evidence_blocks[0]["relevance"])
            payload = {
                "answer": answer_text,
                "status": "answered",
                "confidence": round(min(0.95, max(0.35, top_rel)), 3),
                "cited_urls": cited_urls,
                "missing_info": None,
            }

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return LLMResult(
            text=json.dumps(payload),
            model_used="local-extractive-fallback",
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            latency_ms=latency_ms,
        )

    async def describe_image(
        self,
        image_bytes: bytes | None,
        media_type: str,
        image_url: str,
        alt_text: str,
        surrounding_text: str,
        system_prompt: str,
    ) -> LLMResult:
        prompt_txt = (
            f"Article context near this image: {surrounding_text[:500]}\n"
            f"Alt text: {alt_text}\n"
            "Describe all visible UI menus, settings, buttons, and labels."
        )
        if self._client is not None and image_bytes:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            content: list[dict[str, Any]] = [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": media_type, "data": b64},
                },
                {"type": "text", "text": prompt_txt},
            ]
            return await self._call_anthropic(
                settings.claude_vision_model, system_prompt, content, max_tokens=450
            )
        if self.has_live_gemini and image_bytes:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            parts: list[dict[str, Any]] = [
                {"inline_data": {"mime_type": media_type, "data": b64}},
                {"text": prompt_txt},
            ]
            return await self._call_gemini(
                settings.gemini_smart_model, system_prompt, parts, max_tokens=450
            )

        # Deterministic metadata fallback when offline or image binary unavailable
        t0 = time.perf_counter()
        parts = []
        if alt_text:
            parts.append(f"Alt label: {alt_text}")
        if surrounding_text:
            parts.append(f"Context: {surrounding_text[:220]}")
        parts.append(f"Image source: {image_url}")
        return LLMResult(
            text=" | ".join(parts),
            model_used="local-extractive-fallback",
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            latency_ms=round((time.perf_counter() - t0) * 1000, 2),
        )
