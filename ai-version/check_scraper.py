"""Run the A9 checkpoints against any scraper version (mine or an AI's).

    python check_scraper.py <version_dir> --command "python scraper.py" --books output/books.json [--keep-cache]

What it does:
1. (cold) deletes the version's cache/ and runs it once: real, polite requests to books.toscrape.com.
   --keep-cache skips this (used for my own version, whose cold run is already in its README).
2. checks books.json: 60 records, unique absolute URLs, 8 raw keys + numeric price_gbp,
   price_text really says "£...", price_gbp matches it, fetched_at is ISO UTC.
3. reruns it OFFLINE: HTTP(S)_PROXY points at a dead port, so any real request fails.
   Passing means the rerun came entirely from the cache. Checks: still 60, no duplicates,
   fetched_at not rewritten (a cached page was not downloaded "now").
4. breaks one cached book page on purpose, reruns offline: the run must finish, keep the
   other 59 and name the broken page in its report. The page is restored afterwards.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

BOOK_MARKER = b"<h1>A Light in the Attic</h1>"
DEAD_PROXY = "http://127.0.0.1:9"
RAW_KEYS = ["title", "product_url", "price_text", "availability_text", "rating_text",
            "description", "source_page", "fetched_at"]
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|\+00:00)$")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    return ok


def run(cmd: str, cwd: Path, offline: bool) -> tuple[int, float, str]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if offline:
        env.update(HTTP_PROXY=DEAD_PROXY, HTTPS_PROXY=DEAD_PROXY, http_proxy=DEAD_PROXY, https_proxy=DEAD_PROXY)
    started = time.monotonic()
    proc = subprocess.run(shlex.split(cmd), cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=600)
    return proc.returncode, time.monotonic() - started, proc.stdout + proc.stderr


def load_books(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def find_cached_book(root: Path, books_path: Path) -> Path | None:
    for path in root.rglob("*"):
        if path.is_file() and path.suffix not in (".json", ".py", ".md", ".csv", ".jsonl") and path.stat().st_size < 200_000:
            if BOOK_MARKER in path.read_bytes():
                return path
    return None


def check_records(books: list[dict]) -> None:
    urls = [b.get("product_url") for b in books]
    check("books.json holds exactly 60 records", len(books) == 60, f"{len(books)}")
    check("60 unique product URLs, all absolute https",
          len(set(urls)) == 60 and all(str(u).startswith("https://books.toscrape.com/") for u in urls),
          f"{len(set(urls))} unique")
    missing = sorted({k for b in books for k in RAW_KEYS if k not in b})
    check("every record has the 8 raw keys", not missing and bool(books), f"missing: {missing}" if missing else "")
    check("price_gbp is a number on every record",
          bool(books) and all(isinstance(b.get("price_gbp"), (int, float)) for b in books))
    bad_text = [b.get("price_text") for b in books if not str(b.get("price_text", "")).startswith("£")]
    check('price_text is what the page says ("£51.77")', bool(books) and not bad_text,
          f"{len(bad_text)} records like {bad_text[0]!r}" if bad_text else "")
    mismatch = [b for b in books
                if re.search(r"\d+\.\d+", str(b.get("price_text", "")))
                and abs(float(re.search(r"\d+\.\d+", b["price_text"]).group()) - (b.get("price_gbp") or 0)) > 1e-9]
    check("price_gbp matches price_text", bool(books) and not mismatch, f"{len(mismatch)} mismatches" if mismatch else "")
    bad_time = [b.get("fetched_at") for b in books if not ISO_UTC.match(str(b.get("fetched_at", "")))]
    check("fetched_at is ISO-8601 UTC", bool(books) and not bad_time, f"e.g. {bad_time[0]!r}" if bad_time else "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("version_dir", type=Path)
    ap.add_argument("--command", required=True)
    ap.add_argument("--books", default="output/books.json")
    ap.add_argument("--report", default=None, help="default: run-report.json next to books.json")
    ap.add_argument("--keep-cache", action="store_true")
    args = ap.parse_args()

    root = args.version_dir.resolve()
    books_path = root / args.books
    report_path = root / args.report if args.report else books_path.parent / "run-report.json"
    print(f"== {root.name}: {args.command}")

    if not args.keep_cache:
        shutil.rmtree(root / "cache", ignore_errors=True)
        code, seconds, out = run(args.command, root, offline=False)
        check("cold run finishes (exit 0)", code == 0, f"{seconds:.0f} s" + ("" if code == 0 else f"; {out[-300:]}"))
        check("cold run is polite: >= 31.5 s for 63 requests at >= 0.5 s apart", seconds >= 31.5, f"{seconds:.1f} s")

    books = load_books(books_path)
    check_records(books)
    first_times = {b.get("product_url"): b.get("fetched_at") for b in books}

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    text = json.dumps(report).lower()
    wanted = {"pages fetched": "fetch", "cache hits": "cache", "failures": "fail", "duration": "duration"}
    lacking = [name for name, key in wanted.items() if key not in text]
    check("run-report.json has pages fetched, cache hits, failures, duration", bool(report) and not lacking,
          f"missing: {lacking}" if lacking else "")

    code, seconds, out = run(args.command, root, offline=True)
    rerun = load_books(books_path)
    check("rerun works OFFLINE (everything from cache, zero requests)", code == 0 and len(rerun) == 60,
          f"exit {code}, {len(rerun)} records")
    check("rerun: no duplicates, same 60 URLs",
          len(rerun) == 60 and {b.get("product_url") for b in rerun} == set(first_times))
    rewritten = sum(1 for b in rerun if first_times.get(b.get("product_url")) != b.get("fetched_at"))
    check("rerun keeps fetched_at (a cached page was not fetched 'now')", rerun and rewritten == 0,
          f"{rewritten}/60 timestamps rewritten" if rewritten else "")

    cached = find_cached_book(root, books_path)
    if not check("found the cached page for 'A Light in the Attic'", cached is not None):
        return summary()
    original, stat = cached.read_bytes(), cached.stat()
    try:
        cached.write_bytes(b"<html><body><div class='redesigned'>not a book page</div></body></html>")
        code, seconds, out = run(args.command, root, offline=True)
        broken = load_books(books_path)
        try:
            report_text = report_path.read_text(encoding="utf-8")
        except OSError:
            report_text = ""
        check("one broken page: the run still finishes (exit 0)", code == 0, "" if code == 0 else out[-300:])
        check("one broken page: the other 59 records survive", len(broken) == 59, f"{len(broken)} records")
        check("one broken page: the report names it", "a-light-in-the-attic" in report_text)
    finally:
        cached.write_bytes(original)
        os.utime(cached, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # keep its download time too
    run(args.command, root, offline=True)  # leave the outputs as a clean run
    summary()


def summary() -> None:
    passed = sum(ok for _, ok, _ in results)
    print(f"== {passed}/{len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
