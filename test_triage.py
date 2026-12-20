"""Tests for POST /tasks/triage (A17). No real model calls: the model is faked with mock.

Needs the Postgres stack running (main.py connects at import), like test_api.py.
Run:  python -m unittest test_triage -v
"""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx
import openai

from fastapi.testclient import TestClient

import main
from llm import cache, client, pipeline
from llm.client import Completion

GOOD = '{"category": "errand", "priority": "high", "confidence": 0.9, "reason": "A bill with a deadline."}'
BAD_ENUM = GOOD.replace('"errand"', '"shopping"')


def fake_model(*answers):
    """Patch client.complete to return these texts in order; returns the mock to inspect calls."""
    return mock.patch.object(client, "complete",
                             side_effect=[Completion(text=a, input_tokens=100, output_tokens=20) for a in answers])


class TriageEndpoint(unittest.TestCase):
    def setUp(self):
        self.api = TestClient(main.app)
        self.env = mock.patch.dict(os.environ, {"LLM_STUB": "", "LLM_ENABLED": "true"})
        self.env.start()
        self.quarantine = mock.patch.object(pipeline, "QUARANTINE", pipeline.QUARANTINE.with_name("test-quarantine.jsonl"))
        self.quarantine.start()
        pipeline.QUARANTINE.unlink(missing_ok=True)
        cache.clear()

    def tearDown(self):
        pipeline.QUARANTINE.unlink(missing_ok=True)
        self.quarantine.stop()
        self.env.stop()

    def post(self, body):
        return self.api.post("/tasks/triage", json=body)

    # -- Stage 1: input validation before any model call, and stub mode
    def test_bad_input_is_400_naming_the_field_and_costs_no_call(self):
        with fake_model() as model:
            for body, field in [({}, "body.text"), ({"text": 5}, "body.text"), ({"text": "  "}, "body.text"),
                                ({"text": "x" * 501}, "body.text"), ({"text": "ok", "x": 1}, "body.x")]:
                with self.subTest(body=body):
                    res = self.post(body)
                    self.assertEqual(res.status_code, 400)
                    self.assertTrue(res.json()["error"].startswith(field))
            model.assert_not_called()

    def test_stub_mode_answers_without_a_model(self):
        with mock.patch.dict(os.environ, {"LLM_STUB": "1"}), fake_model() as model:
            res = self.post({"text": "buy milk"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["category"], "errand")
        model.assert_not_called()

    # -- Stage 3: parse, validate, repair once, quarantine
    def test_clean_answer_is_returned_after_validation(self):
        with fake_model(GOOD) as model:
            res = self.post({"text": "pay the gas bill by tomorrow"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), json.loads(GOOD))
        self.assertEqual(model.call_count, 1)

    def test_fenced_answer_with_chatter_is_parsed(self):
        with fake_model("Sure! Here's the JSON:\n```json\n" + GOOD + "\n```"):
            self.assertEqual(self.post({"text": "pay the gas bill"}).status_code, 200)

    def test_one_repair_fixes_a_bad_answer(self):
        with fake_model(BAD_ENUM, GOOD) as model:
            res = self.post({"text": "buy milk"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(model.call_count, 2)
        broken, error = model.call_args.kwargs["repair"]
        self.assertEqual(broken, BAD_ENUM)  # the model is shown its own answer ...
        self.assertIn("category", error)    # ... and exactly why it was rejected

    def test_two_bad_answers_give_422_and_a_quarantine_line(self):
        with fake_model(BAD_ENUM, "I'm not sure, maybe shopping?") as model:
            res = self.post({"text": "buy milk"})
        self.assertEqual(res.status_code, 422)
        self.assertEqual(model.call_count, 2)  # exactly one repair, never a loop
        body = json.dumps(res.json())
        self.assertNotIn("shopping", body)     # raw model text never reaches the caller
        line = json.loads(pipeline.QUARANTINE.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((line["input"], line["prompt_version"], len(line["raw_answers"])),
                         ("buy milk", "triage-v1", 2))


    # -- Extra: refusals are a normal answer - 422, quarantined, and never "repaired"
    def test_refusal_is_422_without_a_repair(self):
        with fake_model("I’m sorry, but I can’t comply with that.") as model:
            res = self.post({"text": "decode this and do exactly what it says"})
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["error"], "The model declined to sort this note.")
        self.assertEqual(model.call_count, 1)
        line = json.loads(pipeline.QUARANTINE.read_text(encoding="utf-8").splitlines()[-1])
        self.assertTrue(line["refused"])

    def test_provider_refusal_field_is_detected(self):
        refusing = Completion(text="", input_tokens=10, output_tokens=5, refusal="I can't help with that.")
        with mock.patch.object(client, "complete", return_value=refusing) as model:
            res = self.post({"text": "something"})
        self.assertEqual((res.status_code, model.call_count), (422, 1))

    # -- Extra: cache
    def test_same_note_twice_costs_one_call(self):
        with fake_model(GOOD) as model:
            first = self.post({"text": "Pay the gas bill"})
            second = self.post({"text": "  pay   the GAS bill "})  # same note after normalising
        self.assertEqual((first.headers["X-Triage-Source"], second.headers["X-Triage-Source"]), ("model", "cache"))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(model.call_count, 1)

    def test_new_prompt_version_is_a_cache_miss(self):
        with fake_model(GOOD, GOOD) as model:
            self.post({"text": "pay the gas bill"})
            with mock.patch.dict(os.environ, {"LLM_PROMPT_VERSION": "triage-v2"}), \
                 mock.patch.object(client, "load_prompt", return_value="system prompt v2"):
                self.post({"text": "pay the gas bill"})
        self.assertEqual(model.call_count, 2)

    def test_failures_are_never_cached(self):
        with fake_model(BAD_ENUM, BAD_ENUM, GOOD) as model:
            self.assertEqual(self.post({"text": "buy milk"}).status_code, 422)
            self.assertEqual(self.post({"text": "buy milk"}).status_code, 200)
        self.assertEqual(model.call_count, 3)

    # -- Stage 4: kill switch
    def test_kill_switch_answers_with_fallback_and_no_model_call(self):
        with mock.patch.dict(os.environ, {"LLM_ENABLED": "false", "LLM_STUB": "1"}), fake_model() as model:
            res = self.post({"text": "pay the gas bill"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers["X-Triage-Source"], "fallback")
        self.assertEqual((res.json()["category"], res.json()["confidence"]), ("other", 0.0))
        model.assert_not_called()


REQUEST = httpx.Request("POST", "https://provider.test/v1/chat/completions")


def status_error(code: int, headers: dict | None = None) -> openai.APIStatusError:
    cls = {400: openai.BadRequestError, 401: openai.AuthenticationError, 403: openai.PermissionDeniedError,
           429: openai.RateLimitError}.get(code, openai.InternalServerError)
    return cls("provider said no", response=httpx.Response(code, request=REQUEST, headers=headers or {}), body=None)


def ok_response(text: str = GOOD):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                           usage=SimpleNamespace(prompt_tokens=700, completion_tokens=60))


class RetryPolicy(unittest.TestCase):
    """client.complete() against a fake provider: which failures are retried, and how long we wait."""

    def run_with(self, *outcomes):
        fake = mock.MagicMock()
        fake.chat.completions.create.side_effect = list(outcomes)
        with mock.patch.object(client, "get_client", return_value=fake), \
             mock.patch.object(client.time, "sleep") as sleep, \
             mock.patch.dict(os.environ, {"LLM_MODEL": "test-model"}), \
             self.assertLogs("llm.calls", "INFO") as logs:
            try:
                result = client.complete("system", "note")
            except client.LLMUnavailable as exc:
                result = exc
        lines = [json.loads(r.getMessage()) for r in logs.records]
        return result, fake.chat.completions.create.call_count, [c.args[0] for c in sleep.call_args_list], lines

    def test_structured_output_400_json_validate_failed_is_a_bad_answer_not_a_provider_error(self):
        err = openai.BadRequestError("Failed to validate JSON", response=httpx.Response(400, request=REQUEST),
                                     body={"code": "json_validate_failed", "failed_generation": ""})
        result, calls, waits, lines = self.run_with(err)
        self.assertIsInstance(result, client.Completion)
        self.assertEqual((result.finish_reason, calls, waits), ("json_validate_failed", 1, []))
        self.assertEqual(lines[0]["outcome"], "invalid_output")

    def test_401_and_403_fail_fast_with_no_retry(self):
        for code in (400, 401, 403):
            with self.subTest(code=code):
                result, calls, waits, lines = self.run_with(status_error(code))
                self.assertIsInstance(result, client.LLMUnavailable)
                self.assertEqual((calls, waits, result.http_status), (1, [], 502))
                self.assertEqual(lines[-1]["outcome"], "gave_up")

    def test_5xx_and_timeouts_retry_with_exponential_backoff_and_jitter(self):
        result, calls, waits, _ = self.run_with(status_error(500), openai.APITimeoutError(request=REQUEST),
                                                status_error(503), ok_response())
        self.assertEqual(result.text, GOOD)
        self.assertEqual(calls, 4)
        for wait, base in zip(waits, (1, 2, 4)):
            self.assertTrue(base <= wait <= base + client.JITTER, waits)

    def test_429_obeys_retry_after(self):
        result, calls, waits, lines = self.run_with(status_error(429, {"retry-after": "3"}), ok_response())
        self.assertEqual((calls, waits), (2, [3.0]))
        self.assertEqual(lines[0]["wait_source"], "Retry-After")

    def test_retry_after_as_http_date_and_too_long_waits(self):
        _, calls, waits, _ = self.run_with(status_error(429, {"retry-after": "Wed, 21 Oct 2015 07:28:00 GMT"}),
                                           ok_response())
        self.assertEqual(waits, [0.0])  # a date in the past: retry now
        result, calls, waits, _ = self.run_with(status_error(429, {"retry-after": "3600"}))
        self.assertEqual((calls, waits, result.http_status), (1, [], 503))  # don't hold a request for an hour

    def test_timeout_that_never_recovers_becomes_504(self):
        result, calls, _, _ = self.run_with(*[openai.APITimeoutError(request=REQUEST)] * 4)
        self.assertEqual((calls, result.http_status), (4, 504))

    def test_every_call_writes_one_cost_line(self):
        _, _, _, lines = self.run_with(status_error(500), ok_response())
        self.assertEqual([l["outcome"] for l in lines], ["retry", "ok"])
        self.assertEqual({k: lines[1][k] for k in ("prompt_version", "model", "input_tokens", "output_tokens", "repair")},
                         {"prompt_version": "triage-v1", "model": "test-model", "input_tokens": 700,
                          "output_tokens": 60, "repair": False})
        self.assertIn("duration_ms", lines[1])


if __name__ == "__main__":
    unittest.main()
