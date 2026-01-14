from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin
from urllib import robotparser
import urllib.error
import urllib.request


@dataclass
class RobotsCache:
    base_url: str
    user_agent: str
    timeout: float

    def __post_init__(self) -> None:
        self.parser = robotparser.RobotFileParser()
        robots_url = urljoin(self.base_url, "/robots.txt")
        self.parser.set_url(robots_url)
        self.loaded = False
        try:
            with urllib.request.urlopen(robots_url, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            self.parser.parse(body.splitlines())
            self.loaded = True
        except (OSError, urllib.error.URLError):
            self.loaded = False

    def allowed(self, url: str) -> bool:
        if not self.loaded:
            return True
        return self.parser.can_fetch(self.user_agent, url)
