from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Pattern

from fetch_to_markdown.fetchers import AutoFetcher, FetchResult
from fetch_to_markdown.markdown import html_to_markdown
from fetch_to_markdown.robots import RobotsCache
from fetch_to_markdown.urls import (
    canonicalize_url,
    is_within_base,
    site_root_dir,
    url_to_output_path,
)

logger = logging.getLogger(__name__)


@dataclass
class CrawlConfig:
    base_url: str
    out_dir: Path
    data_dir: Path
    max_pages: int | None
    max_depth: int | None
    concurrency: int
    delay: float
    timeout: float
    retries: int
    keep_query: bool
    include_patterns: list[Pattern[str]]
    exclude_patterns: list[Pattern[str]]
    user_agent: str
    respect_robots: bool
    save_html: bool
    skip_existing: bool
    include_front_matter: bool
    build_index: bool


@dataclass
class CrawlResult:
    processed: int
    saved: int
    skipped: int
    errors: list[dict]


def _matches_patterns(url: str, patterns: list[Pattern[str]]) -> bool:
    return any(pattern.search(url) for pattern in patterns)


def _should_include(
    url: str,
    base_url: str,
    include_patterns: list[Pattern[str]],
    exclude_patterns: list[Pattern[str]],
    robots: RobotsCache | None,
) -> bool:
    if not is_within_base(url, base_url):
        return False
    if include_patterns and not _matches_patterns(url, include_patterns):
        return False
    if exclude_patterns and _matches_patterns(url, exclude_patterns):
        return False
    if robots and not robots.allowed(url):
        return False
    return True


async def _fetch_with_retries(fetcher, url: str, retries: int) -> FetchResult | None:
    for attempt in range(retries + 1):
        try:
            return await fetcher.fetch(url)
        except Exception as exc:
            if attempt >= retries:
                raise
            wait = 1 + attempt
            logger.debug("Fetch failed (%s). Retrying in %ss", exc, wait)
            await asyncio.sleep(wait)
    return None


def _write_index(out_dir: Path, entries: list[tuple[str, str]]) -> None:
    if not entries:
        return
    lines = ["# Crawl Index", ""]
    for rel_path, title in sorted(entries, key=lambda item: item[0]):
        lines.append(f"- [{title}]({rel_path})")
    (out_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def crawl(config: CrawlConfig) -> CrawlResult:
    base_out_dir = config.out_dir
    base_out_dir.mkdir(parents=True, exist_ok=True)
    base_data_dir = config.data_dir
    base_data_dir.mkdir(parents=True, exist_ok=True)

    out_dir = site_root_dir(config.base_url, base_out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir = site_root_dir(config.base_url, base_data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = data_dir / "raw"
    if config.save_html:
        raw_dir.mkdir(parents=True, exist_ok=True)

    robots = RobotsCache(config.base_url, config.user_agent, config.timeout) if config.respect_robots else None

    queue: asyncio.Queue[tuple[str, int]] = asyncio.Queue()
    seen: set[str] = set()
    errors: list[dict] = []
    index_entries: list[tuple[str, str]] = []
    processed = 0
    saved = 0
    skipped = 0
    lock = asyncio.Lock()

    base_url = canonicalize_url(config.base_url, config.keep_query)
    if not base_url:
        raise ValueError(f"Invalid base URL: {config.base_url}")

    seen.add(base_url)
    queue.put_nowait((base_url, 0))

    fetcher_cm = AutoFetcher(timeout=config.timeout, user_agent=config.user_agent)

    async with fetcher_cm as fetcher:
        async def worker() -> None:
            nonlocal processed, saved, skipped
            while True:
                try:
                    url, depth = await queue.get()
                except asyncio.CancelledError:
                    return

                try:
                    async with lock:
                        if config.max_pages is not None and processed >= config.max_pages:
                            skipped += 1
                            continue
                        processed += 1

                    if config.delay:
                        await asyncio.sleep(config.delay)

                    result = await _fetch_with_retries(fetcher, url, config.retries)
                    if not result:
                        async with lock:
                            skipped += 1
                        continue

                    final_url = canonicalize_url(result.final_url, config.keep_query) or url
                    if not _should_include(
                        final_url,
                        base_url,
                        config.include_patterns,
                        config.exclude_patterns,
                        robots,
                    ):
                        async with lock:
                            skipped += 1
                        continue

                    out_path = url_to_output_path(final_url, out_dir)
                    title_override = result.title
                    markdown, title = html_to_markdown(
                        result.html,
                        base_url=base_url,
                        current_url=final_url,
                        out_dir=out_dir,
                        current_path=out_path,
                        keep_query=config.keep_query,
                        include_front_matter=config.include_front_matter,
                        title_override=title_override,
                    )
                    if not config.skip_existing or not out_path.exists():
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_text(markdown, encoding="utf-8")
                        async with lock:
                            saved += 1
                    else:
                        async with lock:
                            skipped += 1

                    if config.save_html:
                        raw_path = raw_dir / out_path.relative_to(out_dir)
                        raw_path = raw_path.with_suffix(".html")
                        raw_path.parent.mkdir(parents=True, exist_ok=True)
                        raw_path.write_text(result.html, encoding="utf-8")

                    if config.build_index:
                        rel_path = out_path.relative_to(out_dir).as_posix()
                        async with lock:
                            index_entries.append((rel_path, title or rel_path))

                    if config.max_depth is None or depth < config.max_depth:
                        for link in result.links:
                            normalized = canonicalize_url(link, config.keep_query)
                            if not normalized:
                                continue
                            if not _should_include(
                                normalized,
                                base_url,
                                config.include_patterns,
                                config.exclude_patterns,
                                robots,
                            ):
                                continue
                            async with lock:
                                if normalized in seen:
                                    continue
                                if config.max_pages is not None and len(seen) >= config.max_pages:
                                    continue
                                seen.add(normalized)
                            queue.put_nowait((normalized, depth + 1))

                except Exception as exc:
                    async with lock:
                        errors.append({"url": url, "error": str(exc)})
                    logger.debug("Error crawling %s: %s", url, exc)
                finally:
                    queue.task_done()

        workers = [asyncio.create_task(worker()) for _ in range(config.concurrency)]
        await queue.join()
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)

    if errors:
        errors_path = data_dir / "errors.json"
        errors_path.write_text(json.dumps(errors, indent=2), encoding="utf-8")

    if config.build_index:
        _write_index(out_dir, index_entries)

    return CrawlResult(processed=processed, saved=saved, skipped=skipped, errors=errors)
