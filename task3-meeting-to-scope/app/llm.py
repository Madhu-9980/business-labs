from __future__ import annotations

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
class AgentLLMResult:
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


def parse_json_payload(raw: str) -> Any:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
    if fence:
        cleaned = fence.group(1)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                return None
        return None


class ScopeLLMClient:
    def __init__(self) -> None:
        self.gemini_key = settings.gemini_api_key
        if settings.anthropic_api_key:
            from anthropic import AsyncAnthropic

            self._client: AsyncAnthropic | None = AsyncAnthropic(
                api_key=settings.anthropic_api_key, timeout=30.0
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
        user_prompt: str,
        max_tokens: int = 1600,
    ) -> AgentLLMResult:
        import httpx

        t0 = time.perf_counter()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.gemini_key}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": max_tokens},
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        cands = data.get("candidates") or []
        text = "\n".join(
            p["text"]
            for p in (cands[0].get("content", {}).get("parts") or [])
            if "text" in p
        ).strip() if cands else ""
        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount", 0))
        out_tok = int(usage.get("candidatesTokenCount", 0))
        return AgentLLMResult(
            text=text,
            model_used=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=calculate_cost(model, in_tok, out_tok),
            latency_ms=latency_ms,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=6), reraise=True)
    async def call(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1600,
    ) -> AgentLLMResult:
        if self._client is not None and not model.startswith("gemini"):
            t0 = time.perf_counter()
            resp = await self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                temperature=0.1,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            in_tok = int(getattr(resp.usage, "input_tokens", 0))
            out_tok = int(getattr(resp.usage, "output_tokens", 0))
            return AgentLLMResult(
                text=text,
                model_used=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=calculate_cost(model, in_tok, out_tok),
                latency_ms=latency_ms,
            )
        if self.has_live_gemini:
            g_model = model if model.startswith("gemini") else settings.gemini_smart_model
            return await self._call_gemini(g_model, system_prompt, user_prompt, max_tokens)
        raise RuntimeError("No live LLM API key configured")
