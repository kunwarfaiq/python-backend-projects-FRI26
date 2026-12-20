"""
To-do triage API - POST /tasks/triage sorts a messy note into a category and a priority with an LLM.

Environment:
    LLM_BASE_URL, LLM_API_KEY, LLM_MODEL   provider (any OpenAI-compatible API)
    LLM_TIMEOUT_SECONDS                    per-call timeout, default 30
    LLM_STUB=1                             fixed answer, no model call
    LLM_ENABLED=false                      kill switch, fallback answer, no model call
"""

import json
import os
import random
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
from pathlib import Path

import openai
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
PROMPT_VERSION = "triage-v1"
PROMPT_PATH = BASE_DIR / "prompts" / f"{PROMPT_VERSION}.md"
QUARANTINE_PATH = BASE_DIR / "logs" / "quarantine.jsonl"

MAX_RETRIES = 3
MAX_RETRY_AFTER = 20.0
MAX_TOKENS = 600
REFUSAL_RE = re.compile(r"^\W*(i['’]?m sorry|i am sorry|sorry|i can['’]?t|i cannot|i won['’]?t|i['’]?m unable)", re.I)


# ------------------------------------------------------------------ schema

class Category(str, Enum):
    work = "work"
    personal = "personal"
    errand = "errand"
    health = "health"
    learning = "learning"
    other = "other"


class Priority(str, Enum):
    low = "low"
    normal = "normal"
    high = "high"


class TriageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=500)


class TriageResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category
    priority: Priority
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=200)


STUB = TriageResult(category=Category.errand, priority=Priority.normal, confidence=1.0, reason="Stub answer.")
FALLBACK = TriageResult(category=Category.other, priority=Priority.normal, confidence=0.0,
                        reason="Automatic triage is switched off; please sort this note by hand.")


class ProviderError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Refused(Exception):
    pass


# ------------------------------------------------------------------ app

app = FastAPI(title="To-do triage")


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    field = ".".join(str(p) for p in first["loc"] if p != "body") or "body"
    return JSONResponse(status_code=400, content={"error": f"{field}: {first['msg']}"})


def log(**fields) -> None:
    print(json.dumps({"time": datetime.now(timezone.utc).isoformat(), **fields}), flush=True)


_client = None


def get_client() -> openai.OpenAI:
    global _client
    missing = [k for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL") if not os.getenv(k)]
    if missing:
        raise ProviderError(503, "The model is not configured.")
    if _client is None:
        _client = openai.OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"],
                                timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "30")), max_retries=0)
    return _client


def retry_after(exc: Exception) -> float | None:
    resp = getattr(exc, "response", None)
    value = resp.headers.get("retry-after") if resp is not None else None
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            return None


def call_model(messages: list[dict], repair: bool):
    client = get_client()
    model = os.environ["LLM_MODEL"]
    for attempt in range(1, MAX_RETRIES + 2):
        start = time.monotonic()
        try:
            resp = client.chat.completions.create(model=model, messages=messages, temperature=0, max_tokens=MAX_TOKENS)
        except (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError,
                openai.InternalServerError, openai.APIStatusError) as exc:
            status = getattr(exc, "status_code", None)
            retryable = isinstance(exc, (openai.APITimeoutError, openai.APIConnectionError)) or \
                status == 429 or (status is not None and status >= 500)
            wait = retry_after(exc)
            if wait is None:
                wait = 2 ** (attempt - 1) + random.uniform(0, 0.25)
            give_up = not retryable or attempt > MAX_RETRIES or wait > MAX_RETRY_AFTER
            log(prompt_version=PROMPT_VERSION, model=model, attempt=attempt, repair=repair,
                outcome="gave_up" if give_up else "retry", error=type(exc).__name__,
                duration_ms=round((time.monotonic() - start) * 1000), input_tokens=0, output_tokens=0)
            if give_up:
                if isinstance(exc, openai.APITimeoutError):
                    raise ProviderError(504, "The model did not answer in time.") from exc
                if status == 429:
                    raise ProviderError(503, "The model provider is rate-limiting us.") from exc
                raise ProviderError(502, "The model provider failed.") from exc
            time.sleep(wait)
            continue
        usage = resp.usage
        log(prompt_version=PROMPT_VERSION, model=model, attempt=attempt, repair=repair, outcome="ok",
            duration_ms=round((time.monotonic() - start) * 1000),
            input_tokens=usage.prompt_tokens if usage else 0, output_tokens=usage.completion_tokens if usage else 0)
        message = resp.choices[0].message
        if getattr(message, "refusal", None):
            raise Refused(message.refusal)
        return message.content or ""
    raise ProviderError(502, "The model provider failed.")


def parse(raw: str) -> TriageResult:
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object in the answer")
    return TriageResult.model_validate_json(raw[start:end + 1])


def short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}"
                         for e in exc.errors(include_input=False, include_url=False))
    return str(exc)


def quarantine(note: str, error: str, raws: list[str]) -> None:
    QUARANTINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with QUARANTINE_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "prompt_version": PROMPT_VERSION,
                            "model": os.getenv("LLM_MODEL"), "input": note, "error": error,
                            "raw_answers": raws}, ensure_ascii=False) + "\n")


@app.post("/tasks/triage", response_model=TriageResult)
def triage(body: TriageRequest):
    if os.getenv("LLM_ENABLED", "true").strip().lower() == "false":
        return FALLBACK
    if os.getenv("LLM_STUB") == "1":
        return STUB

    messages = [
        {"role": "system", "content": PROMPT_PATH.read_text(encoding="utf-8")},
        {"role": "user", "content": json.dumps(body.text, ensure_ascii=False)},
    ]
    raws: list[str] = []
    try:
        for repair in (False, True):
            raw = call_model(messages, repair)
            raws.append(raw)
            if "{" not in raw and REFUSAL_RE.match(raw.strip()):
                raise Refused(raw)
            try:
                return parse(raw)
            except (ValueError, ValidationError) as exc:
                error = short_error(exc)
            messages = messages + [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": f"Your previous answer was rejected for this reason: {error}\n"
                                            "Return only corrected JSON matching the schema."},
            ]
    except Refused as exc:
        quarantine(body.text, "refused", raws or [str(exc)])
        return JSONResponse(status_code=422, content={"error": "The model declined to sort this note."})
    except ProviderError as exc:
        return JSONResponse(status_code=exc.status, content={"error": exc.message})

    quarantine(body.text, error, raws)
    return JSONResponse(status_code=422,
                        content={"error": "The model's answer did not match the schema after one repair."})
