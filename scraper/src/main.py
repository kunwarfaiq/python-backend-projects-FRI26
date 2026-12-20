"""The polite scraper (A9): entry point.

Target: https://books.toscrape.com, a sandbox built for scraping practice
(see "Target classification" in ../README.md). Scope: the first 3 catalogue pages.

Run from the scraper/ folder:  python src/main.py
"""

import json
from pathlib import Path

from fetcher import FetchError, PoliteFetcher
from parser import parse_book, parse_catalogue

ROOT = Path(__file__).resolve().parent.parent      # the scraper/ folder
CACHE_DIR = ROOT / "cache"

START_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3


def log(label: str, message: str) -> None:
    print(f"{label:<10} {message}")


def discover_books(fetcher: PoliteFetcher) -> tuple[int, int, dict[str, str]]:
    """Follow the catalogue's own "next" links for MAX_CATALOGUE_PAGES pages.

    Returns (catalogue pages read, links discovered, {book_url: catalogue page it was found on}).
    The dict removes duplicates and keeps the first page each book was seen on (its provenance).
    """
    books: dict[str, str] = {}
    discovered = 0
    pages = 0
    page_url: str | None = START_URL
    while page_url and pages < MAX_CATALOGUE_PAGES:
        try:
            page = fetcher.get(page_url)
        except FetchError as exc:
            log("FAILED", str(exc))
            break
        pages += 1
        book_urls, next_url = parse_catalogue(page.html, page_url)
        log("CACHE HIT" if page.from_cache else "FETCH", f"{len(page.html):>7,} bytes  {page_url}  ({len(book_urls)} books)")
        discovered += len(book_urls)
        for book_url in book_urls:
            books.setdefault(book_url, page_url)
        page_url = next_url  # let the site say where the next page is
    return pages, discovered, books


def extract_books(fetcher: PoliteFetcher, books: dict[str, str]) -> list[dict]:
    """Visit every discovered detail page and pull out the raw record (still text, not yet validated)."""
    records = []
    for product_url, source_page in books.items():
        try:
            page = fetcher.get(product_url)
        except FetchError as exc:
            log("FAILED", str(exc))
            continue
        log("CACHE HIT" if page.from_cache else "FETCH", f"{len(page.html):>7,} bytes  {product_url}")
        fields = parse_book(page.html)
        records.append({
            "title": fields["title"],
            "product_url": product_url,
            "price_text": fields["price_text"],
            "availability_text": fields["availability_text"],
            "rating_text": fields["rating_text"],
            "description": fields["description"],
            "source_page": source_page,
            "fetched_at": page.fetched_at,
        })
    return records


def main() -> None:
    fetcher = PoliteFetcher(CACHE_DIR)
    pages, discovered, books = discover_books(fetcher)
    print(f"catalogue_pages={pages} discovered={discovered} unique_urls={len(books)}")

    records = extract_books(fetcher, books)
    if records:
        print("first raw record:")
        print(json.dumps(records[0], indent=2, ensure_ascii=False))
    print(f"detail_pages={len(records)}")
    print(f"pages_fetched={fetcher.pages_fetched} cache_hits={fetcher.cache_hits}")


if __name__ == "__main__":
    main()
