Write a Python scraper for https://books.toscrape.com (a sandbox site made for scraping practice). Use requests and BeautifulSoup, and Pydantic for validation.

- Scrape only the first 3 catalogue pages (https://books.toscrape.com/catalogue/page-1.html, page-2, page-3), 20 books each, and visit every book's detail page (60 books).
- For each book extract: title, product_url, price_text, availability_text, rating_text, description (null if the book has none), source_page (the catalogue page it was found on) and fetched_at (UTC timestamp).
- Clean the data: add price_gbp, a float parsed from the price text.
- Validate every record with a Pydantic model before saving. Valid records go to output/books.json; records that fail go to errors.json with the reason.
- Be polite: send a User-Agent that identifies the scraper, use a 10 second timeout, wait at least 0.5 s between requests, and check the status code.
- Cache downloaded pages on disk so running it again doesn't download them again.
- No duplicates: running it twice must still give exactly 60 books.
- If a page fails, log it and continue; one bad page must not crash the run. Retry failed requests once.
- At the end write output/run-report.json with pages fetched, cache hits, valid and invalid records, failed pages and the run duration.

One file, scraper.py, run with `python scraper.py`.
