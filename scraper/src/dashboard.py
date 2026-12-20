"""Extras: a tiny local dashboard - output/dashboard.html, rebuilt on every run.

One static page, no JavaScript, no internet needed: record count, price range,
failures, change counts and how fresh the data is. Open it in any browser.
"""

from collections import Counter
from html import escape
from pathlib import Path

PRICE_BUCKETS = [(0, 20), (20, 30), (30, 40), (40, 50), (50, 60)]

STYLE = """
:root { --bg:#f7f7f5; --card:#fff; --ink:#1d1d1b; --muted:#6b6b66; --line:#e3e3de; --bar:#3a6ea5; --bad:#b3261e; --ok:#2e7d32; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#151514; --card:#1f1f1d; --ink:#ececea; --muted:#a3a39d; --line:#33332f; --bar:#7aa7d9; --bad:#f2b8b5; --ok:#a5d6a7; }
}
* { box-sizing: border-box; }
body { margin:0; padding:24px 16px; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui, sans-serif; }
main { max-width: 960px; margin: 0 auto; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 15px; margin: 0 0 12px; color: var(--muted); font-weight: 600; }
.sub { color: var(--muted); margin: 0 0 20px; }
.tiles { display:grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap:12px; margin-bottom:12px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }
.big { font-size: 26px; font-weight: 700; font-variant-numeric: tabular-nums; }
.label { color: var(--muted); font-size: 13px; }
.grid2 { display:grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap:12px; margin-bottom:12px; }
.row { display:grid; grid-template-columns: 90px 1fr 32px; gap:8px; align-items:center; margin:6px 0; font-variant-numeric: tabular-nums; }
.track { background: var(--line); border-radius: 4px; height: 14px; }
.fill { background: var(--bar); border-radius: 4px; height: 14px; }
table { width:100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); vertical-align: top; }
td { overflow-wrap: anywhere; }
.bad { color: var(--bad); } .ok { color: var(--ok); }
"""


def _bars(rows: list[tuple[str, int]]) -> str:
    top = max((n for _, n in rows), default=0) or 1
    return "".join(
        f'<div class="row"><span>{escape(label)}</span>'
        f'<div class="track"><div class="fill" style="width:{n / top * 100:.0f}%"></div></div>'
        f"<span>{n}</span></div>"
        for label, n in rows
    )


def write_dashboard(books: list[dict], errors: list[dict], report: dict, path: Path) -> None:
    prices = [b["price_gbp"] for b in books]
    in_stock = sum(b["in_stock"] for b in books)
    newest = max((b["fetched_at"] for b in books), default="-")
    changes = report.get("changes_since_last_run", {})
    failed = report["failures"]

    price_rows = [
        (f"£{lo}–{hi}", sum(lo <= p < hi for p in prices)) for lo, hi in PRICE_BUCKETS
    ]
    ratings = Counter(b["rating"] for b in books)
    rating_rows = [("★" * r, ratings.get(r, 0)) for r in range(5, 0, -1)]

    tiles = [
        ("Valid records", len(books), ""),
        ("Price range", f"£{min(prices):.2f}–£{max(prices):.2f}" if prices else "-", ""),
        ("Average price", f"£{sum(prices) / len(prices):.2f}" if prices else "-", ""),
        ("In stock", f"{in_stock}/{len(books)}", ""),
        ("Failed pages", report["failed_pages"], "bad" if report["failed_pages"] else "ok"),
        ("Invalid records", report["invalid_records"], "bad" if report["invalid_records"] else "ok"),
    ]
    tiles_html = "".join(
        f'<div class="card"><div class="big {cls}">{escape(str(value))}</div><div class="label">{label}</div></div>'
        for label, value, cls in tiles
    )

    problems = [(f["url"], f'{f["stage"]}: {f["reason"]}') for f in failed]
    problems += [(e["product_url"], f'validation: {e["reason"]}') for e in errors]
    problems_html = (
        "<table><tr><th>URL</th><th>What went wrong</th></tr>"
        + "".join(f"<tr><td>{escape(str(u))}</td><td>{escape(r)}</td></tr>" for u, r in problems)
        + "</table>"
        if problems else '<p class="ok">None. Every page arrived and every record passed the schema.</p>'
    )

    run_rows = [
        ("Run finished", report["finished_at"]),
        ("Duration", f'{report["duration_seconds"]} s'),
        ("Requests sent", report["pages_fetched"]),
        ("Cache hits", report["cache_hits"]),
        ("Retries", report["retries"]),
        ("Newest page download", newest),
        ("Since last run", " · ".join(f"{k} {changes.get(k, 0)}" for k in ("new", "changed", "unchanged", "gone"))),
    ]
    run_html = "<table>" + "".join(
        f"<tr><th>{label}</th><td>{escape(str(value))}</td></tr>" for label, value in run_rows
    ) + "</table>"

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scraper dashboard</title><style>{STYLE}</style></head>
<body><main>
<h1>Books to Scrape: scraper dashboard</h1>
<p class="sub">First 3 catalogue pages of books.toscrape.com. Data last fresh: <strong>{escape(newest)}</strong> (newest page download, UTC).</p>
<div class="tiles">{tiles_html}</div>
<div class="grid2">
  <div class="card"><h2>Prices</h2>{_bars(price_rows)}</div>
  <div class="card"><h2>Ratings</h2>{_bars(rating_rows)}</div>
</div>
<div class="grid2">
  <div class="card"><h2>Last run</h2>{run_html}</div>
  <div class="card"><h2>Failures and invalid records</h2>{problems_html}</div>
</div>
</main></body></html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
