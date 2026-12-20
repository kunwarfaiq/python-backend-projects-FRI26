"""Tests for POST /tasks/triage (A17). No real model calls: the model is faked with mock.

Needs the Postgres stack running (main.py connects at import), like test_api.py.
Run:  python -m unittest test_triage -v
"""

import json
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

import main
from llm import client, pipeline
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


if __name__ == "__main__":
    unittest.main()
