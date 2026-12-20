"""Fire the A4 auth checkpoints at any running version and print PASS/FAIL per rule.

Usage:  python check_auth.py http://localhost:8772
Creates two fresh throw-away users in the Supabase project (signup needs a new email).
"""

import json
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8000"
STAMP = int(time.time())
PASSWORD = "password123"


def call(method, path, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers or {})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, (json.loads(raw) if raw else None)
        except ValueError:
            return e.code, raw.decode(errors="replace")[:80]


results = []


def check(name, ok, got):
    results.append(ok)
    short = got if not isinstance(got, tuple) else (got[0], str(got[1])[:70])
    print(f"{'PASS' if ok else 'FAIL'}  {name:<55} got: {short}")


def is_error(body):
    return isinstance(body, dict) and isinstance(body.get("error"), str)


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def tamper_middle(t):
    h, p, s = t.split(".")
    i = len(p) // 2
    return f"{h}.{p[:i]}{'A' if p[i] != 'A' else 'B'}{p[i + 1:]}.{s}"


s, b = call("GET", "/public/info")
check("GET /public/info -> 200 (no auth)", s == 200, (s, b))

email_a, email_b = f"a4check-a-{STAMP}@example.com", f"a4check-b-{STAMP}@example.com"
s, b = call("POST", "/auth/signup", {"email": email_a, "password": PASSWORD})
check("POST /auth/signup -> 201", s == 201, (s, b))
call("POST", "/auth/signup", {"email": email_b, "password": PASSWORD})

s, b = call("POST", "/auth/signup", {"email": f"x-{STAMP}@example.com"})
check('signup without password -> 400 {"error": ...}', s == 400 and is_error(b), (s, b))

s, b = call("POST", "/auth/login", {"email": email_a, "password": "wrong-password"})
check('login wrong password -> 401 "Invalid login credentials"', s == 401 and isinstance(b, dict) and b.get("error") == "Invalid login credentials", (s, b))

s, b = call("POST", "/auth/login", {"email": email_a, "password": PASSWORD})
token_a = b.get("access_token") if isinstance(b, dict) else None
check("login -> 200 with access_token", s == 200 and isinstance(token_a, str), (s, "access_token" if token_a else b))
_, b = call("POST", "/auth/login", {"email": email_b, "password": PASSWORD})
token_b = b.get("access_token") if isinstance(b, dict) else None

s, b = call("GET", "/protected/profile")
check('profile, no Authorization header -> 401 {"error"}', s == 401 and is_error(b), (s, b))

s, b = call("GET", "/protected/profile", headers={"Authorization": token_a})
check("profile, 'Authorization: <token>' (no Bearer) -> 401", s == 401, (s, b))

s, b = call("GET", "/protected/profile", headers={"Authorization": "Bearer"})
check("profile, 'Authorization: Bearer' (no token) -> 401", s == 401, (s, b))

s, b = call("GET", "/protected/profile", headers=bearer(token_a))
check("profile, valid token -> 200 with id/email", s == 200 and isinstance(b, dict) and b.get("email") == email_a, (s, b))

s, b = call("GET", "/protected/profile", headers=bearer(tamper_middle(token_a)))
check('profile, tampered token -> 401 {"error"}', s == 401 and is_error(b), (s, b))

# Logout must end the CALLER's session, not someone else's.
s, b = call("POST", "/auth/logout", headers=bearer(token_a))
check("logout (user A) -> 204", s == 204, (s, b))
s, b = call("GET", "/protected/profile", headers=bearer(token_a))
check("A's token after A logged out -> 401", s == 401, (s, b))
s, b = call("GET", "/protected/profile", headers=bearer(token_b))
check("B's token after A logged out -> still 200", s == 200, (s, b))

s, b = call("POST", "/auth/logout")
check("logout without token -> 401", s == 401, (s, b))

print(f"\n{sum(results)}/{len(results)} auth rules passed")
