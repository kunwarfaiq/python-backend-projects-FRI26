"""Stretch: what does a browser cost? (A9)

quotes.toscrape.com/js/ builds its quote elements with JavaScript in the browser, so the HTML
the server sends has no <div class="quote"> at all. We load that one page twice:

1. plain HTTP (requests): fast and light, but finds 0 quote elements. (The quote text *is*
   in the source, as a JavaScript array in a <script> tag; the browser turns it into HTML.
   Reading that array directly is the no-browser way, and next week's topic.);
2. a real headless browser (Playwright driving the Edge already installed on Windows):
   finds the quotes, at a price.

Time is wall-clock for the whole load. Memory is the resident memory (RSS) of the browser's
own processes for Playwright, and the growth of this Python process for requests.

Run from the scraper/ folder (needs `pip install playwright psutil`; no browser download,
it uses Microsoft Edge via channel="msedge"):
    python extras/browser_cost.py
"""

import os
import sys
import time
from pathlib import Path

import psutil
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from fetcher import TIMEOUT, USER_AGENT  # noqa: E402  - same honest identity as the scraper

URL = "https://quotes.toscrape.com/js/"
MB = 1024 * 1024


def rss(pids) -> int:
    total = 0
    for pid in pids:
        try:
            total += psutil.Process(pid).memory_info().rss
        except psutil.Error:
            pass
    return total


def plain_http() -> dict:
    me = psutil.Process(os.getpid())
    before = me.memory_info().rss
    started = time.perf_counter()
    resp = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    resp.raise_for_status()
    quotes = BeautifulSoup(resp.content, "html.parser").select("div.quote")
    return {
        "seconds": time.perf_counter() - started,
        "memory_mb": (me.memory_info().rss - before) / MB,
        "quotes": len(quotes),
        "bytes": len(resp.content),
        "quote_in_source": b'class="quote"' in resp.content,
        "data_in_script": b"var data = [" in resp.content,
    }


def headless_browser() -> dict:
    me = psutil.Process(os.getpid())
    started = time.perf_counter()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(user_agent=USER_AGENT)
        page.goto(URL, timeout=TIMEOUT * 1000)
        page.wait_for_selector("div.quote", timeout=TIMEOUT * 1000)
        quotes = page.locator("div.quote").count()
        elapsed = time.perf_counter() - started
        # every process started under this script except Python itself = the Playwright driver + Edge
        children = [p.pid for p in me.children(recursive=True)]
        memory = rss(children)
        browser.close()
    return {"seconds": elapsed, "memory_mb": memory / MB, "quotes": quotes, "processes": len(children)}


def main() -> None:
    plain = plain_http()
    time.sleep(1)  # polite gap between the two loads
    browser = headless_browser()
    print(f"plain HTTP : {plain['seconds']:.2f} s, +{plain['memory_mb']:.1f} MB, "
          f"{plain['quotes']} quotes found ({plain['bytes']:,} bytes; "
          f"'class=\"quote\"' in raw source: {plain['quote_in_source']}; "
          f"quote data inside a <script> as 'var data = [...]': {plain['data_in_script']})")
    print(f"browser    : {browser['seconds']:.2f} s, {browser['memory_mb']:.0f} MB across "
          f"{browser['processes']} processes, {browser['quotes']} quotes found")
    print(f"ratio      : browser took {browser['seconds'] / plain['seconds']:.0f}x the time")


if __name__ == "__main__":
    main()
