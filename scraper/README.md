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

## Bonus: AI vs me

I wrote a prompt from memory, had an AI generate the same scraper **in quarantine** in [`ai-version/a9-scraper/`](../ai-version/a9-scraper/), and ran my own checkpoints against it. Then I improved the prompt and regenerated once. My hand-built scraper in `scraper/` is the submission and was never touched.

To compare fairly, I wrote [`ai-version/check_scraper.py`](../ai-version/check_scraper.py). It runs any version cold, then checks the records, then reruns it **offline**: a dead proxy makes any real request fail, so a passing rerun provably came from the cache. Last, it breaks one cached book page on purpose and reruns. It sends no traffic beyond each version's own polite cold run.

```bash
python ai-version/check_scraper.py ai-version/a9-scraper/v2 --command "python scraper.py"
```

### Results

| Checkpoint | Mine | AI round 1 | AI round 2 |
|---|---|---|---|
| Cold run finishes, polite (≥ 31.5 s for 63 requests) | ✅ (64 s, see the cold report above) | ✅ 64 s | ✅ 62 s |
| 60 records, 60 unique absolute URLs, 8 raw keys, numeric `price_gbp` | ✅ | ✅ | ✅ |
| `price_text` is what the page says (`£51.77`) | ✅ | ❌ **`Â£51.77` on all 60** | ✅ |
| Rerun works offline (zero requests), no duplicates | ✅ | ✅ | ✅ |
| Rerun keeps `fetched_at` (a cached page wasn't downloaded "now") | ✅ | ❌ **60/60 rewritten** | ✅ |
| One broken cached page: run finishes, 59 survive, report names it | ✅ | ✅ | ✅ |
| **Total** | **15/15** + cold run in README | **15/17** | **17/17** |
| Fields equal to mine across all 60 books | — | ❌ price_text 60, description 40, title 1 differ | ✅ all equal |
| 404 / 403 / 503 against a local test server: requests sent | 1 / 1 / 2 (3 since "retry like a pro") | ❌ **2 / 2 / 2**. Retries 404 and 403, no pause | ✅ 1 / 1 / 2 |

### Three concrete differences

1. **The AI silently corrupted the text.** `books.toscrape.com` sends `Content-Type: text/html` with **no charset**, so `requests` guesses ISO-8859-1. Round 1 used `response.text`. That turned `£` into `Â£` on every price, broke 39 descriptions (*"nôtre, un homme s’engage"* became *"nÃ´tre, un homme sâ\x80\x99engage"*) and one title (*"Shakespeareâ\x80\x99s Globe"*). Nothing crashed and validation passed, because its price parser strips every character that isn't a digit. My scraper caches and parses the **raw bytes**, so BeautifulSoup reads the page's own `<meta charset="utf-8">`. My schema also only accepts a price matching `£<number>`, so an `Â£` price would have been an error, not a silent pass.
2. **Provenance and idempotency.** Round 1 stamps `fetched_at = now()` while building each record, even when the page came from the cache. So every rerun claims all 60 pages were just downloaded, and `books.json` changes on every run. Mine uses the time the page was really downloaded (the cache file's modification time), so a rerun gives a byte-identical file.
3. **What counts as a failure.** Round 1 retries *any* `RequestException`, including 404 and **403** (a 403 means *no*, and asking twice is rude), with no extra pause. Its price is also parsed *before* Pydantic, so a bad price would crash the page into "failed pages" instead of landing in `errors.json` with a reason. Its `errors.json` sits in the folder you start it from, not in `output/`. Round 2 fixed all of these because prompt v2 spelled them out.

### What did the AI do better, and do I understand it?

- **One readable file.** Round 2 does in 258 lines of one `scraper.py` what I split over 4 modules. It's easy to read top to bottom, and I understand every line of it: fetch → parse → schema → run is the same pipeline as mine. The trade-off is that it has no tests, and the single file makes it harder to test the parser on its own.
- **Proper `logging`** with levels and timestamps, where I use a simple `print` helper (plus my JSON fetch log since the retry extra).

### What did my prompt forget to say? (round 1 → round 2)

Round 1's prompt never mentioned **encoding**. I hadn't realised it mattered, because my code happened to use bytes from Stage 1. It also never said what `fetched_at` means for a cached page, **which** failures to retry, that price parsing belongs *inside* the schema, to follow the site's own "next" link, what makes two URLs "the same book", or where `errors.json` goes. Every one of those became a line in prompt v2, and round 2 got all of them right. What round 2 still doesn't have, because I didn't ask: `in_stock`/`stock_count`, rejecting unknown keys, tests, and the extras.

<details>
<summary><b>My prompt, round 1</b> (<a href="../ai-version/a9-scraper/prompt-v1.md">prompt-v1.md</a>)</summary>

> Write a Python scraper for https://books.toscrape.com (a sandbox site made for scraping practice). Use requests and BeautifulSoup, and Pydantic for validation.
>
> - Scrape only the first 3 catalogue pages (https://books.toscrape.com/catalogue/page-1.html, page-2, page-3), 20 books each, and visit every book's detail page (60 books).
> - For each book extract: title, product_url, price_text, availability_text, rating_text, description (null if the book has none), source_page (the catalogue page it was found on) and fetched_at (UTC timestamp).
> - Clean the data: add price_gbp, a float parsed from the price text.
> - Validate every record with a Pydantic model before saving. Valid records go to output/books.json; records that fail go to errors.json with the reason.
> - Be polite: send a User-Agent that identifies the scraper, use a 10 second timeout, wait at least 0.5 s between requests, and check the status code.
> - Cache downloaded pages on disk so running it again doesn't download them again.
> - No duplicates: running it twice must still give exactly 60 books.
> - If a page fails, log it and continue; one bad page must not crash the run. Retry failed requests once.
> - At the end write output/run-report.json with pages fetched, cache hits, valid and invalid records, failed pages and the run duration.
>
> One file, scraper.py, run with `python scraper.py`.

</details>

<details>
<summary><b>My prompt, round 2</b> (<a href="../ai-version/a9-scraper/prompt-v2.md">prompt-v2.md</a>)</summary>

> Write a Python scraper for https://books.toscrape.com (a sandbox site made for scraping practice). Use requests and BeautifulSoup, and Pydantic for validation.
>
> Scope and fields
> - Start at https://books.toscrape.com/catalogue/page-1.html and follow the page's own "next" link (ul.pager li.next a); stop after 3 catalogue pages. Visit every book's detail page (60 books).
> - For each book extract: title, product_url, price_text, availability_text, rating_text, description (null if the book has none, never an empty string or a guess), source_page (the catalogue page it was found on) and fetched_at.
> - fetched_at is when the page was really downloaded, ISO-8601 UTC ending in "Z". For a page read from the cache, use the time it was originally downloaded (the cache file's modification time), not the time of the current run.
> - Read the detail-page fields only from inside the product area (article.product_page div.product_main); the page has other £ values in a table further down.
>
> Encoding (important)
> - The site's Content-Type header has no charset, so `response.text` decodes it as ISO-8859-1 and turns "£" into "Â£" and "’" into "â€™". Never use response.text: cache and parse the raw bytes (`response.content`) and let BeautifulSoup read the page's own <meta charset="utf-8">. price_text must be exactly what the page shows, e.g. "£51.77".
>
> Cleaning and validation
> - Add price_gbp (float > 0) and rating (int 1-5 from One..Five). Do the parsing inside the Pydantic model, so a price or rating that cannot be read makes validation fail with a reason instead of crashing.
> - Identity is the canonical product URL: absolute, https, lower-case host, no query string or fragment. The same book is stored once.
> - Valid records go to output/books.json; records that fail validation go to output/errors.json as {product_url, reason}. A rerun on the same cached pages must produce an identical books.json.
>
> Politeness
> - User-Agent "BooksToScrapeScraper/1.0 (+https://github.com/kunwarfaiq/python-backend-projects-FRI26)", 10 s timeout, at least 0.6 s between real requests, and only a 200 counts as success.
> - Cache every successful page as raw bytes in cache/ (next to scraper.py, not the current folder), one readable file name per URL path. Never cache an error page. Rerunning must send zero requests.
> - Retry once, after 2 s, only for timeouts, connection errors and 5xx. Never retry 404 or 403.
>
> Failures and report
> - Handle every page on its own: a page that cannot be fetched or parsed is logged, recorded with its URL, stage (catalogue/detail/parse) and reason, and the run continues.
> - Write output/run-report.json: started_at, finished_at, duration_seconds, catalogue_pages, book_urls, pages_fetched, cache_hits, retries, valid_records, invalid_records, failed_pages (a count) and failures (the list).
>
> One file, scraper.py, run with `python scraper.py`. Paths must work no matter which folder it is started from.

</details>

## Ethics note

- **Use the official API if there is one.** An API is the owner's invitation: it is stable, it costs them less, and it says what you may take. Scraping HTML is the fallback, not the first choice. Books to Scrape has no API and openly asks to be scraped.
- **Never get around a login, a paywall or a block.** If a site asks who you are, charges for the page, or answers with a 403 or a CAPTCHA, that is a "no", not a puzzle. This scraper never retries a 403.
- **Collect only what you need.** Eight fields from 63 pages, no personal data, every page fetched once and cached, slowly, with a User-Agent saying who I am. A missing robots.txt is not permission. Real sites have terms and rate limits that must be read *before* any code is written.
