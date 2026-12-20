# The polite scraper (A9)

A small, polite scraping pipeline: it downloads the first three catalogue pages of **Books to Scrape**, visits every book page, and turns messy HTML into clean, schema-checked JSON. A broken page doesn't crash the run, and every run ends with an honest report.

**Pipeline:** classify → fetch (with a cache) → extract → normalize → validate → store → report.

---

## Target classification

| Question | Answer |
|----------|--------|
| **Which site?** | [books.toscrape.com](https://books.toscrape.com), the "Books" sandbox from [toscrape.com](https://toscrape.com) |
| **Why this site?** | It exists to be scraped. Its homepage, read on 2026-12-20, says: *"Web Scraping Sandbox. Books: A fictional bookstore that desperately wants to be scraped. It's a safe place for beginners learning web scraping and for developers validating their scraping technologies as well."* That sentence is my permission. |
| **How much?** | Only the **first 3 catalogue pages** (20 books each, so 60 book pages), plus those 60 book detail pages. That's 63 pages in total, each fetched once and then served from a local cache. |
| **What data?** | Per book: title, product URL, price, availability, star rating and description, plus provenance (which catalogue page it came from and when it was fetched). No personal data exists on the site and none is collected. |
| **robots.txt** | I requested `https://books.toscrape.com/robots.txt` once on 2026-12-20. It returned **HTTP 404, so no robots file was found**. A missing robots file is *not* permission, just a missing file. The permission comes from the site's own statement above. |
| **Why appropriate here?** | It's a fictional, purpose-built practice sandbox. The scope is small (63 pages), and the scraper identifies itself, waits between requests and caches everything, so the site feels each page at most once. |

**I will not reuse this code on another site without checking its rules and terms first.**

---

## Run it

**Lane: Python** (requests + BeautifulSoup + Pydantic). Needs Python 3.10+. From the `scraper/` folder:

```bash
pip install -r requirements.txt
python src/main.py
```

That one command writes three files to `output/`:

| File | What's in it |
|------|--------------|
| [`output/books.json`](output/books.json) | The valid books (60), checked against the schema below |
| [`output/errors.json`](output/errors.json) | Records that failed validation, each with the reason (empty on a clean run) |
| [`output/run-report.json`](output/run-report.json) | What happened during the run (see below) |

Running it again reads every page from `cache/` (git-ignored) and sends **zero** requests. Because a cached page keeps the time it was really downloaded, `books.json` comes out byte-for-byte identical on every rerun.

## Layout

```
scraper/
├── src/
│   ├── main.py      # the pipeline: discover → extract → validate → write → report
│   ├── fetcher.py   # polite HTTP + cache + one retry
│   ├── parser.py    # BeautifulSoup selectors (catalogue page, book page)
│   └── models.py    # Pydantic schema: raw text → typed, validated book
├── output/          # sample output from a real run (committed)
└── cache/           # raw HTML, one file per page (git-ignored)
```

## Schema

Every record in `books.json` is a `Book` ([`src/models.py`](src/models.py)). Unknown keys are rejected. The original text from the page is kept next to each parsed value, so every number can be traced back to what the site actually said.

| Field | Type | Example | Rule |
|-------|------|---------|------|
| `product_url` | URL | `https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html` | Absolute. Made canonical (https, lower-case host, no `?query`/`#fragment`). This is the **identity**: the same book is saved only once |
| `source_page` | URL | `https://books.toscrape.com/catalogue/page-1.html` | The catalogue page the book was found on |
| `fetched_at` | string | `2026-12-20T13:46:05Z` | ISO-8601 UTC. When the page was really downloaded (not when it was read from the cache) |
| `title` | string | `A Light in the Attic` | Not empty |
| `description` | string or `null` | `It's hard to imagine a world without…` | `null` if the book has no description. Never made up |
| `price_text` | string | `£51.77` | Exactly what the page shows |
| `price_gbp` | float | `51.77` | Parsed from `price_text`, must be > 0. A price we can't read is an **error**, not a guess |
| `availability_text` | string | `In stock (22 available)` | Exactly what the page shows |
| `in_stock` | bool | `true` | From `availability_text`. An unknown message is an error |
| `stock_count` | int or `null` | `22` | The number in brackets, if there is one |
| `rating_text` | string | `Three` | The star-rating class word on the page |
| `rating` | int | `3` | `One`…`Five` → 1–5. Anything else is an error |

Selectors start from the product area (`article.product_page div.product_main`), not the whole page. The book page also has an information table with three more `£` prices (excl. tax, incl. tax, tax), so "the first price on the page" would be a trap.

## Politeness rules

| Rule | How |
|------|-----|
| Say who we are | User-Agent `FlyRankInternshipA9/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)` |
| Go slowly | At least **0.6 s** between real requests (the assignment's floor is 0.5 s). The cold run below took 60 s for 63 pages |
| Never hang | 10 s timeout on every request |
| Only trust 200 | Any other status is a failed page, never HTML to parse |
| Retry with care | **One** retry, after a 2 s pause, only for timeouts, dropped connections and 5xx. 404 and 403 are never retried: asking again won't change the answer, and a 403 means *no* |
| Ask once | Every page is cached on the first download, so development reruns cost the site nothing |
| Stay in scope | 3 catalogue pages, found by following the site's own "next" link. No crawling beyond that |

## Failures and the run report

Each page is handled on its own. If a page can't be fetched (404, timeout…) or parsed, it's logged, added to `failures` in the report, and the run moves on. A record that parses but breaks the schema goes to `errors.json` with the reason.

**Real run report, cold cache** (all 63 pages downloaded, [`output/run-report.json`](output/run-report.json)):

```json
{
  "started_at": "2026-12-20T13:46:01Z",
  "finished_at": "2026-12-20T13:47:01Z",
  "duration_seconds": 60.0,
  "catalogue_pages": 3,
  "book_urls": 60,
  "pages_fetched": 63,
  "cache_hits": 0,
  "retries": 0,
  "valid_records": 60,
  "invalid_records": 0,
  "failed_pages": 0,
  "failures": []
}
```

The same command straight afterwards, warm cache: `"pages_fetched": 0, "cache_hits": 63, "duration_seconds": 3.91`, `valid_records: 60`. No requests were sent.

**Proof that one bad page doesn't sink the run.** I added a book URL that doesn't exist:

```bash
python src/main.py --extra-url https://books.toscrape.com/catalogue/no-such-book_0/index.html
```

The fake URL got HTTP 404, with no retry. The report says `"failed_pages": 1` and `books.json` still has all 60 books ([`output/run-report-failure-test.json`](output/run-report-failure-test.json)):

```json
{
  "started_at": "2026-12-20T13:45:42Z",
  "finished_at": "2026-12-20T13:45:45Z",
  "duration_seconds": 2.83,
  "catalogue_pages": 3,
  "book_urls": 61,
  "pages_fetched": 0,
  "cache_hits": 63,
  "retries": 0,
  "valid_records": 60,
  "invalid_records": 0,
  "failed_pages": 1,
  "failures": [
    {
      "url": "https://books.toscrape.com/catalogue/no-such-book_0/index.html",
      "stage": "detail",
      "reason": "HTTP 404"
    }
  ]
}
```

The retry rules were also checked against a local test server, never against the real site: a 503 that recovers → 2 requests, then success. A permanent 500 or a timeout → 2 requests, then failure. A 404 or 403 → 1 request.

## Why no browser

Everything we need is in the plain HTML the server sends back. The toscrape.com homepage lists this site as **"Requires JavaScript ✘"**, and `requests` + BeautifulSoup got all 8 fields for all 60 books. A headless browser would only add weight and load on the site.

## One known limitation

**The cache never expires.** Once a page is in `cache/`, the scraper keeps using that copy, so if the site changed a price tomorrow, a rerun would still report today's. That's right for development (zero load on the site) but wrong for tracking changes. To get fresh data you have to delete `cache/` by hand. The fix would be a maximum cache age, or conditional requests (`If-Modified-Since`).

## Ethics note

- **Use the official API if there is one.** An API is the owner's invitation: it is stable, it costs them less, and it says what you may take. Scraping HTML is the fallback, not the first choice. Books to Scrape has no API and openly asks to be scraped.
- **Never get around a login, a paywall or a block.** If a site asks who you are, charges for the page, or answers with a 403 or a CAPTCHA, that is a "no", not a puzzle. This scraper never retries a 403.
- **Collect only what you need.** Eight fields from 63 pages, no personal data, every page fetched once and cached, slowly, with a User-Agent saying who I am. A missing robots.txt is not permission. Real sites have terms and rate limits that must be read *before* any code is written.
