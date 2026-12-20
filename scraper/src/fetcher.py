"""Polite fetching with a local cache.

Rules every real request follows:
- an honest User-Agent that says who we are and links to the repo;
- a timeout, so a request never waits forever;
- a status check: only 200 counts as "here is your page";
- at least MIN_DELAY seconds between real requests to the site;
- retry rules (see _fetch_with_retries): only timeouts, dropped connections, 429 and 5xx
  are retried, at most MAX_ATTEMPTS times in total, with exponential backoff + jitter,
  and a server's Retry-After header wins over our own guess. 404/403 are never retried.

Every page is saved to cache/ the first time. After that it is read from disk,
so re-running the scraper while developing costs the site nothing.

Every attempt (and every cache hit) is written as one JSON line to the fetch log,
so "what happened to page X?" has a precise answer: url, status, attempt number, wait.
"""

import json
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

USER_AGENT = "FlyRankInternshipA9/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)"
TIMEOUT = 10          # seconds before a request gives up
MIN_DELAY = 0.6       # seconds between real requests (the assignment's floor is 0.5)

MAX_ATTEMPTS = 3      # first try + at most 2 retries
BACKOFF_BASE = 1.0    # wait before retry n is BACKOFF_BASE * 2**(n-1) ... (1 s, 2 s)
BACKOFF_JITTER = 0.5  # ... plus up to this much random extra, so clients don't retry in lock-step
MAX_RETRY_AFTER = 60  # a server asking us to wait longer than this: give up instead of hanging

RETRY_STATUSES = {429, 500, 502, 503, 504}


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


def retry_after_seconds(header: str | None) -> float | None:
    """Retry-After is either a number of seconds or an HTTP date. None if missing or unreadable."""
    if not header:
        return None
    header = header.strip()
    if header.isdigit():
        return float(header)
    try:
        when = parsedate_to_datetime(header)
    except (TypeError, ValueError):
        return None
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def backoff_seconds(retry_number: int) -> float:
    """Exponential backoff with jitter: 1 s, 2 s, 4 s, ... plus 0-0.5 s random."""
    return BACKOFF_BASE * 2 ** (retry_number - 1) + random.uniform(0, BACKOFF_JITTER)


class PoliteFetcher:
    def __init__(self, cache_dir: Path, log_path: Path | None = None):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_path
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("", encoding="utf-8")  # one log per run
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
            self._log(url=url, attempt=0, status=None, outcome="cache_hit")
            # Provenance stays honest: a cached page was fetched when the file was written, not now.
            return Page(url, path.read_bytes(), True, _utc_iso(path.stat().st_mtime))

        resp = self._fetch_with_retries(url)
        # Save the raw bytes: the parser reads the page's own <meta charset>, so "£" stays "£".
        path.write_bytes(resp.content)
        self.pages_fetched += 1
        return Page(url, resp.content, False, _utc_iso(time.time()))

    def _fetch_with_retries(self, url: str) -> requests.Response:
        """Up to MAX_ATTEMPTS tries. Retry only what a retry can fix.

        - timeout / dropped connection / 429 / 5xx: the server may recover -> wait, try again;
        - 404, 403 and other 4xx: asking again will not change the answer (and 403 means no) -> stop;
        - wait = the server's Retry-After if it sent one, else exponential backoff + jitter.
        """
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_politely()
            started = time.monotonic()
            status, retry_after = None, None
            try:
                resp = self.session.get(url, timeout=TIMEOUT)
            except (requests.Timeout, requests.ConnectionError) as exc:
                failure = FetchError(url, f"request failed: {exc.__class__.__name__}")
            except requests.RequestException as exc:  # bad URL etc. - retrying will not help
                self._log(url=url, attempt=attempt, status=None, outcome="error", error=exc.__class__.__name__)
                raise FetchError(url, f"request failed: {exc.__class__.__name__}") from exc
            else:
                status = resp.status_code
                if status == 200:
                    self._log(url=url, attempt=attempt, status=status, outcome="ok",
                              elapsed_ms=round((time.monotonic() - started) * 1000))
                    return resp
                failure = FetchError(url, f"HTTP {status}", status)
                if status not in RETRY_STATUSES:
                    self._log(url=url, attempt=attempt, status=status, outcome="gave_up", why="not retryable")
                    raise failure
                retry_after = retry_after_seconds(resp.headers.get("Retry-After"))
            finally:
                self._last_request = time.monotonic()

            if attempt == MAX_ATTEMPTS:
                self._log(url=url, attempt=attempt, status=status, outcome="gave_up",
                          why="attempts used up", error=failure.reason)
                raise failure
            if retry_after is not None and retry_after > MAX_RETRY_AFTER:
                self._log(url=url, attempt=attempt, status=status, outcome="gave_up",
                          why=f"Retry-After {retry_after:.0f}s is over {MAX_RETRY_AFTER}s")
                raise failure

            wait = retry_after if retry_after is not None else backoff_seconds(attempt)
            self._log(url=url, attempt=attempt, status=status, outcome="retry", error=failure.reason,
                      wait_s=round(wait, 2), wait_source="Retry-After" if retry_after is not None else "backoff")
            self.retries += 1
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _wait_politely(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_DELAY:
            time.sleep(MIN_DELAY - elapsed)

    def _log(self, **event) -> None:
        if not self.log_path:
            return
        event = {"time": _utc_iso(time.time()), **event}
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
