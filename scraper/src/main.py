"""The polite scraper (A9): entry point.

Target: https://books.toscrape.com, a sandbox built for scraping practice
(see "Target classification" in ../README.md). Scope: the first 3 catalogue pages.

Run from the scraper/ folder:  python src/main.py
"""

BASE_URL = "https://books.toscrape.com/"
MAX_CATALOGUE_PAGES = 3


def main() -> None:
    print(f"Target: {BASE_URL} (first {MAX_CATALOGUE_PAGES} catalogue pages)")
    print("Stage 0: target classified; fetching starts in Stage 1.")


if __name__ == "__main__":
    main()
