"""HTML extraction: turns saved pages into raw values. No network access here.

Selectors aim at the specific part of the page we need, never "the first thing
that looks right" in the whole document.
"""

from urllib.parse import urljoin

from bs4 import BeautifulSoup


def parse_catalogue(html: bytes, page_url: str) -> tuple[list[str], str | None]:
    """Return (absolute book URLs on this catalogue page, absolute URL of the next page or None).

    Links on the page are relative ("a-light-in-the-attic_1000/index.html"); urljoin
    resolves them against the page's own URL, never by gluing strings together.
    """
    soup = BeautifulSoup(html, "html.parser")
    book_urls = [
        urljoin(page_url, a["href"])
        for a in soup.select("article.product_pod h3 > a[href]")
    ]
    next_link = soup.select_one("ul.pager li.next > a[href]")
    next_url = urljoin(page_url, next_link["href"]) if next_link else None
    return book_urls, next_url


def _text(node) -> str | None:
    """Visible text of a node with whitespace collapsed, or None if the node is missing."""
    if node is None:
        return None
    text = " ".join(node.get_text(" ", strip=True).split())
    return text or None


def parse_book(html: bytes) -> dict[str, str | None]:
    """Extract the raw (still messy) fields from one book detail page.

    Every selector starts from the product area (article.product_page > div.product_main),
    not the whole document: the page also has a product-information table with three
    more "£" values, and "the first price on the page" would be a trap waiting to spring.
    Missing values come back as None; nothing is invented.
    """
    soup = BeautifulSoup(html, "html.parser")
    product = soup.select_one("article.product_page div.product_main")
    if product is None:
        raise ValueError("no product area (article.product_page div.product_main) on this page")

    rating = product.select_one("p.star-rating")
    rating_words = [c for c in (rating.get("class", []) if rating else []) if c != "star-rating"]

    # The description is the <p> right after the "Product Description" header, if the book has one.
    header = soup.select_one("article.product_page #product_description")
    description = header.find_next_sibling("p") if header else None

    return {
        "title": _text(product.select_one("h1")),
        "price_text": _text(product.select_one("p.price_color")),
        "availability_text": _text(product.select_one("p.availability")),
        "rating_text": rating_words[0] if rating_words else None,
        "description": _text(description),
    }
