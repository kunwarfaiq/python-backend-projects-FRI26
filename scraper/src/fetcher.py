"""Polite fetching with a local cache.

Rules every real request follows:
- an honest User-Agent that says who we are and links to the repo;
- a timeout, so a request never waits forever;
- a status check: only 200 counts as "here is your page";
- at least MIN_DELAY seconds between real requests to the site.

Every page is saved to cache/ the first time. After that it is read from disk,
so re-running the scraper while developing costs the site nothing.
"""

import time
from pathlib import Path
from urllib.parse import urlparse

import requests

USER_AGENT = "FlyRankInternshipA9/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)"
TIMEOUT = 10        # seconds before a request gives up
MIN_DELAY = 0.6     # seconds between real requests (the assignment's floor is 0.5)


class FetchError(Exception):
    """A page that did not arrive as a 200, or a request that failed outright."""

    def __init__(self, url: str, reason: str, status: int | None = None):
        super().__init__(f"{url}: {reason}")
        self.url = url
        self.reason = reason
        self.status = status


def cache_name(url: str) -> str:
    """Stable file name for a URL: its path with '/' turned into '-'.

    https://books.toscrape.com/catalogue/page-1.html -> catalogue-page-1.html
    """
    path = urlparse(url).path.strip("/") or "index.html"
    return path.replace("/", "-")


class PoliteFetcher:
    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last_request = 0.0
        self.pages_fetched = 0
        self.cache_hits = 0

    def get(self, url: str) -> tuple[bytes, bool]:
        """Return (raw HTML bytes, came_from_cache). Raises FetchError on failure."""
        path = self.cache_dir / cache_name(url)
        if path.exists():
            self.cache_hits += 1
            return path.read_bytes(), True

        self._wait_politely()
        try:
            resp = self.session.get(url, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise FetchError(url, f"request failed: {exc.__class__.__name__}") from exc
        finally:
            self._last_request = time.monotonic()

        if resp.status_code != 200:  # anything but 200 is a failed fetch, not HTML to parse
            raise FetchError(url, f"HTTP {resp.status_code}", resp.status_code)

        # Save the raw bytes: the parser reads the page's own <meta charset>, so "£" stays "£".
        path.write_bytes(resp.content)
        self.pages_fetched += 1
        return resp.content, False

    def _wait_politely(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_DELAY:
            time.sleep(MIN_DELAY - elapsed)
