from __future__ import annotations

from dataclasses import dataclass
import logging
from urllib.parse import urljoin

import aiohttp
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    content_type: str
    html: str
    title: str | None
    links: list[str]


def _extract_links_and_title(html: str, base_url: str) -> tuple[str | None, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    title = None
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        if not hasattr(anchor, "get"):
            continue
        href = anchor.get("href")
        if not href:
            continue
        href = href.strip()
        if href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        links.append(urljoin(base_url, href))
    return title, links


class HttpFetcher:
    def __init__(self, timeout: float, user_agent: str) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "HttpFetcher":
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        headers = {"User-Agent": self.user_agent}
        self.session = aiohttp.ClientSession(timeout=timeout, headers=headers)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self.session:
            await self.session.close()

    async def fetch(self, url: str) -> FetchResult | None:
        if not self.session:
            raise RuntimeError("HttpFetcher used without entering context manager.")
        async with self.session.get(url, allow_redirects=True) as resp:
            content_type = resp.headers.get("content-type", "")
            if "html" not in content_type:
                return None
            html = await resp.text(errors="ignore")
            title, links = _extract_links_and_title(html, str(resp.url))
            return FetchResult(
                url=url,
                final_url=str(resp.url),
                status=resp.status,
                content_type=content_type,
                html=html,
                title=title,
                links=links,
            )


def _needs_js_render(html: str) -> bool:
    soup = BeautifulSoup(html, "html.parser")
    script_count = len(soup.find_all("script"))
    for tag in soup.find_all("noscript"):
        text = tag.get_text(" ", strip=True).lower()
        if "enable javascript" in text or "enable js" in text:
            return True

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    text = " ".join(soup.stripped_strings)
    text_len = len(text)

    if text_len < 80 and script_count >= 2:
        return True
    if text_len < 200 and script_count >= 5:
        return True

    for root_id in ("__next", "root", "app"):
        root = soup.find(id=root_id)
        if root and len(root.get_text(" ", strip=True)) < 80 and script_count >= 2:
            return True

    return False


class BrowserFetcher:
    def __init__(
        self,
        timeout: float,
        user_agent: str,
        headless: bool,
        wait: float,
        wait_selector: str | None,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.headless = headless
        self.wait = wait
        self.wait_selector = wait_selector
        self.playwright = None
        self.browser = None
        self.context = None

    async def __aenter__(self) -> "BrowserFetcher":
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is required for automatic JS rendering. Install requirements-render.txt "
                "and run: python -m playwright install"
            ) from exc

        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=self.headless)
        self.context = await self.browser.new_context(user_agent=self.user_agent)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()

    async def fetch(self, url: str) -> FetchResult | None:
        if not self.context:
            raise RuntimeError("BrowserFetcher used without entering context manager.")
        page = await self.context.new_page()
        try:
            response = await page.goto(url, wait_until="load", timeout=self.timeout * 1000)
            if self.wait_selector:
                await page.wait_for_selector(self.wait_selector, timeout=self.timeout * 1000)
            if self.wait:
                await page.wait_for_timeout(self.wait * 1000)
            html = await page.content()
            title = await page.title()
            links = await page.eval_on_selector_all(
                "a[href]", "els => els.map(el => el.href)"
            )
            status = response.status if response else 0
            content_type = response.headers.get("content-type", "") if response else ""
            if content_type and "html" not in content_type:
                return None
            return FetchResult(
                url=url,
                final_url=page.url,
                status=status,
                content_type=content_type,
                html=html,
                title=title or None,
                links=links,
            )
        finally:
            await page.close()


class AutoFetcher:
    def __init__(
        self,
        timeout: float,
        user_agent: str,
        headless: bool = True,
        render_wait: float = 1.0,
        wait_selector: str | None = None,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.headless = headless
        self.render_wait = render_wait
        self.wait_selector = wait_selector
        self.http: HttpFetcher | None = None
        self.browser: BrowserFetcher | None = None

    async def __aenter__(self) -> "AutoFetcher":
        self.http = await HttpFetcher(self.timeout, self.user_agent).__aenter__()
        try:
            self.browser = await BrowserFetcher(
                timeout=self.timeout,
                user_agent=self.user_agent,
                headless=self.headless,
                wait=self.render_wait,
                wait_selector=self.wait_selector,
            ).__aenter__()
        except RuntimeError:
            self.browser = None
            logger.info("Playwright not available; JS rendering disabled.")
        except Exception as exc:
            self.browser = None
            logger.info("Playwright unavailable (%s); JS rendering disabled.", exc)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self.browser:
            await self.browser.__aexit__(exc_type, exc, tb)
        if self.http:
            await self.http.__aexit__(exc_type, exc, tb)

    async def fetch(self, url: str) -> FetchResult | None:
        if not self.http:
            raise RuntimeError("AutoFetcher used without entering context manager.")
        result = await self.http.fetch(url)
        if not result:
            return None
        if self.browser and _needs_js_render(result.html):
            logger.debug("JS render triggered for %s", url)
            rendered = await self.browser.fetch(url)
            if rendered:
                return rendered
        return result
