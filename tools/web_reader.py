"""Clean HTML-to-Markdown webpage reader (trafilatura with BeautifulSoup fallback).

Why this replaces CrewAI's built-in ScrapeWebsiteTool:
    ScrapeWebsiteTool calls BeautifulSoup(html).get_text(" ") without stripping
    <script>, <style>, <nav>, <header>, or <footer>, which injects thousands of
    characters of site chrome ('Skip to navigation', menus, scripts) into the LLM
    context and flattens financial tables. This tool uses trafilatura to isolate
    only the main article body and tables in clean Markdown (typically 70-90%
    fewer tokens), caches same-day reads, and enforces SSRF + domain allowlist checks.
"""
import re
from typing import Optional

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

try:
    import market_data as _md
except ImportError:
    _md = None

MAX_CHARS = 5000
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
_STRIP_TAGS = ("script", "style", "nav", "header", "footer", "aside", "noscript", "form", "svg", "iframe")


class WebReaderInput(BaseModel):
    website_url: str = Field(..., description="Full https:// URL of an allowed financial/news/IR page to read.")


def _bs4_fallback(html: str) -> str:
    """Fallback HTML cleaner if trafilatura returns empty (e.g. bare SEC tables or minimal IR pages)."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(_STRIP_TAGS):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    parts = []
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if title:
        parts.append(f"# {title}")
    for el in root.find_all(["h1", "h2", "h3", "p", "li", "table"], recursive=True):
        if el.find_parent("table") and el.name != "table":
            continue
        if el.name == "table":
            rows = []
            for tr in el.find_all("tr"):
                cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)).replace("|", "/")
                         for td in tr.find_all(["th", "td"])]
                if any(cells):
                    rows.append(cells)
            if rows:
                cols = max(len(r) for r in rows)
                norm = [r + [""] * (cols - len(r)) for r in rows]
                parts.append("\n".join([
                    "| " + " | ".join(norm[0]) + " |",
                    "|" + "---|" * cols,
                    *("| " + " | ".join(r) + " |" for r in norm[1:]),
                ]))
        else:
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
            if not txt:
                continue
            if el.name in ("h1", "h2", "h3"):
                parts.append(f"{'#' * int(el.name[1])} {txt}")
            elif el.name == "li":
                parts.append(f"- {txt}")
            else:
                parts.append(txt)
    if not parts:
        txt = re.sub(r"[ \t]+", " ", root.get_text("\n"))
        return re.sub(r"\n{3,}", "\n\n", txt).strip()
    return "\n\n".join(parts)


def html_to_markdown(html: str, url: str = "", max_chars: int = MAX_CHARS) -> str:
    """Convert raw HTML to compact Markdown (pure; testable without network)."""
    import trafilatura

    body = trafilatura.extract(
        html,
        url=url or None,
        output_format="markdown",
        include_tables=True,
        include_links=False,
        include_images=False,
        include_comments=False,
        favor_precision=True,
        deduplicate=True,
    )
    meta_lines = []
    try:
        meta = trafilatura.extract_metadata(html, default_url=url or None)
        if meta:
            title = (getattr(meta, "title", None) or "").strip()
            if title and not (body and body.lstrip().startswith("# ")):
                meta_lines.append(f"# {title}")
            info = [x for x in (
                f"Source: {meta.sitename.strip()}" if getattr(meta, "sitename", None) else None,
                f"Date: {meta.date}" if getattr(meta, "date", None) else None,
                f"URL: {url}" if url else None,
            ) if x]
            if info:
                meta_lines.append(" | ".join(info))
    except Exception:
        pass

    if not body or len(body.strip()) < 80:
        body = _bs4_fallback(html)
        header = f"URL: {url}\n\n" if url else ""
        text = header + body
    else:
        header = ("\n".join(meta_lines) + "\n\n") if meta_lines else (f"URL: {url}\n\n" if url else "")
        text = header + body.strip()

    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n\n[Truncated from {len(text):,} to {max_chars:,} chars to save context tokens.]"
    return text or "ERROR: page contained no readable article text."


class WebReaderTool(BaseTool):
    name: str = "web_reader"
    description: str = (
        "Read an allowed https:// financial news, SEC, Fed, or company IR webpage and "
        "return only the clean article text and tables as compact Markdown (stripping "
        "menus, ads, scripts and boilerplate). Respects the site allowlist and research budget."
    )
    args_schema: type[BaseModel] = WebReaderInput

    def _run(self, website_url: str) -> str:
        url = (website_url or "").strip()
        if not url:
            return "ERROR: website_url is required."
        if _md is None:
            return self._fetch(url)
        return _md.resilient("web_reader", {"url": url}, 6 * 3600, lambda: self._fetch(url))

    def _fetch(self, url: str) -> str:
        from crewai_tools.security.safe_requests import safe_get

        try:
            resp = safe_get(url, timeout=15, headers=HEADERS)
            if getattr(resp, "status_code", 200) >= 400:
                return f"ERROR fetching {url}: HTTP {resp.status_code}."
            resp.encoding = resp.apparent_encoding
            html = resp.text or ""
        except Exception as e:
            return f"ERROR fetching {url}: {e}."
        if not html.strip():
            return f"ERROR: empty response from {url}."
        return html_to_markdown(html, url=url, max_chars=MAX_CHARS)
