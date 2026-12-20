"""Parser and validation tests - no network: every page comes from tests/fixtures/.

Run from the scraper/ folder:  python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from fetcher import FetchError, Page  # noqa: E402
from main import extract_books, validate  # noqa: E402
from models import Book, canonical_url  # noqa: E402
from parser import parse_book, parse_catalogue  # noqa: E402

FIXTURES = HERE / "fixtures"
CATALOGUE_URL = "https://books.toscrape.com/catalogue/page-1.html"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def raw_record(**overrides) -> dict:
    """A valid raw record (what parse_book + main produce), with optional changes."""
    record = {
        "title": "The Fixture Book",
        "product_url": "https://books.toscrape.com/catalogue/the-fixture-book_1/index.html",
        "price_text": "£12.50",
        "availability_text": "In stock (3 available)",
        "rating_text": "Four",
        "description": None,
        "source_page": CATALOGUE_URL,
        "fetched_at": "2026-12-20T13:46:05Z",
    }
    record.update(overrides)
    return record


class PriceNormalization(unittest.TestCase):
    def test_price_text_becomes_float_and_text_is_kept(self):
        book = Book(**raw_record(price_text="£51.77"))
        self.assertEqual(book.price_gbp, 51.77)
        self.assertEqual(book.price_text, "£51.77")

    def test_price_comes_from_product_area_not_the_info_table(self):
        # The fixture's table holds £99.99 / £0.00 traps; the real price is £12.50.
        self.assertEqual(parse_book(fixture("book-no-description.html"))["price_text"], "£12.50")

    def test_unreadable_price_is_rejected_not_guessed(self):
        for bad in ["Call for price", "12.50", "£", "£-3.00", ""]:
            with self.subTest(price_text=bad), self.assertRaises(ValueError):
                Book(**raw_record(price_text=bad))


class RelativeToAbsoluteUrls(unittest.TestCase):
    def test_book_and_next_links_become_absolute(self):
        book_urls, next_url = parse_catalogue(fixture("catalogue-relative-links.html"), CATALOGUE_URL)
        self.assertEqual(book_urls[0], "https://books.toscrape.com/catalogue/first-book_1/index.html")
        self.assertEqual(book_urls[1], "https://books.toscrape.com/catalogue/second-book_2/index.html")
        self.assertEqual(next_url, "https://books.toscrape.com/catalogue/page-2.html")

    def test_last_page_has_no_next_link(self):
        html = b'<ul class="pager"><li class="previous"><a href="page-2.html">previous</a></li></ul>'
        self.assertEqual(parse_catalogue(html, CATALOGUE_URL), ([], None))


class MissingDescriptionAndWhitespace(unittest.TestCase):
    def setUp(self):
        self.fields = parse_book(fixture("book-no-description.html"))

    def test_missing_description_is_none(self):
        self.assertIsNone(self.fields["description"])
        self.assertIsNone(Book(**raw_record(description=None)).description)

    def test_extra_whitespace_is_collapsed(self):
        self.assertEqual(self.fields["title"], "The Fixture Book")
        self.assertEqual(self.fields["availability_text"], "In stock (3 available)")
        self.assertEqual(self.fields["rating_text"], "Four")

    def test_whitespace_fixture_validates_cleanly(self):
        book = Book(**raw_record(**self.fields))
        self.assertEqual((book.price_gbp, book.rating, book.in_stock, book.stock_count), (12.5, 4, True, 3))


class DuplicateUrls(unittest.TestCase):
    def test_canonical_url_drops_query_and_fragment(self):
        self.assertEqual(
            canonical_url("HTTP://Books.ToScrape.com/catalogue/x_1/index.html?ref=dup#top"),
            "https://books.toscrape.com/catalogue/x_1/index.html",
        )

    def test_catalogue_duplicate_maps_to_one_identity(self):
        book_urls, _ = parse_catalogue(fixture("catalogue-relative-links.html"), CATALOGUE_URL)
        self.assertEqual(len(book_urls), 3)
        self.assertEqual(len({canonical_url(u) for u in book_urls}), 2)

    def test_validate_keeps_one_copy_and_reports_the_duplicate(self):
        url = raw_record()["product_url"]
        valid, errors = validate([raw_record(), raw_record(product_url=url + "?again=1")])
        self.assertEqual(len(valid), 1)
        self.assertEqual(errors[0]["reason"], "duplicate of a book already saved")


class MalformedPage(unittest.TestCase):
    def test_parser_refuses_a_page_without_product_area(self):
        with self.assertRaises(ValueError):
            parse_book(fixture("book-malformed.html"))

    def test_malformed_page_is_reported_and_the_run_goes_on(self):
        pages = {
            "https://books.toscrape.com/catalogue/good_1/index.html": fixture("book-no-description.html"),
            "https://books.toscrape.com/catalogue/broken_2/index.html": fixture("book-malformed.html"),
        }

        class FakeFetcher:
            def get(self, url):
                if url not in pages:
                    raise FetchError(url, "HTTP 404", 404)
                return Page(url, pages[url], True, "2026-12-20T13:46:05Z")

        books = {url: CATALOGUE_URL for url in pages}
        books["https://books.toscrape.com/catalogue/missing_3/index.html"] = CATALOGUE_URL
        failed: list[dict] = []
        records = extract_books(FakeFetcher(), books, failed)

        self.assertEqual([r["title"] for r in records], ["The Fixture Book"])
        self.assertEqual(sorted(f["stage"] for f in failed), ["detail", "parse"])


if __name__ == "__main__":
    unittest.main()
