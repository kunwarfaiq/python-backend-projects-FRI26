"""
Books to Scrape scraper.

Scrapes the first 3 catalogue pages of https://books.toscrape.com, visits every
book's detail page, validates the records with Pydantic and writes:

    output/books.json       valid records
    errors.json             records that failed validation
    output/run-report.json  run statistics

Usage:
    python scraper.py
"""

import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, ValidationError, field_validator

BASE_URL = "https://books.toscrape.com/catalogue/"
CATALOGUE_PAGES = [f"{BASE_URL}page-{i}.html" for i in range(1, 4)]

HEADERS = {"User-Agent": "BooksToScrapeScraper/1.0 (educational project)"}
TIMEOUT = 10
DELAY = 0.5
MAX_RETRIES = 1

CACHE_DIR = "cache"
OUTPUT_DIR = "output"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("scraper")

session = requests.Session()
session.headers.update(HEADERS)

stats = {
    "pages_fetched": 0,
    "cache_hits": 0,
    "failed_pages": [],
}


class Book(BaseModel):
    title: str
    product_url: str
    price_text: str
    price_gbp: float
    availability_text: str
    rating_text: str
    description: Optional[str] = None
    source_page: str
    fetched_at: str

    @field_validator("title", "price_text", "availability_text", "rating_text")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("must not be empty")
        return v.strip()

    @field_validator("price_gbp")
    @classmethod
    def positive_price(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("price must be positive")
        return v


def cache_path(url: str) -> str:
    return os.path.join(CACHE_DIR, hashlib.md5(url.encode("utf-8")).hexdigest() + ".html")


def fetch(url: str) -> str:
    """Fetch a URL, using the on-disk cache when possible. Retries once on failure."""
    path = cache_path(url)
    if os.path.exists(path):
        stats["cache_hits"] += 1
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            time.sleep(DELAY)
            response = session.get(url, timeout=TIMEOUT)
            response.raise_for_status()
            html = response.text
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(html)
            stats["pages_fetched"] += 1
            return html
        except requests.RequestException as e:
            last_error = e
            logger.warning("Attempt %d failed for %s: %s", attempt + 1, url, e)
    raise last_error


def parse_price(text: str) -> float:
    cleaned = re.sub(r"[^\d.]", "", text)
    return float(cleaned)


def parse_catalogue(html: str, page_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.select("article.product_pod h3 a"):
        links.append(urljoin(page_url, a["href"]))
    return links


def parse_book(html: str, url: str, source_page: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.select_one("div.product_main h1").get_text(strip=True)
    price_text = soup.select_one("p.price_color").get_text(strip=True)
    availability_text = soup.select_one("p.availability").get_text(strip=True)
    rating_classes = soup.select_one("p.star-rating")["class"]
    rating_text = [c for c in rating_classes if c != "star-rating"][0]

    description = None
    desc_header = soup.select_one("#product_description")
    if desc_header:
        p = desc_header.find_next_sibling("p")
        if p:
            description = p.get_text(strip=True)

    return {
        "title": title,
        "product_url": url,
        "price_text": price_text,
        "price_gbp": parse_price(price_text),
        "availability_text": availability_text,
        "rating_text": rating_text,
        "description": description,
        "source_page": source_page,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    start = time.time()
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # 1. Collect book URLs from the catalogue pages
    book_sources: dict[str, str] = {}
    for page_url in CATALOGUE_PAGES:
        try:
            html = fetch(page_url)
        except Exception as e:
            logger.error("Failed catalogue page %s: %s", page_url, e)
            stats["failed_pages"].append({"url": page_url, "error": str(e)})
            continue
        for link in parse_catalogue(html, page_url):
            if link not in book_sources:
                book_sources[link] = page_url
    logger.info("Found %d unique book URLs", len(book_sources))

    # 2. Visit each book page
    books: dict[str, dict] = {}
    errors: list[dict] = []
    for url, source_page in book_sources.items():
        try:
            html = fetch(url)
            data = parse_book(html, url, source_page)
        except Exception as e:
            logger.error("Failed book page %s: %s", url, e)
            stats["failed_pages"].append({"url": url, "error": str(e)})
            continue

        try:
            book = Book(**data)
        except ValidationError as e:
            errors.append({"url": url, "reason": str(e)})
            continue
        books[book.product_url] = book.model_dump()

    # 3. Write output
    with open(os.path.join(OUTPUT_DIR, "books.json"), "w", encoding="utf-8") as f:
        json.dump(list(books.values()), f, indent=2, ensure_ascii=False)
    with open("errors.json", "w", encoding="utf-8") as f:
        json.dump(errors, f, indent=2, ensure_ascii=False)

    report = {
        "pages_fetched": stats["pages_fetched"],
        "cache_hits": stats["cache_hits"],
        "valid_records": len(books),
        "invalid_records": len(errors),
        "failed_pages": stats["failed_pages"],
        "duration_seconds": round(time.time() - start, 2),
    }
    with open(os.path.join(OUTPUT_DIR, "run-report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    logger.info("Done: %s", json.dumps({k: v for k, v in report.items() if k != "failed_pages"}))


if __name__ == "__main__":
    main()
