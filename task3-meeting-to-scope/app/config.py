from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent

load_dotenv(ROOT_DIR / ".env")
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class ModelPricing:
    input_per_million: float
    output_per_million: float


MODEL_PRICING: dict[str, ModelPricing] = {
    "claude-haiku-4-5-20251001": ModelPricing(0.80, 4.00),
    "claude-sonnet-4-5-20250929": ModelPricing(3.00, 15.00),
    "gemini-2.5-flash-lite": ModelPricing(0.0, 0.0),
    "gemini-2.5-flash": ModelPricing(0.0, 0.0),
    "local-multiagent-fallback": ModelPricing(0.0, 0.0),
}


@dataclass
class Settings:
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    claude_fast_model: str = os.getenv("CLAUDE_FAST_MODEL", "claude-haiku-4-5-20251001")
    claude_smart_model: str = os.getenv("CLAUDE_SMART_MODEL", "claude-sonnet-4-5-20250929")
    gemini_fast_model: str = os.getenv("GEMINI_FAST_MODEL", "gemini-2.5-flash-lite")
    gemini_smart_model: str = os.getenv("GEMINI_SMART_MODEL", "gemini-2.5-flash")
    knowledge_brain_url: str = os.getenv("KNOWLEDGE_BRAIN_URL", "http://127.0.0.1:8001")
    port: int = int(os.getenv("TASK3_PORT", "8003"))
    db_path: Path = BASE_DIR / "data" / "meeting_scope.db"
    transcripts_dir: Path = BASE_DIR / "transcripts"
    default_hourly_rate: float = float(os.getenv("HOURLY_RATE", "85"))
    default_currency: str = os.getenv("CURRENCY", "USD")


settings = Settings()
settings.db_path.parent.mkdir(parents=True, exist_ok=True)
