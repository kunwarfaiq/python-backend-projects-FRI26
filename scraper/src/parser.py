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
