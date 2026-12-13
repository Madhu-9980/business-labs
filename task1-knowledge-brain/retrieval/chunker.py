from __future__ import annotations

from dataclasses import dataclass
from ingestion.parser import ParsedArticle


@dataclass
class TextChunk:
    chunk_index: int
    section_heading: str
    content: str
    image_urls: list[str]


def chunk_article(
    article: ParsedArticle,
    image_descriptions: dict[str, str],
    max_chars: int = 900,
    overlap_chars: int = 120,
) -> list[TextChunk]:
    """Heading-aware chunker that preserves tables and binds screenshot descriptions to their section."""
    chunks: list[TextChunk] = []
    idx = 0

    for section in article.sections:
        img_lines: list[str] = []
        img_urls: list[str] = []
        for img in section.images:
            img_urls.append(img.image_url)
            desc = image_descriptions.get(img.image_url, "").strip()
            if desc:
                img_lines.append(f"[SCREENSHOT: {img.alt_text or 'UI Screenshot'}] {desc}")

        full_body = section.body.strip()
        if img_lines:
            full_body = (full_body + "\n" + "\n".join(img_lines)).strip()
        if not full_body:
            continue

        if len(full_body) <= max_chars:
            chunks.append(
                TextChunk(
                    chunk_index=idx,
                    section_heading=section.heading,
                    content=full_body,
                    image_urls=img_urls,
                )
            )
            idx += 1
            continue

        # Split large sections cleanly on paragraph/newline boundaries with overlap
        start = 0
        while start < len(full_body):
            end = min(len(full_body), start + max_chars)
            if end < len(full_body):
                split_pos = full_body.rfind("\n", start + max_chars // 2, end)
                if split_pos == -1:
                    split_pos = full_body.rfind(". ", start + max_chars // 2, end)
                if split_pos != -1:
                    end = split_pos + 1
            piece = full_body[start:end].strip()
            if piece:
                chunks.append(
                    TextChunk(
                        chunk_index=idx,
                        section_heading=section.heading,
                        content=piece,
                        image_urls=img_urls,
                    )
                )
                idx += 1
            if end >= len(full_body):
                break
            start = max(end - overlap_chars, start + 1)

    return chunks
