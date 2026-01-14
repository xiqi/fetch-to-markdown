from __future__ import annotations

import os
import re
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


UNWANTED_TAGS = {
    "script",
    "style",
    "noscript",
    "nav",
    "footer",
    "aside",
    "form",
    "button",
    "input",
    "select",
    "textarea",
}

UNWANTED_ROLES = {
    "navigation",
    "banner",
    "contentinfo",
    "search",
    "dialog",
    "alert",
    "alertdialog",
    "toolbar",
    "complementary",
}

UNWANTED_HINTS = re.compile(
    r"(feedback|survey|cookie|consent|subscribe|newsletter|share|"
    r"promo|advert|marketing|chat|help|support|intercom|zendesk)",
    re.IGNORECASE,
)
UNWANTED_TEXT = re.compile(r"^(send feedback|feedback)$", re.IGNORECASE)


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


def _remove_unwanted_elements(soup: BeautifulSoup) -> None:
    for tag in list(soup.find_all(UNWANTED_TAGS)):
        if hasattr(tag, "decompose"):
            tag.decompose()

    to_remove: list[object] = []
    for tag in soup.find_all(True):
        if not hasattr(tag, "get") or getattr(tag, "attrs", None) is None:
            continue
        role = (tag.get("role") or "").strip().lower()
        if role in UNWANTED_ROLES:
            to_remove.append(tag)
            continue
        attrs = [
            tag.get("id"),
            " ".join(tag.get("class", []) or []),
            tag.get("aria-label"),
            tag.get("data-testid"),
            tag.get("title"),
        ]
        for attr in attrs:
            if not attr:
                continue
            if UNWANTED_HINTS.search(str(attr)):
                to_remove.append(tag)
                break

    for tag in soup.find_all(True):
        if not hasattr(tag, "get_text") or getattr(tag, "attrs", None) is None:
            continue
        text = tag.get_text(" ", strip=True)
        if not text or len(text) > 80:
            continue
        if UNWANTED_TEXT.search(text) or UNWANTED_HINTS.search(text):
            to_remove.append(tag)

    for tag in to_remove:
        if hasattr(tag, "decompose") and getattr(tag, "attrs", None) is not None:
            tag.decompose()


def _rewrite_internal_links(
    html: str,
    base_url: str,
    current_url: str,
    out_dir: Path,
    current_path: Path,
    keep_query: bool,
) -> str:
    soup = BeautifulSoup(html, "html.parser")
    _remove_unwanted_elements(soup)

    for anchor in soup.find_all("a", href=True):
        if not hasattr(anchor, "get"):
            continue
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
