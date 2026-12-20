"""Talking to the model: one OpenAI-compatible client, configured only from the environment (A17).

LLM_BASE_URL / LLM_API_KEY / LLM_MODEL decide the provider (Groq, OpenRouter, Ollama, ...).
The prompt is loaded from prompts/<LLM_PROMPT_VERSION>.md, never written inline in a route.

Production rules (Stage 4):
- a real timeout (LLM_TIMEOUT_SECONDS, default 30 s), not the SDK's 10-minute default;
- the SDK's own retries are OFF (max_retries=0) and this module retries instead, so every
  attempt is visible in the log: only timeouts, connection errors, 429 and 5xx are retried,
  with exponential backoff + jitter (1 s, 2 s, 4 s), and a Retry-After header wins.
  400 / 401 / 403 / 404 / 422 are never retried: a bad key is still bad in four seconds;
- one structured JSON log line per model call (stdout): prompt version, model, tokens,
  duration, whether it was a repair, attempt, outcome.
"""

import json
import logging
import os
import random
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path

import openai
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
TEMPERATURE = 0          # classification: same input should give the same answer, not creativity
MAX_RETRIES = 3          # after the first attempt: waits of 1 s, 2 s, 4 s (+ jitter)
BACKOFF_BASE = 1.0
JITTER = 0.25            # up to this many seconds added at random to each wait
MAX_RETRY_AFTER = 20.0   # a provider asking us to wait longer than this: give up, don't hold the request
RETRY_BUDGET = 45.0      # never start a retry that would push one request past this many seconds
MAX_OUTPUT_TOKENS = 600  # an answer is ~150 tokens incl. reasoning; a refusal + repair once burned 2048

cost_log = logging.getLogger("llm.calls")
if not cost_log.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    cost_log.addHandler(_handler)
    cost_log.setLevel(logging.INFO)
    cost_log.propagate = False


class LLMUnavailable(Exception):
    """The provider could not give us an answer. http_status is what OUR endpoint should return."""

    def __init__(self, http_status: int, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.http_status = http_status
        self.message = message
        self.retry_after = retry_after


def prompt_version() -> str:
    return os.getenv("LLM_PROMPT_VERSION", "triage-v1")


@lru_cache
def _prompt_file(version: str) -> str:
    return (PROMPTS_DIR / f"{version}.md").read_text(encoding="utf-8")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%A %d %B %Y")  # e.g. "Sunday 20 December 2026"


def load_prompt(version: str) -> str:
    """The prompt file, with {today} filled in (v2+). The date is OUR content, so it may go in the
    system prompt; the user's note never does."""
    return _prompt_file(version).replace("{today}", today())


def structured_output() -> bool:
    """LLM_STRUCTURED=on hands the model the JSON schema (response_format) so it can't produce
    anything else. Off by default because support is patchy across providers; validation runs either way."""
    return os.getenv("LLM_STRUCTURED", "off").strip().lower() in ("on", "1", "true", "strict")


def response_format() -> dict | None:
    if not structured_output():
        return None
    from llm.schema import TriageResult  # local import: schema has no dependency on this module
    return {"type": "json_schema",
            "json_schema": {"name": "triage_result", "schema": TriageResult.model_json_schema(), "strict": True}}


def timeout_seconds() -> float:
    return float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))


@lru_cache
def get_client() -> OpenAI:
    missing = [k for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL") if not os.getenv(k)]
    if missing:
        raise LLMUnavailable(503, f"The model is not configured (missing {', '.join(missing)}); "
                                  "set them in .env, or use LLM_STUB=1.")
    return OpenAI(
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ["LLM_API_KEY"],
        timeout=timeout_seconds(),   # explicit; the SDK default is 10 minutes
        max_retries=0,               # explicit; the SDK default is 2 silent retries - we retry ourselves
    )


def model_name() -> str:
    return os.getenv("LLM_MODEL", "")


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    refusal: str | None = None       # the provider's explicit refusal field, if it sent one
    finish_reason: str | None = None  # "length" = cut off at MAX_OUTPUT_TOKENS


def retry_after_seconds(exc: Exception) -> float | None:
    """Retry-After is either seconds or an HTTP date (MDN). None if absent or unreadable."""
    response = getattr(exc, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def classify(exc: Exception) -> tuple[bool, int, str]:
    """(retryable?, status our endpoint returns if we give up, short reason for the log)."""
    if isinstance(exc, openai.APITimeoutError):
        return True, 504, "timeout"
    if isinstance(exc, openai.APIConnectionError):
        return True, 502, "connection error"
    if isinstance(exc, openai.APIStatusError):
        code = exc.status_code
        if code == 429:
            return True, 503, "HTTP 429 rate limited"
        if code >= 500:
            return True, 502, f"HTTP {code} provider error"
        if code in (401, 403):
            return False, 502, f"HTTP {code} provider rejected our credentials"
        return False, 502, f"HTTP {code} provider rejected the request"
    return False, 502, type(exc).__name__


def log_call(**fields) -> None:
    cost_log.info(json.dumps({"event": "llm_call", "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                              **fields}))


def complete(system_prompt: str, note: str, repair: tuple[str, str] | None = None) -> Completion:
    """One logical model call, with the retry policy above. Raises LLMUnavailable.

    The note goes in its own user message, JSON-encoded, so it can never become part of the
    instructions or break out of its own quotes. repair=(broken_answer, error) turns this into
    the repair retry: the model sees its own rejected answer and exactly why it was rejected.
    """
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(note, ensure_ascii=False)},
    ]
    if repair:
        broken, error = repair
        messages += [
            {"role": "assistant", "content": broken},
            {"role": "user", "content": f"Your previous answer was rejected for this reason: {error}\n"
                                        "Return only corrected JSON matching the schema."},
        ]

    base = {"prompt_version": prompt_version(), "model": model_name(), "repair": repair is not None,
            "structured": structured_output()}
    started_all = time.monotonic()
    for attempt in range(1, MAX_RETRIES + 2):
        started = time.monotonic()
        try:
            extra = {"response_format": fmt} if (fmt := response_format()) else {}
            res = get_client().chat.completions.create(model=model_name(), temperature=TEMPERATURE, messages=messages,
                                                       max_tokens=MAX_OUTPUT_TOKENS, **extra)
        except LLMUnavailable:
            raise  # not configured: nothing to retry
        except openai.BadRequestError as exc:
            body = exc.body if isinstance(exc.body, dict) else {}
            duration = round((time.monotonic() - started) * 1000)
            if body.get("code") == "json_validate_failed":
                # Structured output on Groq: the MODEL could not fit the schema, so the provider answers
                # 400 instead of returning bad JSON. That is a bad answer (-> repair, then 422), not a
                # broken request (-> 502), so hand it back like any other answer.
                log_call(**base, attempt=attempt, outcome="invalid_output", error="json_validate_failed",
                         duration_ms=duration, input_tokens=0, output_tokens=0)
                return Completion(text=body.get("failed_generation") or "", input_tokens=0, output_tokens=0,
                                  finish_reason="json_validate_failed")
            log_call(**base, attempt=attempt, outcome="gave_up", error="HTTP 400 provider rejected the request",
                     duration_ms=duration, input_tokens=0, output_tokens=0)
            raise LLMUnavailable(502, "The model provider failed (HTTP 400 provider rejected the request).") from exc
        except Exception as exc:  # noqa: BLE001 - every failure is classified, logged and mapped
            retryable, status, reason = classify(exc)
            wait = retry_after_seconds(exc)
            source = "Retry-After" if wait is not None else "backoff"
            if wait is None:
                wait = BACKOFF_BASE * 2 ** (attempt - 1) + random.uniform(0, JITTER)
            give_up = (not retryable or attempt > MAX_RETRIES or wait > MAX_RETRY_AFTER
                       or time.monotonic() - started_all + wait > RETRY_BUDGET)
            log_call(**base, attempt=attempt, outcome="gave_up" if give_up else "retry", error=reason,
                     duration_ms=round((time.monotonic() - started) * 1000), input_tokens=0, output_tokens=0,
                     **({} if give_up else {"wait_s": round(wait, 2), "wait_source": source}))
            if give_up:
                message = {504: "The model did not answer in time.",
                           503: "The model provider is rate-limiting us; try again shortly."}.get(
                    status, f"The model provider failed ({reason}).")
                raise LLMUnavailable(status, message, retry_after=wait if status == 503 else None) from exc
            time.sleep(wait)
            continue

        usage = res.usage
        choice = res.choices[0]
        completion = Completion(
            text=choice.message.content or "",
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            refusal=getattr(choice.message, "refusal", None),
            finish_reason=getattr(choice, "finish_reason", None),
        )
        log_call(**base, attempt=attempt, outcome="ok", duration_ms=round((time.monotonic() - started) * 1000),
                 input_tokens=completion.input_tokens, output_tokens=completion.output_tokens)
        return completion
    raise AssertionError("unreachable")
