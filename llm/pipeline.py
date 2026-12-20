"""Turning an untrusted model answer into a trusted TriageResult (A17, Stage 3).

The model is an external source and its answer is raw input:
  parse  -> strip code fences / chatter, find the one JSON object
  validate -> against TriageResult (closed lists, ranges, no extra fields)
  repair once -> send the model its own answer + the exact error, ask again
  give up -> the caller returns 422 and the raw answers go to logs/quarantine.jsonl

Nothing in here ever returns raw model text to the caller.
"""

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from llm import client
from llm.schema import TriageResult

QUARANTINE = Path(__file__).resolve().parent.parent / "logs" / "quarantine.jsonl"
FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


class BadAnswer(ValueError):
    """The model's answer could not be turned into a TriageResult. The message is safe to show."""


def extract_json(text: str) -> str:
    """Strip a ```json fence and any text around the object; return the {...} part."""
    text = FENCE.sub("", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise BadAnswer("the answer contains no JSON object")
    return text[start:end + 1]


def parse_answer(text: str) -> TriageResult:
    """Raw model text -> TriageResult, or BadAnswer with a readable reason (no model text in it)."""
    candidate = extract_json(text)
    try:
        return TriageResult.model_validate_json(candidate)
    except ValidationError as exc:
        problems = []
        for err in exc.errors(include_url=False, include_input=False):
            where = ".".join(str(part) for part in err["loc"]) or "answer"
            problems.append(f"{where}: {err['msg']}")
        raise BadAnswer("; ".join(problems)) from None


@dataclass
class Outcome:
    result: TriageResult | None = None
    error: str | None = None
    repairs: int = 0
    raw_answers: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0


def run_triage(note: str) -> Outcome:
    """At most two model calls: the first answer, and one repair if it was rejected."""
    version = client.prompt_version()
    system_prompt = client.load_prompt(version)
    outcome = Outcome()
    repair = None
    for attempt in (1, 2):
        completion = client.complete(system_prompt, note, repair=repair)
        outcome.calls += 1
        outcome.input_tokens += completion.input_tokens
        outcome.output_tokens += completion.output_tokens
        outcome.raw_answers.append(completion.text)
        try:
            outcome.result = parse_answer(completion.text)
            outcome.error = None
            return outcome
        except BadAnswer as exc:
            outcome.error = str(exc)
            if attempt == 1:
                outcome.repairs = 1
                repair = (completion.text, outcome.error)
    quarantine(note, outcome, version)
    return outcome


def quarantine(note: str, outcome: Outcome, version: str) -> None:
    """Set the failed answers aside with the reason, instead of crashing or guessing a default."""
    QUARANTINE.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prompt_version": version,
        "model": client.model_name(),
        "input": note,
        "error": outcome.error,
        "raw_answers": outcome.raw_answers,
    }
    with QUARANTINE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")
