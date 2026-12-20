"""CSV export and change detection tests (no network)."""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from exports import detect_changes, record_hash, write_csv  # noqa: E402
from models import Book  # noqa: E402

RAW = {
    "title": "The Fixture Book",
    "product_url": "https://books.toscrape.com/catalogue/the-fixture-book_1/index.html",
    "price_text": "£12.50",
    "availability_text": "In stock (3 available)",
    "rating_text": "Four",
    "description": None,
    "source_page": "https://books.toscrape.com/catalogue/page-1.html",
    "fetched_at": "2026-12-20T13:46:05Z",
}


def book(**changes) -> dict:
    return Book(**{**RAW, **changes}).model_dump(mode="json")


class CsvExport(unittest.TestCase):
    def test_flattening_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "books.csv"
            write_csv([book(description='Says "hi", twice')], path)
            with path.open(encoding="utf-8") as fh:
                row = next(csv.DictReader(fh))
        self.assertEqual(row["in_stock"], "true")          # bool -> text
        self.assertEqual(row["price_gbp"], "12.5")         # number -> text
        self.assertEqual(row["description"], 'Says "hi", twice')  # quoted safely, survives the round trip
        self.assertEqual(row["price_text"], "£12.50")      # utf-8 kept


class ChangeDetection(unittest.TestCase):
    def test_refetch_alone_is_not_a_change(self):
        self.assertEqual(record_hash(book()), record_hash(book(fetched_at="2027-01-01T00:00:00Z")))

    def test_new_changed_unchanged_gone(self):
        a = book()
        b = book(product_url=RAW["product_url"].replace("_1", "_2"))
        c = book(product_url=RAW["product_url"].replace("_1", "_3"))
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            first = detect_changes([a, b], state)
            second = detect_changes([book(price_text="£13.00"), c], state)  # a changed, b gone, c new
        self.assertEqual((first["first_run"], first["new"]), (True, 2))
        self.assertEqual(
            {k: second[k] for k in ("new", "changed", "unchanged", "gone")},
            {"new": 1, "changed": 1, "unchanged": 0, "gone": 1},
        )


if __name__ == "__main__":
    unittest.main()
