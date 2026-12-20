"""Extras: CSV export and "changed since last run" detection."""

import csv
import hashlib
import json
from pathlib import Path

from models import Book

CSV_COLUMNS = list(Book.model_fields)  # same order as the schema / books.json

# Not part of a book's content: a re-download changes it even when the book did not change.
NOT_CONTENT = {"fetched_at"}


def write_csv(books: list[dict], path: Path) -> None:
    """books.csv: one row per validated book.

    CSV has no types, so three things get flattened (also listed in the README):
    - null (no description / no stock count) becomes an empty cell, so null and "" look the same;
    - true/false become the text "true"/"false";
    - numbers become text again (51.77 -> "51.77").
    The description is already one line (whitespace collapsed by the parser); the csv module
    quotes it because it contains commas and quotes.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for book in books:
            writer.writerow({
                key: "" if value is None else str(value).lower() if isinstance(value, bool) else value
                for key, value in book.items()
            })


def record_hash(book: dict) -> str:
    """sha256 of the record's content (keys sorted, fetched_at left out)."""
    content = {k: v for k, v in book.items() if k not in NOT_CONTENT}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def detect_changes(books: list[dict], state_path: Path) -> dict:
    """Compare this run's books with the hashes saved by the previous run, then save the new hashes.

    Returns counts of new / changed / unchanged / gone, plus the URLs behind every
    count except "unchanged". The first run ever has no previous state, so every book is new.
    """
    previous: dict[str, str] = {}
    if state_path.exists():
        previous = json.loads(state_path.read_text(encoding="utf-8"))

    current = {book["product_url"]: record_hash(book) for book in books}
    new = [url for url in current if url not in previous]
    changed = [url for url in current if url in previous and previous[url] != current[url]]
    gone = [url for url in previous if url not in current]

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {
        "first_run": not previous,
        "new": len(new),
        "changed": len(changed),
        "unchanged": len(current) - len(new) - len(changed),
        "gone": len(gone),
        "new_urls": new,
        "changed_urls": changed,
        "gone_urls": gone,
    }
