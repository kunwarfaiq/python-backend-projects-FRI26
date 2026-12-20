"""The polite scraper (A9): entry point.

Target: https://books.toscrape.com, a sandbox built for scraping practice
(see "Target classification" in ../README.md). Scope: the first 3 catalogue pages.

Run from the scraper/ folder:  python src/main.py
"""

from pathlib import Path

from fetcher import FetchError, PoliteFetcher, cache_name

ROOT = Path(__file__).resolve().parent.parent      # the scraper/ folder
CACHE_DIR = ROOT / "cache"

BASE_URL = "https://books.toscrape.com/"
START_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3


def main() -> None:
    fetcher = PoliteFetcher(CACHE_DIR)
    try:
        html, from_cache = fetcher.get(START_URL)
    except FetchError as exc:
        print(f"FAILED     {exc}")
        return
    label = "CACHE HIT" if from_cache else "FETCH"
    print(f"{label:<10} {len(html):>7,} bytes  {START_URL}  ->  cache/{cache_name(START_URL)}")


if __name__ == "__main__":
    main()
