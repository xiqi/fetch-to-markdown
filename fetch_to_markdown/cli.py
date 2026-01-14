from __future__ import annotations

import argparse
import asyncio
import logging
import re
from pathlib import Path

from fetch_to_markdown.crawl import CrawlConfig, crawl
from fetch_to_markdown.urls import ensure_scheme, site_root_dir


def _compile_patterns(values: list[str]) -> list[re.Pattern[str]]:
    patterns: list[re.Pattern[str]] = []
    for value in values:
        patterns.append(re.compile(value))
    return patterns


def _configure_logging(verbose: bool, quiet: bool) -> None:
    if verbose:
        level = logging.DEBUG
    elif quiet:
        level = logging.WARNING
    else:
        level = logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crawl a website and export pages to structured Markdown.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("url", help="Base URL to crawl (scope is this path and below)")
    parser.add_argument("--out", default="output", help="Output directory for Markdown")
    parser.add_argument("--data-dir", default="data", help="Directory for raw HTML and errors")
    parser.add_argument("--max-pages", type=int, default=500, help="Maximum pages to crawl (0 = unlimited)")
    parser.add_argument("--max-depth", type=int, default=5, help="Maximum crawl depth (0 = unlimited)")
    parser.add_argument("--concurrency", type=int, default=4, help="Concurrent fetch workers")
    parser.add_argument("--delay", type=float, default=0.0, help="Delay between requests per worker (seconds)")
    parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout (seconds)")
    parser.add_argument("--retries", type=int, default=2, help="Retry count for failed requests")
    parser.add_argument("--keep-query", action="store_true", help="Keep query strings in URLs")
    parser.add_argument("--include", action="append", default=[], help="Regex to include matching URLs")
    parser.add_argument("--exclude", action="append", default=[], help="Regex to exclude matching URLs")
    parser.add_argument("--user-agent", default="fetch-to-markdown/0.1", help="User-Agent header")
    parser.add_argument("--ignore-robots", action="store_true", help="Ignore robots.txt")
    parser.add_argument("--save-html", action="store_true", help="Save raw HTML to data/raw")
    parser.add_argument("--skip-existing", action="store_true", help="Skip writing Markdown if file exists")
    parser.add_argument("--front-matter", action="store_true", help="Include YAML front matter")
    parser.add_argument("--no-index", action="store_true", help="Do not create output/README.md index")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    parser.add_argument("--quiet", action="store_true", help="Quiet logging")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    _configure_logging(args.verbose, args.quiet)

    base_url = ensure_scheme(args.url)
    max_pages = None if args.max_pages <= 0 else args.max_pages
    max_depth = None if args.max_depth <= 0 else args.max_depth

    config = CrawlConfig(
        base_url=base_url,
        out_dir=Path(args.out).resolve(),
        data_dir=Path(args.data_dir).resolve(),
        max_pages=max_pages,
        max_depth=max_depth,
        concurrency=max(1, args.concurrency),
        delay=max(0.0, args.delay),
        timeout=max(1.0, args.timeout),
        retries=max(0, args.retries),
        keep_query=args.keep_query,
        include_patterns=_compile_patterns(args.include),
        exclude_patterns=_compile_patterns(args.exclude),
        user_agent=args.user_agent,
        respect_robots=not args.ignore_robots,
        save_html=args.save_html,
        skip_existing=args.skip_existing,
        include_front_matter=args.front_matter,
        build_index=not args.no_index,
    )

    result = asyncio.run(crawl(config))
    logging.info(
        "Crawl complete: processed=%s saved=%s skipped=%s errors=%s",
        result.processed,
        result.saved,
        result.skipped,
        len(result.errors),
    )
    if result.errors:
        logging.info(
            "Errors saved to %s/errors.json", site_root_dir(config.base_url, config.data_dir)
        )
    return 0
