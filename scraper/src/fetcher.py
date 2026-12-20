"""Polite fetching with a local cache.

Rules every real request follows:
- an honest User-Agent that says who we are and links to the repo;
- a timeout, so a request never waits forever;
- a status check: only 200 counts as "here is your page";
- one retry, only for timeouts, dropped connections and 5xx (never 404/403);
- at least MIN_DELAY seconds between real requests to the site.

Every page is saved to cache/ the first time. After that it is read from disk,
so re-running the scraper while developing costs the site nothing.
"""

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

USER_AGENT = "FlyRankInternshipA9/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)"
TIMEOUT = 10        # seconds before a request gives up
MIN_DELAY = 0.6     # seconds between real requests (the assignment's floor is 0.5)
RETRY_BACKOFF = 2.0 # extra wait before the single retry of a timeout / 5xx


class FetchError(Exception):
    """A page that did not arrive as a 200, or a request that failed outright."""

    def __init__(self, url: str, reason: str, status: int | None = None):
        super().__init__(f"{url}: {reason}")
        self.url = url
        self.reason = reason
        self.status = status


@dataclass
class Page:
    url: str
    html: bytes
    from_cache: bool
    fetched_at: str  # ISO-8601 UTC time the page was really downloaded (cache file time for cache hits)


def _utc_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
        self.retries = 0

    def get(self, url: str) -> Page:
        """Return the page, from cache if we have it. Raises FetchError on failure."""
        path = self.cache_dir / cache_name(url)
        if path.exists():
            self.cache_hits += 1
            # Provenance stays honest: a cached page was fetched when the file was written, not now.
            return Page(url, path.read_bytes(), True, _utc_iso(path.stat().st_mtime))

        resp = self._request_with_one_retry(url)

        # Save the raw bytes: the parser reads the page's own <meta charset>, so "£" stays "£".
        path.write_bytes(resp.content)
        self.pages_fetched += 1
        return Page(url, resp.content, False, _utc_iso(time.time()))

    def _request_with_one_retry(self, url: str) -> requests.Response:
        """GET once; if it timed out, lost the connection or got a 5xx, wait and try exactly once more.

        404/403 and other 4xx are not retried: asking again will not change the answer,
        and a 403 means the site said no.
        """
        for attempt in (1, 2):
            self._wait_politely()
            try:
                resp = self.session.get(url, timeout=TIMEOUT)
            except (requests.Timeout, requests.ConnectionError) as exc:
                failure = FetchError(url, f"request failed: {exc.__class__.__name__}")
            except requests.RequestException as exc:  # bad URL etc. - retrying will not help
                raise FetchError(url, f"request failed: {exc.__class__.__name__}") from exc
            else:
                if resp.status_code == 200:
                    return resp
                failure = FetchError(url, f"HTTP {resp.status_code}", resp.status_code)
                if resp.status_code < 500:  # anything but 200 is a failed fetch, not HTML to parse
                    raise failure
            finally:
                self._last_request = time.monotonic()
            if attempt == 1:
                self.retries += 1
                time.sleep(RETRY_BACKOFF)
        raise failure

    def _wait_politely(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_DELAY:
            time.sleep(MIN_DELAY - elapsed)
