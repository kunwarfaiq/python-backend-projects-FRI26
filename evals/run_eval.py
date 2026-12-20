"""Run the 8 hand-labelled cases through the real endpoint and score them (A17, Stage 5).

Start the API first (without LLM_STUB, and with LLM_CACHE=off so every case asks the model), then:
    python evals/run_eval.py                       # http://localhost:8017
    python evals/run_eval.py http://localhost:8000

Scores the key field (category) and, separately, priority. A case with "max_confidence"
also checks the when-unsure rule (confidence must stay below it). Each run is saved to
evals/results/<prompt_version>-<UTC time>.json so prompt changes can be compared.
On a metered free tier this costs 8 calls (+ any repairs).
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent


def main() -> None:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8017").rstrip("/")
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    rows, versions, models = [], set(), set()
    with httpx.Client(timeout=120) as http:
        for case in cases:
            res = http.post(f"{base}/tasks/triage", json={"text": case["text"]})
            got = res.json() if res.status_code == 200 else {}
            versions.add(res.headers.get("x-triage-prompt-version", "?"))
            models.add(res.headers.get("x-triage-model", "?"))
            exp = case["expected"]
            row = {
                "id": case["id"], "text": case["text"], "status": res.status_code,
                "source": res.headers.get("x-triage-source"), "repairs": res.headers.get("x-triage-repairs"),
                "expected": exp, "got": got,
                "category_ok": got.get("category") == exp["category"],
                "priority_ok": got.get("priority") == exp["priority"],
            }
            if "max_confidence" in exp:
                row["unsure_rule_ok"] = got.get("confidence", 1.0) <= exp["max_confidence"]
            rows.append(row)

    if any(r["source"] != "model" for r in rows):  # cache hits would hide the model's real answer
        sys.exit("Some answers did not come from the model (stub/fallback/error). Start the API without "
                 "LLM_STUB and with LLM_ENABLED unset, then run again.")

    n = len(rows)
    cat = sum(r["category_ok"] for r in rows)
    pri = sum(r["priority_ok"] for r in rows)
    unsure = [r for r in rows if "unsure_rule_ok" in r]
    version = ", ".join(sorted(versions))
    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    model = ", ".join(sorted(models))
    print(f"prompt {version}  ·  model {model}  ·  {when}")
    print(f"category (key field): {cat}/{n} = {cat / n:.0%}")
    print(f"priority:             {pri}/{n} = {pri / n:.0%}")
    print(f"when-unsure rule:     {sum(r['unsure_rule_ok'] for r in unsure)}/{len(unsure)}")
    misses = [r for r in rows if not (r["category_ok"] and r["priority_ok"] and r.get("unsure_rule_ok", True))]
    if misses:
        print("misses:")
    for r in misses:
        g = r["got"]
        print(f"  #{r['id']} {r['text']!r}: expected {r['expected']['category']}/{r['expected']['priority']}, "
              f"got {g.get('category')}/{g.get('priority')} (confidence {g.get('confidence')}) - {g.get('reason')}")

    slug = model.replace("/", "_").replace(" +schema", "-schema")
    out = HERE / "results" / f"{version}-{slug}-{when.replace(':', '')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"prompt_version": version, "model": model, "run_at": when, "base_url": base,
                               "category_score": f"{cat}/{n}", "priority_score": f"{pri}/{n}",
                               "cases": rows}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"saved {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
