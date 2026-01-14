from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from markdownify import markdownify as md

from fetch_to_markdown.urls import canonicalize_url, is_within_base, url_to_output_path

try:
    from readability import Document
except ImportError:  # pragma: no cover
    Document = None


def _extract_main_html(html: str) -> tuple[str, str | None]:
    if Document:
        doc = Document(html)
        summary = doc.summary(html_partial=True)
        title = doc.title()
        return summary, title

    soup = BeautifulSoup(html, "html.parser")
    title = None
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    body = soup.body or soup
    return str(body), title


def _collapse_blank_lines(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    blank_run = 0
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            out.append(line.rstrip())
            in_fence = not in_fence
            blank_run = 0
            continue
        if in_fence:
            out.append(line.rstrip())
            continue
        if stripped == "":
            blank_run += 1
            if blank_run <= 1:
                out.append("")
            continue
        blank_run = 0
        out.append(line.rstrip())
    return "\n".join(out).strip()


def _rewrite_internal_links(
    html: str,
    base_url: str,
    current_url: str,
    out_dir: Path,
    current_path: Path,
    keep_query: bool,
) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href") or ""
        if href.startswith("#"):
            continue
        absolute = urljoin(current_url, href)
        parsed = urlsplit(absolute)
        fragment = parsed.fragment
        normalized = canonicalize_url(absolute, keep_query=keep_query)
        if not normalized:
            continue
        if not is_within_base(normalized, base_url):
            continue
        target_path = url_to_output_path(normalized, out_dir)
        rel_href = os.path.relpath(target_path, start=current_path.parent)
        rel_href = Path(rel_href).as_posix()
        if fragment:
            rel_href = f"{rel_href}#{fragment}"
        anchor["href"] = rel_href

    return str(soup)


def html_to_markdown(
    html: str,
    base_url: str,
    current_url: str,
    out_dir: Path,
    current_path: Path,
    keep_query: bool,
    include_front_matter: bool,
    title_override: str | None,
) -> tuple[str, str | None]:
    main_html, readable_title = _extract_main_html(html)
    clean_html = _rewrite_internal_links(
        main_html,
        base_url=base_url,
        current_url=current_url,
        out_dir=out_dir,
        current_path=current_path,
        keep_query=keep_query,
    )
    markdown = md(
        clean_html,
        heading_style="ATX",
        bullets="-",
        strip=["script", "style", "noscript"],
    )
    markdown = _collapse_blank_lines(markdown)

    title = title_override or readable_title
    if title and not markdown.startswith("# "):
        markdown = f"# {title}\n\n{markdown}"

    if include_front_matter:
        timestamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        front_matter = ["---", f"source_url: {current_url}"]
        if title:
            front_matter.append(f"title: {title}")
        front_matter.append(f"crawled_at: {timestamp}")
        front_matter.append("---")
        if markdown:
            markdown = "\n".join(front_matter) + "\n\n" + markdown
        else:
            markdown = "\n".join(front_matter)

    return _collapse_blank_lines(markdown) + "\n", title
