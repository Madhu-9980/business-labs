from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin
from bs4 import BeautifulSoup, Tag


@dataclass
class ParsedImage:
    image_url: str
    alt_text: str
    surrounding_text: str


@dataclass
class ParsedSection:
    heading: str
    body: str
    images: list[ParsedImage] = field(default_factory=list)


@dataclass
class ParsedArticle:
    url: str
    title: str
    category: str
    folder: str
    raw_text: str
    content_hash: str
    sections: list[ParsedSection] = field(default_factory=list)
    images: list[ParsedImage] = field(default_factory=list)


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_table_markdown(table: Tag) -> str:
    rows_out: list[str] = []
    headers: list[str] = []
    for idx, tr in enumerate(table.find_all("tr")):
        cells = [_clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        if not cells:
            continue
        if idx == 0 and tr.find_all("th"):
            headers = cells
            rows_out.append(" | ".join(headers))
            rows_out.append(" | ".join("---" for _ in headers))
        else:
            if headers and len(cells) == len(headers):
                rows_out.append(" | ".join(f"{h}: {v}" for h, v in zip(headers, cells)))
            else:
                rows_out.append(" | ".join(cells))
    return "\n".join(rows_out)


def parse_article_html(url: str, html: str) -> ParsedArticle:
    soup = BeautifulSoup(html, "lxml")

    # Strip boilerplate elements
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
        tag.decompose()

    # Extract breadcrumbs if present (Brilliant Directories Freshdesk style)
    category = ""
    folder = ""
    crumbs = [
        _clean_text(a.get_text(" ", strip=True))
        for a in soup.select(".breadcrumb a, .breadcrumbs a, nav[aria-label='breadcrumb'] a")
    ]
    crumbs = [c for c in crumbs if c and c.lower() not in {"home", "solution home", "solutions"}]
    if len(crumbs) >= 1:
        category = crumbs[0]
    if len(crumbs) >= 2:
        folder = crumbs[1]

    title_el = soup.select_one("h1.heading, h1.article-title, article h1, h1")
    title = _clean_text(title_el.get_text(" ", strip=True)) if title_el else (
        _clean_text(soup.title.get_text(" ", strip=True)) if soup.title else url
    )

    body_root = (
        soup.select_one("article.article-body, .article-body, #article-body, main, article")
        or soup.body
        or soup
    )

    sections: list[ParsedSection] = []
    current_heading = "Overview"
    current_lines: list[str] = []
    current_images: list[ParsedImage] = []
    all_images: list[ParsedImage] = []

    def flush_section() -> None:
        nonlocal current_lines, current_images
        text = "\n".join(line for line in current_lines if line.strip()).strip()
        if text or current_images:
            sections.append(
                ParsedSection(
                    heading=current_heading,
                    body=text,
                    images=list(current_images),
                )
            )
        current_lines = []
        current_images = []

    for el in body_root.descendants:
        if not isinstance(el, Tag):
            continue
        name = el.name.lower()
        if name in {"h1", "h2", "h3", "h4"}:
            heading_text = _clean_text(el.get_text(" ", strip=True))
            if heading_text and heading_text != title:
                flush_section()
                current_heading = heading_text
        elif name == "p":
            txt = _clean_text(el.get_text(" ", strip=True))
            if txt:
                current_lines.append(txt)
        elif name in {"ul", "ol"}:
            # Only direct list items to avoid duplication
            items = [
                _clean_text(li.get_text(" ", strip=True))
                for li in el.find_all("li", recursive=False)
            ]
            for i, item in enumerate(items, 1):
                if item:
                    prefix = f"{i}." if name == "ol" else "-"
                    current_lines.append(f"{prefix} {item}")
        elif name == "table":
            tbl = _extract_table_markdown(el)
            if tbl:
                current_lines.append(tbl)
        elif name == "img":
            src = (el.get("src") or el.get("data-src") or "").strip()
            if src and not src.startswith("data:image/svg"):
                full_url = urljoin(url, src)
                alt = _clean_text(str(el.get("alt") or ""))
                surrounding = " ".join(current_lines[-2:]) if current_lines else title
                img_obj = ParsedImage(
                    image_url=full_url,
                    alt_text=alt,
                    surrounding_text=f"{current_heading}: {surrounding}"[:400],
                )
                current_images.append(img_obj)
                all_images.append(img_obj)

    flush_section()

    if not sections:
        fallback_text = _clean_text(body_root.get_text(" ", strip=True))
        sections.append(ParsedSection(heading="Overview", body=fallback_text, images=all_images))

    raw_text = "\n\n".join(
        f"## {s.heading}\n{s.body}" for s in sections if s.body
    ).strip()
    content_hash = hashlib.sha256(f"{title}\n{raw_text}".encode("utf-8")).hexdigest()

    return ParsedArticle(
        url=url,
        title=title,
        category=category,
        folder=folder,
        raw_text=raw_text,
        content_hash=content_hash,
        sections=sections,
        images=all_images,
    )
