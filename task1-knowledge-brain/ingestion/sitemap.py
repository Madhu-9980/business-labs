from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
import httpx


@dataclass(frozen=True)
class SitemapEntry:
    url: str
    lastmod: str = ""


def parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[SitemapEntry]]:
    """Return (child_sitemap_urls, article_entries) from a sitemap XML document."""
    root = ET.fromstring(xml_text.strip())
    tag = root.tag.lower()
    child_sitemaps: list[str] = []
    entries: list[SitemapEntry] = []
    seen_urls: set[str] = set()

    def local_name(el: ET.Element) -> str:
        return el.tag.split("}")[-1].lower()

    if tag.endswith("sitemapindex"):
        for sm in root:
            if local_name(sm) != "sitemap":
                continue
            for child in sm:
                if local_name(child) == "loc" and child.text:
                    loc = child.text.strip()
                    if loc not in seen_urls:
                        seen_urls.add(loc)
                        child_sitemaps.append(loc)
    else:
        for url_el in root:
            if local_name(url_el) != "url":
                continue
            loc = ""
            lastmod = ""
            for child in url_el:
                name = local_name(child)
                if name == "loc" and child.text:
                    loc = child.text.strip()
                elif name == "lastmod" and child.text:
                    lastmod = child.text.strip()
            if loc and loc.startswith(("http://", "https://")) and loc not in seen_urls:
                seen_urls.add(loc)
                entries.append(SitemapEntry(url=loc, lastmod=lastmod))

    return child_sitemaps, entries


async def fetch_sitemap_entries(sitemap_url: str, max_sitemaps: int = 10) -> list[SitemapEntry]:
    """Fetch a sitemap (and any nested sitemapindex children) politely."""
    all_entries: list[SitemapEntry] = []
    seen: set[str] = set()
    queue = [sitemap_url]
    fetched = 0

    headers = {"User-Agent": "AI-Tech-Consultant-KnowledgeBrain/1.0 (polite educational crawler)"}
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
        while queue and fetched < max_sitemaps:
            current = queue.pop(0)
            fetched += 1
            resp = await client.get(current)
            resp.raise_for_status()
            children, entries = parse_sitemap_xml(resp.text)
            for c in children:
                if c not in queue:
                    queue.append(c)
            for entry in entries:
                if entry.url not in seen:
                    seen.add(entry.url)
                    all_entries.append(entry)

    return all_entries
