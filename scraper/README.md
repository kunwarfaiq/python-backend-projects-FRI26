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
