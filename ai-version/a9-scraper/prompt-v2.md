Write a Python scraper for https://books.toscrape.com (a sandbox site made for scraping practice). Use requests and BeautifulSoup, and Pydantic for validation.

Scope and fields
- Start at https://books.toscrape.com/catalogue/page-1.html and follow the page's own "next" link (ul.pager li.next a); stop after 3 catalogue pages. Visit every book's detail page (60 books).
- For each book extract: title, product_url, price_text, availability_text, rating_text, description (null if the book has none, never an empty string or a guess), source_page (the catalogue page it was found on) and fetched_at.
- fetched_at is when the page was really downloaded, ISO-8601 UTC ending in "Z". For a page read from the cache, use the time it was originally downloaded (the cache file's modification time), not the time of the current run.
- Read the detail-page fields only from inside the product area (article.product_page div.product_main); the page has other £ values in a table further down.

Encoding (important)
- The site's Content-Type header has no charset, so `response.text` decodes it as ISO-8859-1 and turns "£" into "Â£" and "’" into "â€™". Never use response.text: cache and parse the raw bytes (`response.content`) and let BeautifulSoup read the page's own <meta charset="utf-8">. price_text must be exactly what the page shows, e.g. "£51.77".

Cleaning and validation
- Add price_gbp (float > 0) and rating (int 1-5 from One..Five). Do the parsing inside the Pydantic model, so a price or rating that cannot be read makes validation fail with a reason instead of crashing.
- Identity is the canonical product URL: absolute, https, lower-case host, no query string or fragment. The same book is stored once.
- Valid records go to output/books.json; records that fail validation go to output/errors.json as {product_url, reason}. A rerun on the same cached pages must produce an identical books.json.

Politeness
- User-Agent "BooksToScrapeScraper/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)", 10 s timeout, at least 0.6 s between real requests, and only a 200 counts as success.
- Cache every successful page as raw bytes in cache/ (next to scraper.py, not the current folder), one readable file name per URL path. Never cache an error page. Rerunning must send zero requests.
- Retry once, after 2 s, only for timeouts, connection errors and 5xx. Never retry 404 or 403.

Failures and report
- Handle every page on its own: a page that cannot be fetched or parsed is logged, recorded with its URL, stage (catalogue/detail/parse) and reason, and the run continues.
- Write output/run-report.json: started_at, finished_at, duration_seconds, catalogue_pages, book_urls, pages_fetched, cache_hits, retries, valid_records, invalid_records, failed_pages (a count) and failures (the list).

One file, scraper.py, run with `python scraper.py`. Paths must work no matter which folder it is started from.
