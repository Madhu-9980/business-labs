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
    "claude-3-5-haiku-20241022": ModelPricing(0.80, 4.00),
    "claude-3-5-sonnet-20241022": ModelPricing(3.00, 15.00),
    "gemini-2.5-flash-lite": ModelPricing(0.0, 0.0),
    "gemini-2.5-flash": ModelPricing(0.0, 0.0),
    "local-extractive-fallback": ModelPricing(0.0, 0.0),
}


@dataclass
class Settings:
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "").strip()
    claude_fast_model: str = os.getenv("CLAUDE_FAST_MODEL", "claude-haiku-4-5-20251001")
    claude_smart_model: str = os.getenv("CLAUDE_SMART_MODEL", "claude-sonnet-4-5-20250929")
    claude_vision_model: str = os.getenv("CLAUDE_VISION_MODEL", "claude-sonnet-4-5-20250929")
    gemini_fast_model: str = os.getenv("GEMINI_FAST_MODEL", "gemini-2.5-flash-lite")
    gemini_smart_model: str = os.getenv("GEMINI_SMART_MODEL", "gemini-2.5-flash")
    port: int = int(os.getenv("TASK1_PORT", "8001"))
    db_path: Path = BASE_DIR / "data" / "knowledge_brain.db"
    images_dir: Path = BASE_DIR / "data" / "images"
    sitemap_url: str = os.getenv(
        "BD_SITEMAP_URL",
        "https://support.brilliantdirectories.com/support/sitemap.xml",
    )
    crawl_concurrency: int = int(os.getenv("CRAWL_CONCURRENCY", "2"))
    crawl_delay_seconds: float = float(os.getenv("CRAWL_DELAY_SECONDS", "0.5"))
    daily_sync_hours: float = float(os.getenv("DAILY_SYNC_HOURS", "24"))
    abstention_threshold: float = float(os.getenv("ABSTENTION_THRESHOLD", "0.22"))
    request_timeout_seconds: float = 25.0


settings = Settings()
settings.db_path.parent.mkdir(parents=True, exist_ok=True)
settings.images_dir.mkdir(parents=True, exist_ok=True)
