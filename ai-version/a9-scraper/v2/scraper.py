"""
Books to Scrape scraper (first 3 catalogue pages, 60 books).

Outputs (next to this file):
    output/books.json       validated records
    output/errors.json      records that failed validation, with reasons
    output/run-report.json  what happened during the run
    cache/                  raw page bytes, so reruns send zero requests

Usage:
    python scraper.py
"""

import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache"
OUTPUT_DIR = HERE / "output"

START_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3

USER_AGENT = "BooksToScrapeScraper/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)"
TIMEOUT = 10
MIN_DELAY = 0.6
RETRY_WAIT = 2.0

RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("scraper")


def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    return urlunsplit(("https", parts.netloc.lower(), parts.path, "", ""))


# ---------------------------------------------------------------- fetching

class FetchError(Exception):
    def __init__(self, url: str, reason: str):
        super().__init__(f"{url}: {reason}")
        self.reason = reason


class Fetcher:
    def __init__(self) -> None:
        CACHE_DIR.mkdir(exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.last_request = 0.0
        self.pages_fetched = 0
        self.cache_hits = 0
        self.retries = 0

    @staticmethod
    def cache_file(url: str) -> Path:
        name = urlsplit(url).path.strip("/").replace("/", "-") or "index.html"
        return CACHE_DIR / name

    def get(self, url: str) -> tuple[bytes, str]:
        """Return (raw bytes, fetched_at). Raises FetchError."""
        path = self.cache_file(url)
        if path.exists():
            self.cache_hits += 1
            return path.read_bytes(), utc_iso(path.stat().st_mtime)

        for attempt in (1, 2):
            wait = MIN_DELAY - (time.monotonic() - self.last_request)
            if wait > 0:
                time.sleep(wait)
            retryable = False
            try:
                resp = self.session.get(url, timeout=TIMEOUT)
                if resp.status_code == 200:
                    path.write_bytes(resp.content)
                    self.pages_fetched += 1
                    return resp.content, utc_iso(time.time())
                reason = f"HTTP {resp.status_code}"
                retryable = resp.status_code >= 500
            except (requests.Timeout, requests.ConnectionError) as exc:
                reason = f"{type(exc).__name__}"
                retryable = True
            except requests.RequestException as exc:
                reason = f"{type(exc).__name__}"
            finally:
                self.last_request = time.monotonic()

            if not retryable or attempt == 2:
                raise FetchError(url, reason)
            log.warning("retrying %s after %s", url, reason)
            self.retries += 1
            time.sleep(RETRY_WAIT)
        raise FetchError(url, "unreachable")


# ---------------------------------------------------------------- parsing

def parse_catalogue(html: bytes, page_url: str) -> tuple[list[str], Optional[str]]:
    soup = BeautifulSoup(html, "html.parser")
    links = [urljoin(page_url, a["href"]) for a in soup.select("article.product_pod h3 a[href]")]
    nxt = soup.select_one("ul.pager li.next a[href]")
    return links, (urljoin(page_url, nxt["href"]) if nxt else None)


def text_of(node) -> Optional[str]:
    if node is None:
        return None
    text = " ".join(node.get_text(" ", strip=True).split())
    return text or None


def parse_book(html: bytes) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one("article.product_page div.product_main")
    if main is None:
        raise ValueError("product area not found")
    stars = main.select_one("p.star-rating")
    rating = next((c for c in (stars.get("class", []) if stars else []) if c != "star-rating"), None)
    header = soup.select_one("article.product_page #product_description")
    return {
        "title": text_of(main.select_one("h1")),
        "price_text": text_of(main.select_one("p.price_color")),
        "availability_text": text_of(main.select_one("p.availability")),
        "rating_text": rating,
        "description": text_of(header.find_next_sibling("p")) if header else None,
    }


# ---------------------------------------------------------------- schema

class Book(BaseModel):
    title: str = Field(min_length=1)
    product_url: str
    price_text: str
    availability_text: str
    rating_text: str
    description: Optional[str] = None
    source_page: str
    fetched_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
    price_gbp: float = Field(gt=0)
    rating: int = Field(ge=1, le=5)

    @field_validator("product_url")
    @classmethod
    def _canonical(cls, v: str) -> str:
        return canonical_url(v)

    @model_validator(mode="before")
    @classmethod
    def _derive(cls, data: dict) -> dict:
        data = dict(data)
        m = re.fullmatch(r"£(\d+(?:\.\d{1,2})?)", (data.get("price_text") or "").strip())
        if not m:
            raise ValueError(f"cannot read price {data.get('price_text')!r}")
        data["price_gbp"] = float(m.group(1))
        if data.get("rating_text") not in RATINGS:
            raise ValueError(f"unknown rating {data.get('rating_text')!r}")
        data["rating"] = RATINGS[data["rating_text"]]
        return data


# ---------------------------------------------------------------- run

def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    started_at, t0 = utc_iso(time.time()), time.monotonic()
    OUTPUT_DIR.mkdir(exist_ok=True)
    fetcher = Fetcher()
    failures: list[dict] = []

    def fail(url: str, stage: str, reason: str) -> None:
        log.error("%s failed (%s): %s", url, stage, reason)
        failures.append({"url": url, "stage": stage, "reason": reason})

    # discover
    sources: dict[str, str] = {}
    page_url, pages = START_URL, 0
    while page_url and pages < MAX_CATALOGUE_PAGES:
        try:
            html, _ = fetcher.get(page_url)
        except FetchError as exc:
            fail(page_url, "catalogue", exc.reason)
            break
        pages += 1
        links, page_url_next = parse_catalogue(html, page_url)
        for link in links:
            sources.setdefault(canonical_url(link), page_url)
        page_url = page_url_next
    log.info("%d catalogue pages, %d unique books", pages, len(sources))

    # extract + validate
    books: dict[str, dict] = {}
    errors: list[dict] = []
    for url, source in sources.items():
        try:
            html, fetched_at = fetcher.get(url)
        except FetchError as exc:
            fail(url, "detail", exc.reason)
            continue
        try:
            fields = parse_book(html)
        except Exception as exc:
            fail(url, "parse", f"{type(exc).__name__}: {exc}")
            continue
        raw = {**fields, "product_url": url, "source_page": source, "fetched_at": fetched_at}
        try:
            book = Book(**raw)
        except ValidationError as exc:
            errors.append({"product_url": url, "reason": "; ".join(e["msg"] for e in exc.errors())})
            continue
        if book.product_url in books:
            errors.append({"product_url": book.product_url, "reason": "duplicate"})
            continue
        books[book.product_url] = book.model_dump()

    write_json(OUTPUT_DIR / "books.json", list(books.values()))
    write_json(OUTPUT_DIR / "errors.json", errors)
    report = {
        "started_at": started_at,
        "finished_at": utc_iso(time.time()),
        "duration_seconds": round(time.monotonic() - t0, 2),
        "catalogue_pages": pages,
        "book_urls": len(sources),
        "pages_fetched": fetcher.pages_fetched,
        "cache_hits": fetcher.cache_hits,
        "retries": fetcher.retries,
        "valid_records": len(books),
        "invalid_records": len(errors),
        "failed_pages": len(failures),
        "failures": failures,
    }
    write_json(OUTPUT_DIR / "run-report.json", report)
    log.info("done: %d valid, %d invalid, %d failed pages, %d fetched, %d from cache",
             len(books), len(errors), len(failures), fetcher.pages_fetched, fetcher.cache_hits)


if __name__ == "__main__":
    main()
