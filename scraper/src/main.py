"""The polite scraper (A9): entry point.

Target: https://books.toscrape.com, a sandbox built for scraping practice
(see "Target classification" in ../README.md). Scope: the first 3 catalogue pages.

Run from the scraper/ folder:  python src/main.py

One bad page never stops the run: it is logged, counted in output/run-report.json
under failed_pages, and every other page is still processed.
To see that happen, add a page that does not exist:
    python src/main.py --extra-url https://books.toscrape.com/catalogue/no-such-book_0/index.html
"""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from dashboard import write_dashboard
from exports import detect_changes, write_csv
from fetcher import FetchError, PoliteFetcher
from models import Book, canonical_url
from parser import parse_book, parse_catalogue

ROOT = Path(__file__).resolve().parent.parent      # the scraper/ folder
CACHE_DIR = ROOT / "cache"
OUTPUT_DIR = ROOT / "output"

START_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3


def log(label: str, message: str) -> None:
    print(f"{label:<10} {message}")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def failure(url: str, stage: str, reason: str) -> dict:
    log("FAILED", f"{url}: {reason}")
    return {"url": url, "stage": stage, "reason": reason}


def discover_books(fetcher: PoliteFetcher, failed: list[dict]) -> tuple[int, int, dict[str, str]]:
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
            failed.append(failure(page_url, "catalogue", exc.reason))
            break  # without this page we do not know the next one, so stop discovering
        pages += 1
        book_urls, next_url = parse_catalogue(page.html, page_url)
        log("CACHE HIT" if page.from_cache else "FETCH", f"{len(page.html):>7,} bytes  {page_url}  ({len(book_urls)} books)")
        discovered += len(book_urls)
        for book_url in book_urls:
            books.setdefault(canonical_url(book_url), page_url)  # same identity rule as the schema
        page_url = next_url  # let the site say where the next page is
    return pages, discovered, books


def extract_books(fetcher: PoliteFetcher, books: dict[str, str], failed: list[dict]) -> list[dict]:
    """Visit every discovered detail page and pull out the raw record (still text, not yet validated).

    Each page is handled on its own: a page that cannot be fetched or parsed goes into
    `failed` and the loop moves on to the next book.
    """
    records = []
    for product_url, source_page in books.items():
        try:
            page = fetcher.get(product_url)
        except FetchError as exc:
            failed.append(failure(product_url, "detail", exc.reason))
            continue
        log("CACHE HIT" if page.from_cache else "FETCH", f"{len(page.html):>7,} bytes  {product_url}")
        try:
            fields = parse_book(page.html)
        except Exception as exc:  # a page with a layout we did not expect
            failed.append(failure(product_url, "parse", f"{exc.__class__.__name__}: {exc}"))
            continue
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


def validate(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split raw records into (valid books, errors). Duplicates by canonical URL are kept once."""
    books: dict[str, dict] = {}
    errors: list[dict] = []
    for raw in records:
        try:
            book = Book(**raw)
        except ValidationError as exc:
            reasons = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'record'}: {e['msg']}" for e in exc.errors())
            errors.append({"product_url": raw.get("product_url"), "reason": reasons})
            continue
        key = str(book.product_url)
        if key in books:
            errors.append({"product_url": key, "reason": "duplicate of a book already saved"})
            continue
        books[key] = book.model_dump(mode="json")
    return list(books.values()), errors


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Fixed key order + trailing newline: rerunning on the same pages gives a byte-identical file.
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    args = argparse.ArgumentParser(description="Scrape the first 3 catalogue pages of books.toscrape.com.")
    args.add_argument("--extra-url", action="append", default=[], metavar="URL",
                      help="also visit this book URL (used to test failure handling)")
    options = args.parse_args()

    started_at, clock = utc_now(), time.monotonic()
    fetcher = PoliteFetcher(CACHE_DIR, OUTPUT_DIR / "fetch-log.jsonl")
    failed: list[dict] = []

    pages, discovered, books = discover_books(fetcher, failed)
    for url in options.extra_url:
        books.setdefault(canonical_url(url), "--extra-url")
    print(f"catalogue_pages={pages} discovered={discovered} unique_urls={len(books)}")

    records = extract_books(fetcher, books, failed)
    print(f"detail_pages={len(records)}")

    valid, errors = validate(records)
    write_json(OUTPUT_DIR / "books.json", valid)
    write_json(OUTPUT_DIR / "errors.json", errors)
    write_csv(valid, OUTPUT_DIR / "books.csv")
    changes = detect_changes(valid, OUTPUT_DIR / "state.json")

    report = {
        "started_at": started_at,
        "finished_at": utc_now(),
        "duration_seconds": round(time.monotonic() - clock, 2),
        "catalogue_pages": pages,
        "book_urls": len(books),
        "pages_fetched": fetcher.pages_fetched,
        "cache_hits": fetcher.cache_hits,
        "retries": fetcher.retries,
        "valid_records": len(valid),
        "invalid_records": len(errors),
        "failed_pages": len(failed),
        "failures": failed,
        "changes_since_last_run": changes,
    }
    write_json(OUTPUT_DIR / "run-report.json", report)
    write_dashboard(valid, errors, report, OUTPUT_DIR / "dashboard.html")
    print(json.dumps({k: v for k, v in report.items() if k not in ("failures", "changes_since_last_run")}))
    print("changes: " + " ".join(f"{k}={changes[k]}" for k in ("new", "changed", "unchanged", "gone")))


if __name__ == "__main__":
    main()
