"""Fire the A1 contract (the same rules my own API follows) at any running version.

Usage:  python check_contract.py http://localhost:8771
Prints one PASS/FAIL line per rule, so the AI's version and mine can be compared.
Expects a freshly seeded database (3 tasks).
"""

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8000"


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else None
        except ValueError:
            return e.code, raw.decode(errors="replace")


results = []


def check(name, ok, got):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name:<48} got: {got}")


def is_error(body):
    return isinstance(body, dict) and isinstance(body.get("error"), str)


s, b = call("GET", "/tasks")
check("GET /tasks -> 200 + 3 seeded tasks", s == 200 and isinstance(b, list) and len(b) == 3, (s, b if not isinstance(b, list) else f"{len(b)} tasks"))

s, b = call("GET", "/tasks/2")
check("GET /tasks/2 -> 200 {id,title,done}", s == 200 and isinstance(b, dict) and set(b) == {"id", "title", "done"}, (s, b))

s, b = call("GET", "/tasks/999")
check('GET /tasks/999 -> 404 {"error": ...}', s == 404 and is_error(b), (s, b))

s, b = call("POST", "/tasks", {"title": "  Buy milk  "})
new_id = b.get("id") if isinstance(b, dict) else None
check("POST valid -> 201 with db-assigned id", s == 201 and isinstance(new_id, int) and b.get("done") is False, (s, b))
check("POST trims title whitespace", isinstance(b, dict) and b.get("title") == "Buy milk", (s, b.get("title") if isinstance(b, dict) else b))

s, b = call("POST", "/tasks", {})
check('POST missing title -> 400 {"error": ...}', s == 400 and is_error(b), (s, b))

s, b = call("POST", "/tasks", {"title": "   "})
check('POST blank title -> 400 {"error": ...}', s == 400 and is_error(b), (s, b))

s, b = call("PUT", f"/tasks/{new_id}", {"done": True})
check("PUT partial {done} -> 200, title kept", s == 200 and isinstance(b, dict) and b.get("done") is True and b.get("title") == "Buy milk", (s, b))

s, b = call("PUT", f"/tasks/{new_id}", {"title": "", "done": False})
check('PUT empty title -> 400 {"error": ...}', s == 400 and is_error(b), (s, b))

s, b = call("PUT", "/tasks/999", {"title": "x", "done": True})
check("PUT unknown id -> 404", s == 404 and is_error(b), (s, b))

s, b = call("DELETE", f"/tasks/{new_id}")
check("DELETE -> 204 empty body", s == 204 and b is None, (s, b))

s, b = call("DELETE", f"/tasks/{new_id}")
check("DELETE again -> 404", s == 404 and is_error(b), (s, b))

print(f"\n{sum(results)}/{len(results)} contract rules passed")
