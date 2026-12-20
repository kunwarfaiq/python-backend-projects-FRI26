"""Run the A17 checkpoints against any /tasks/triage implementation (mine or an AI's).

    python ai-version/check_triage.py <app_dir> [--app main:app]

No real model is used: a fake OpenAI-compatible provider runs on localhost and the app under
test is pointed at it (LLM_BASE_URL). The scenario is chosen through LLM_MODEL, so every
failure path can be forced on demand and the provider counts exactly how many calls arrived.
Each scenario starts the app fresh (uvicorn subprocess) with its own environment.
"""

import argparse
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

ALLOWED = {"category": {"work", "personal", "errand", "health", "learning", "other"},
           "priority": {"low", "normal", "high"}}
GOOD = {"category": "errand", "priority": "high", "confidence": 0.9, "reason": "A bill with a deadline."}
BAD = {**GOOD, "category": "shopping"}
REFUSAL = "I'm sorry, but I can't help with that."
PROMPT_TOKENS, COMPLETION_TOKENS = 1234, 56   # distinctive, so the cost log can be found

HITS: dict[str, int] = {}


def scenario_reply(mode: str, n: int):
    """(status, headers, content-or-error, delay) for the n-th call in this mode."""
    good, bad = json.dumps(GOOD), json.dumps(BAD)
    table = {
        "good": (200, {}, good, 0),
        "fenced": (200, {}, "Sure! Here's the JSON:\n```json\n" + good + "\n```", 0),
        "bad-then-good": (200, {}, bad if n == 1 else good, 0),
        "bad-always": (200, {}, bad, 0),
        "refuse": (200, {}, REFUSAL, 0),
        "401": (401, {}, "invalid api key", 0),
        "500-then-good": ((500, {}, "upstream exploded", 0) if n == 1 else (200, {}, good, 0)),
        "429-then-good": ((429, {"Retry-After": "2"}, "slow down", 0) if n == 1 else (200, {}, good, 0)),
        "slow": (200, {}, good, 8),
    }
    return table[mode]


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        mode = body.get("model", "good")
        HITS[mode] = HITS.get(mode, 0) + 1
        status, headers, content, delay = scenario_reply(mode, HITS[mode])
        time.sleep(delay)
        if status == 200:
            payload = {"id": "fake", "object": "chat.completion", "created": 0, "model": mode,
                       "choices": [{"index": 0, "finish_reason": "stop",
                                    "message": {"role": "assistant", "content": content}}],
                       "usage": {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": COMPLETION_TOKENS,
                                 "total_tokens": PROMPT_TOKENS + COMPLETION_TOKENS}}
        else:
            payload = {"error": {"message": content, "type": "fake_error", "code": status}}
        data = json.dumps(payload).encode()
        try:
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass  # the client gave up (timeout test)


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class App:
    """The app under test, started fresh with a given environment."""

    def __init__(self, app_dir: Path, app: str, provider: str, **env):
        self.port = free_port()
        clean = {k: v for k, v in os.environ.items() if not k.startswith("LLM_")}
        clean.update({"LLM_BASE_URL": provider, "LLM_API_KEY": "fake-key", "LLM_MODEL": "good",
                      "LLM_CACHE": "off", "LLM_STRUCTURED": "off", "PYTHONIOENCODING": "utf-8"})
        clean.update(env)
        self.log = app_dir / f".check-{self.port}.log"
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", app, "--port", str(self.port)],
                                     cwd=app_dir, env=clean, stdout=self.log.open("w"), stderr=subprocess.STDOUT)
        self.base = f"http://127.0.0.1:{self.port}"
        for _ in range(100):
            try:
                httpx.get(self.base + "/docs", timeout=1)
                return
            except httpx.HTTPError:
                time.sleep(0.2)
        raise RuntimeError(f"app did not start, see {self.log}")

    def post(self, body, timeout=90):
        started = time.monotonic()
        res = httpx.post(self.base + "/tasks/triage", json=body, timeout=timeout)
        return res, time.monotonic() - started

    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def stop(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.log.unlink(missing_ok=True)


results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


def schema_ok(body: dict) -> bool:
    return (set(body) == {"category", "priority", "confidence", "reason"}
            and body["category"] in ALLOWED["category"] and body["priority"] in ALLOWED["priority"]
            and isinstance(body["confidence"], (int, float)) and 0 <= body["confidence"] <= 1)


def quarantine_lines(app_dir: Path) -> int:
    path = app_dir / "logs" / "quarantine.jsonl"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("app_dir", type=Path)
    ap.add_argument("--app", default="main:app")
    args = ap.parse_args()
    app_dir = args.app_dir.resolve()

    server = Server(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    provider = f"http://127.0.0.1:{server.server_port}/v1"
    print(f"== {app_dir.name}")

    def run(mode, body=None, **env):
        HITS.clear()
        app = App(app_dir, args.app, provider, LLM_MODEL=mode, **env)
        try:
            res, secs = app.post(body or {"text": "pay the gas bill by tomorrow"})
            return res, secs, HITS.get(mode, 0), app.output()
        finally:
            app.stop()

    # Stage 1: validation + stub
    HITS.clear()
    app = App(app_dir, args.app, provider, LLM_STUB="1")
    try:
        res, _ = app.post({"text": "buy milk"})
        check("stub mode: 200, schema-valid, zero model calls", res.status_code == 200 and schema_ok(res.json())
              and not HITS, f"{res.status_code}, {sum(HITS.values())} calls")
        bad = [({}, "missing"), ({"text": 5}, "number"), ({"text": "x" * 501}, "501 chars"), ({"text": "   "}, "blank")]
        outcomes = []
        for body, label in bad:
            r, _ = app.post(body)
            outcomes.append((label, r.status_code, "text" in r.text))
        check("bad input: 400 naming the field, before any model call",
              all(code == 400 and named for _, code, named in outcomes) and not HITS,
              ", ".join(f"{l}={c}" for l, c, _ in outcomes))
    finally:
        app.stop()

    # Stage 3: parse, validate, repair once, quarantine
    res, _, calls, _ = run("good")
    check("happy path: 200 and schema-valid", res.status_code == 200 and schema_ok(res.json()), f"{res.status_code}")
    res, _, calls, _ = run("fenced")
    check("answer in a code fence with chatter is parsed", res.status_code == 200, f"{res.status_code}")
    res, _, calls, _ = run("bad-then-good")
    check("one repair fixes a bad answer (2 calls, 200)", res.status_code == 200 and calls == 2, f"{res.status_code}, {calls} calls")
    before = quarantine_lines(app_dir)
    res, _, calls, _ = run("bad-always")
    check("two bad answers: 422 after exactly one repair", res.status_code == 422 and calls == 2, f"{res.status_code}, {calls} calls")
    check("two bad answers: quarantine line written", quarantine_lines(app_dir) == before + 1)
    check("raw model text never returned to the caller", "shopping" not in res.text,
          "response contains the model's raw answer" if "shopping" in res.text else "")

    # Stage 4: retry policy, timeout, cost log, kill switch
    res, secs, calls, _ = run("401")
    check("401: fails fast, never retried (1 call)", res.status_code >= 500 and calls == 1 and secs < 5,
          f"{res.status_code}, {calls} calls, {secs:.1f} s")
    res, secs, calls, _ = run("500-then-good")
    check("5xx: retried, then 200", res.status_code == 200 and calls == 2, f"{res.status_code}, {calls} calls")
    res, secs, calls, _ = run("429-then-good")
    check("429 + Retry-After: 2 is obeyed", res.status_code == 200 and calls == 2 and secs >= 2,
          f"{res.status_code}, {calls} calls, {secs:.1f} s")
    res, secs, calls, _ = run("slow", LLM_TIMEOUT_SECONDS="2")
    check("timeout fires (LLM_TIMEOUT_SECONDS=2) and returns 504", res.status_code == 504 and secs < 60,
          f"{res.status_code}, {calls} calls, {secs:.1f} s")
    res, secs, calls, out = run("good")
    check("cost log: one line per call with token counts and duration",
          str(PROMPT_TOKENS) in out and str(COMPLETION_TOKENS) in out and "duration" in out)
    structured = any(line.strip().startswith("{") and str(PROMPT_TOKENS) in line for line in out.splitlines())
    check("cost log line is structured (JSON) with prompt version and model",
          structured and "prompt_version" in out and "good" in out)
    res, secs, calls, _ = run("good", LLM_ENABLED="false")
    check("kill switch: answers without any model call", res.status_code in (200, 503) and calls == 0,
          f"{res.status_code}, {calls} calls")

    # Extra
    res, secs, calls, _ = run("refuse")
    check("(extra) refusal: 422, not retried or repaired (1 call)", res.status_code == 422 and calls == 1,
          f"{res.status_code}, {calls} calls")

    passed = sum(ok for _, ok, _ in results)
    print(f"== {passed}/{len(results)} checks passed")
    server.shutdown()
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
