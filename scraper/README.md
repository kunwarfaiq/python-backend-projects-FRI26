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

That one command writes everything to `output/`:

| File | What's in it |
|------|--------------|
| [`output/books.json`](output/books.json) | The valid books (60), checked against the schema below |
| [`output/errors.json`](output/errors.json) | Records that failed validation, each with the reason (empty on a clean run) |
| [`output/run-report.json`](output/run-report.json) | What happened during the run (see below) |
| [`output/books.csv`](output/books.csv) | *Extra:* the same 60 books as CSV |
| [`output/state.json`](output/state.json) | *Extra:* one hash per book, so the next run can say what changed |
| [`output/fetch-log.jsonl`](output/fetch-log.jsonl) | *Extra:* one JSON line per request attempt or cache hit (url, status, attempt) |
| [`output/dashboard.html`](output/dashboard.html) | *Extra:* a one-page local dashboard. Download it and open it in a browser |

Running it again reads every page from `cache/` (git-ignored) and sends **zero** requests. Because a cached page keeps the time it was really downloaded, `books.json` comes out byte-for-byte identical on every rerun.

Tests (no network needed, 23 tests):

```bash
python -m unittest discover -s tests -v
```

## Layout

```
scraper/
├── src/
│   ├── main.py       # the pipeline: discover → extract → validate → write → report
│   ├── fetcher.py    # polite HTTP + cache + retry rules + fetch log
│   ├── parser.py     # BeautifulSoup selectors (catalogue page, book page)
│   ├── models.py     # Pydantic schema: raw text → typed, validated book
│   ├── exports.py    # extra: CSV + change detection
│   └── dashboard.py  # extra: output/dashboard.html
├── tests/            # unit tests + fixtures/ (small saved HTML pages)
├── extras/           # stretch: browser_cost.py
├── output/           # sample output from a real run (committed)
└── cache/            # raw HTML, one file per page (git-ignored)
```

## Schema

Every record in `books.json` is a `Book` ([`src/models.py`](src/models.py)). Unknown keys are rejected. The original text from the page is kept next to each parsed value, so every number can be traced back to what the site actually said.

| Field | Type | Example | Rule |
|-------|------|---------|------|
| `product_url` | URL | `https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html` | Absolute. Made canonical (https, lower-case host, no `?query`/`#fragment`). This is the **identity**: the same book is saved only once |
| `source_page` | URL | `https://books.toscrape.com/catalogue/page-1.html` | The catalogue page the book was found on |
| `fetched_at` | string | `2026-12-20T14:06:53Z` | ISO-8601 UTC. When the page was really downloaded (not when it was read from the cache) |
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
| Go slowly | At least **0.6 s** between real requests (the assignment's floor is 0.5 s). The cold run below took 64 s for 63 pages |
| Never hang | 10 s timeout on every request |
| Only trust 200 | Any other status is a failed page, never HTML to parse |
| Retry with care | Only timeouts, dropped connections, 429 and 5xx are retried, at most **3 attempts** in total. The waits double each time (1 s, 2 s) plus up to 0.5 s of randomness, so clients don't retry in lock-step. A server's `Retry-After` header wins over our own guess, and if it asks for more than 60 s we give up rather than hang. 404 and 403 are never retried: asking again won't change the answer, and a 403 means *no*. *(Stage 5 had one retry. Upgraded in the "retry like a pro" extra.)* |
| Ask once | Every page is cached on the first download, so development reruns cost the site nothing |
| Stay in scope | 3 catalogue pages, found by following the site's own "next" link. No crawling beyond that |

## Failures and the run report

Each page is handled on its own. If a page can't be fetched (404, timeout…) or parsed, it's logged, added to `failures` in the report, and the run moves on. A record that parses but breaks the schema goes to `errors.json` with the reason.

**Real run report, cold cache** (all 63 pages downloaded, [`output/run-report.json`](output/run-report.json)). The only edit is the 60-URL `new_urls` list, shortened:

```json
{
  "started_at": "2026-12-20T14:06:49Z",
  "finished_at": "2026-12-20T14:07:53Z",
  "duration_seconds": 63.88,
  "catalogue_pages": 3,
  "book_urls": 60,
  "pages_fetched": 63,
  "cache_hits": 0,
  "retries": 0,
  "valid_records": 60,
  "invalid_records": 0,
  "failed_pages": 0,
  "failures": [],
  "changes_since_last_run": {
    "first_run": true,
    "new": 60,
    "changed": 0,
    "unchanged": 0,
    "gone": 0,
    "new_urls": [
      "… 60 URLs, shortened here, full list in output/run-report.json …"
    ],
    "changed_urls": [],
    "gone_urls": []
  }
}
```

The same command straight afterwards, warm cache: `"pages_fetched": 0, "cache_hits": 63, "duration_seconds": 4.44`, `"valid_records": 60`, changes `new=0 changed=0 unchanged=60 gone=0`. No requests were sent.

**Proof that one bad page doesn't sink the run.** I added a book URL that doesn't exist:

```bash
python src/main.py --extra-url https://books.toscrape.com/catalogue/no-such-book_0/index.html
```

The fake URL got HTTP 404, with no retry. The report says `"failed_pages": 1` and `books.json` still has all 60 books ([`output/run-report-failure-test.json`](output/run-report-failure-test.json)). The fetch log line for it ([`output/fetch-log-failure-test.jsonl`](output/fetch-log-failure-test.jsonl)) reads `"status": 404, "outcome": "gave_up", "why": "not retryable"`.

```json
{
  "started_at": "2026-12-20T14:08:19Z",
  "finished_at": "2026-12-20T14:08:23Z",
  "duration_seconds": 3.94,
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
  ],
  "changes_since_last_run": {
    "first_run": false,
    "new": 0,
    "changed": 0,
    "unchanged": 60,
    "gone": 0,
    "new_urls": [],
    "changed_urls": [],
    "gone_urls": []
  }
}
```

The retry rules are tested against a local test server, never the real site ([`tests/test_retry.py`](tests/test_retry.py)):

| The test server answers | Requests made | Result |
|---|---|---|
| 503 once, then 200 | 2 | page saved |
| 500 every time / too slow (timeout) | 3 | failed page |
| 429 with `Retry-After: 0`, then 200 | 2 | page saved; the log says the wait came from `Retry-After` |
| 503 with `Retry-After: 3600` | 1 | gave up straight away instead of hanging for an hour |
| 404 / 403 | 1 | failed page, never retried |

## Why no browser

Everything we need is in the plain HTML the server sends back. The toscrape.com homepage lists this site as **"Requires JavaScript ✘"**, and `requests` + BeautifulSoup got all 8 fields for all 60 books. A headless browser would only add weight and load on the site. The browser-cost stretch goal below measures how much.

## One known limitation

**The cache never expires.** Once a page is in `cache/`, the scraper keeps using that copy, so if the site changed a price tomorrow, a rerun would still report today's. That's right for development (zero load on the site) but wrong for tracking changes. To get fresh data you have to delete `cache/` by hand. The fix would be a maximum cache age, or conditional requests (`If-Modified-Since`).

## Extras and stretch goals

All optional. Each one has its own commit (`Extras: …` / `Stretch: …`).

**Selector fixtures + parser tests** ([`tests/`](tests/), 23 tests, no network). Three small saved pages in [`tests/fixtures/`](tests/fixtures/): a book with **no description and messy whitespace** (plus £99.99 decoys in the info table), a catalogue page with **relative and duplicate links**, and a **broken page** whose layout changed. The tests cover price normalization, relative→absolute URLs, a missing description becoming `null`, duplicate URLs, and the broken page (the parser refuses it, and the run logs it and carries on). Also tested: CSV flattening, change detection and every retry rule.

**CSV export** ([`output/books.csv`](output/books.csv)). Same columns and order as the schema. Flattened, because CSV has no types:
- `null` (no description / no stock count) becomes an **empty cell**, so `null` and `""` can't be told apart;
- `true`/`false` become the text `"true"`/`"false"`;
- numbers become text (`51.77` → `"51.77"`). Descriptions with commas or quotes are quoted by the `csv` module and survive the round trip.

**Changed since last run** ([`src/exports.py`](src/exports.py)). Each book is hashed (sha256 of its content, without `fetched_at`, because downloading a book again doesn't change it). The hashes go into `output/state.json`, and the next run compares against them. Real runs: first run `new=60`, rerun `unchanged=60`. To prove the other counts, I edited `state.json` by hand (changed one hash, deleted one entry, added a book that no longer exists). The next run reported **`new=1 changed=1 unchanged=58 gone=1`**, naming the right URLs, and the run after that was back to `unchanged=60`.

**Tiny dashboard** ([`src/dashboard.py`](src/dashboard.py) → `output/dashboard.html`). One static page with no JavaScript and no internet needed: record count, price range and spread, ratings, in-stock count, failures, the last run, and when the data was last fresh. Below is the fake-URL run (light and dark mode both supported):

![Dashboard after the fake-URL run](docs/dashboard-failure-test.png)

**Retry like a pro** ([`src/fetcher.py`](src/fetcher.py)). Exponential backoff with jitter, `Retry-After` respected, at most 3 attempts, plus a structured log ([`output/fetch-log.jsonl`](output/fetch-log.jsonl)) with one line per attempt:

```json
{"time": "2026-12-20T14:06:51Z", "url": "https://books.toscrape.com/catalogue/page-1.html", "attempt": 1, "status": 200, "outcome": "ok", "elapsed_ms": 1625}
```

**Browser cost comparison** ([`extras/browser_cost.py`](extras/browser_cost.py)). It loads `quotes.toscrape.com/js/` once with plain `requests` and once with Playwright driving headless Microsoft Edge (`pip install playwright psutil`; it uses the Edge already on Windows, no browser download). Two runs on my machine:

| | Time | Memory | Quotes found |
|---|---|---|---|
| Plain HTTP | 1.44 s / 1.45 s | +5–6 MB (this Python process) | **0**. The page has no `<div class="quote">` |
| Headless Edge | 9.03 s (cold) / 3.68 s (warm) | **~500 MB** across 10 browser processes | 10 |

That's roughly **3–6× the time and ~100× the memory** for one page. Books to Scrape sends its data as HTML, so the core assignment needed none of that. One honest catch: the JS page's quotes *are* in the raw source, as a JavaScript array (`var data = [...]`) inside a `<script>` tag. The browser just turns that array into HTML. Reading the array directly would get the quotes with no browser at all, which is next week's assignment (A16).

**Not done:**
- *Background execution* builds on A7, which isn't part of this repo.
- *AI enrichment with Ollama* needs a local Ollama install and a multi-GB model download, which this machine doesn't have yet.

## Ethics note

- **Use the official API if there is one.** An API is the owner's invitation: it is stable, it costs them less, and it says what you may take. Scraping HTML is the fallback, not the first choice. Books to Scrape has no API and openly asks to be scraped.
- **Never get around a login, a paywall or a block.** If a site asks who you are, charges for the page, or answers with a 403 or a CAPTCHA, that is a "no", not a puzzle. This scraper never retries a 403.
- **Collect only what you need.** Eight fields from 63 pages, no personal data, every page fetched once and cached, slowly, with a User-Agent saying who I am. A missing robots.txt is not permission. Real sites have terms and rate limits that must be read *before* any code is written.
