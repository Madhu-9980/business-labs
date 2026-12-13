from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path
import httpx

from app.config import settings
from app.llm import KnowledgeLLMClient
from app.prompts import DEFAULT_PROMPTS


async def fetch_image_bytes(image_url: str) -> tuple[bytes | None, str]:
    """Politely fetch an image up to 4MB and return (bytes, media_type)."""
    headers = {"User-Agent": "AI-Tech-Consultant-KnowledgeBrain/1.0"}
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(image_url)
            if resp.status_code != 200:
                return None, "image/png"
            ctype = resp.headers.get("content-type", "image/png").split(";")[0].strip().lower()
            if ctype not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                guessed, _ = mimetypes.guess_type(image_url)
                ctype = guessed or "image/png"
            data = resp.content
            if len(data) > 4 * 1024 * 1024:
                return None, ctype
            # Cache locally so UI can inspect or serve it
            ext = ".png" if "png" in ctype else ".jpg"
            fname = hashlib.sha256(image_url.encode("utf-8")).hexdigest()[:16] + ext
            local_file = settings.images_dir / fname
            local_file.write_bytes(data)
            return data, ctype
    except Exception:
        return None, "image/png"


async def analyze_article_image(
    llm: KnowledgeLLMClient,
    image_url: str,
    alt_text: str,
    surrounding_text: str,
    preset_description: str = "",
) -> tuple[str, str]:
    """Return (vision_description, local_path) for an article screenshot."""
    if preset_description and not llm.has_live_llm:
        return preset_description, ""

    vision_prompt = next(
        (p.template for p in DEFAULT_PROMPTS if p.name == "vision_screenshot"),
        "Describe all visible UI controls and text in this screenshot.",
    )
    img_bytes, media_type = await fetch_image_bytes(image_url)
    local_path = ""
    if img_bytes:
        ext = ".png" if "png" in media_type else ".jpg"
        local_path = str(
            settings.images_dir / (hashlib.sha256(image_url.encode("utf-8")).hexdigest()[:16] + ext)
        )

    if img_bytes and llm.has_live_llm:
        result = await llm.describe_image(
            image_bytes=img_bytes,
            media_type=media_type,
            image_url=image_url,
            alt_text=alt_text,
            surrounding_text=surrounding_text,
            system_prompt=vision_prompt,
        )
        return result.text, local_path

    if preset_description:
        return preset_description, local_path

    result = await llm.describe_image(
        image_bytes=None,
        media_type=media_type,
        image_url=image_url,
        alt_text=alt_text,
        surrounding_text=surrounding_text,
        system_prompt=vision_prompt,
    )
    return result.text, local_path
