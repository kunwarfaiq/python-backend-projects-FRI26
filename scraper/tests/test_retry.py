"""Retry rules, tested against a tiny local HTTP server - never against the real site."""

import json
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import fetcher  # noqa: E402
from fetcher import FetchError, PoliteFetcher, retry_after_seconds  # noqa: E402

HITS: dict[str, int] = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, headers=None, body=b""):
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:  # the client already timed out
            pass

    def do_GET(self):
        n = HITS[self.path] = HITS.get(self.path, 0) + 1
        if self.path == "/flaky" and n == 1:
            return self.reply(503)
        if self.path == "/down":
            return self.reply(500)
        if self.path == "/slow":
            time.sleep(1)
        if self.path == "/missing":
            return self.reply(404)
        if self.path == "/forbidden":
            return self.reply(403)
        if self.path == "/busy" and n == 1:
            return self.reply(429, {"Retry-After": "0"})
        if self.path == "/go-away":
            return self.reply(503, {"Retry-After": "3600"})
        self.reply(200, body=b"<html>ok</html>")


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def server_bind(self):  # skip HTTPServer's reverse-DNS lookup of the host name
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


class RetryRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        HITS.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "fetch-log.jsonl"
        self.fetcher = PoliteFetcher(Path(self.tmp.name) / "cache", self.log)
        fast = {"MIN_DELAY": 0, "BACKOFF_BASE": 0.01, "BACKOFF_JITTER": 0.01, "TIMEOUT": 0.3}
        self.patches = [mock.patch.object(fetcher, k, v) for k, v in fast.items()]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def fetch(self, path):
        try:
            self.fetcher.get(self.base + path)
            return "ok"
        except FetchError as exc:
            return exc.reason

    def log_events(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_server_error_that_recovers(self):
        self.assertEqual(self.fetch("/flaky"), "ok")
        self.assertEqual(HITS["/flaky"], 2)

    def test_permanent_5xx_and_timeout_stop_after_max_attempts(self):
        self.assertEqual(self.fetch("/down"), "HTTP 500")
        self.assertEqual(self.fetch("/slow"), "request failed: ReadTimeout")
        self.assertEqual((HITS["/down"], HITS["/slow"]), (fetcher.MAX_ATTEMPTS, fetcher.MAX_ATTEMPTS))

    def test_404_and_403_are_never_retried(self):
        self.assertEqual(self.fetch("/missing"), "HTTP 404")
        self.assertEqual(self.fetch("/forbidden"), "HTTP 403")
        self.assertEqual((HITS["/missing"], HITS["/forbidden"]), (1, 1))
        self.assertEqual(self.fetcher.retries, 0)

    def test_retry_after_is_respected(self):
        self.assertEqual(self.fetch("/busy"), "ok")
        retry = next(e for e in self.log_events() if e["outcome"] == "retry")
        self.assertEqual((retry["status"], retry["wait_source"], retry["wait_s"]), (429, "Retry-After", 0))

    def test_too_long_retry_after_gives_up_instead_of_hanging(self):
        started = time.monotonic()
        self.assertEqual(self.fetch("/go-away"), "HTTP 503")
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(HITS["/go-away"], 1)

    def test_log_lines_have_url_status_and_attempt(self):
        self.fetch("/flaky")
        self.fetch("/flaky")  # second time: from cache
        events = self.log_events()
        self.assertEqual([(e["attempt"], e["status"], e["outcome"]) for e in events],
                         [(1, 503, "retry"), (2, 200, "ok"), (0, None, "cache_hit")])
        self.assertTrue(all(e["url"].endswith("/flaky") for e in events))

    def test_retry_after_header_formats(self):
        self.assertEqual(retry_after_seconds("7"), 7.0)
        self.assertIsNone(retry_after_seconds(None))
        self.assertIsNone(retry_after_seconds("soon"))
        self.assertEqual(retry_after_seconds("Wed, 21 Oct 2015 07:28:00 GMT"), 0.0)  # a date in the past


if __name__ == "__main__":
    unittest.main()
