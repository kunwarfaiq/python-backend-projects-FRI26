"""
To-do triage API.

POST /tasks/triage  ->  sorts a messy to-do note into a category and priority using an LLM.

Environment variables:
    LLM_BASE_URL, LLM_API_KEY, LLM_MODEL   provider configuration
    LLM_TIMEOUT_SECONDS                    request timeout (default 30)
    LLM_STUB=1                             return a fixed answer, no model call
    LLM_ENABLED=false                      kill switch, return a fallback answer
"""

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError
from pydantic import BaseModel, Field, ValidationError

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("triage")

BASE_DIR = Path(__file__).resolve().parent
PROMPT_PATH = BASE_DIR / "prompts" / "triage-v1.md"
QUARANTINE_PATH = BASE_DIR / "logs" / "quarantine.jsonl"

MAX_RETRIES = 3


# ---------------------------------------------------------------- schemas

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
    text: str = Field(..., min_length=1, max_length=500)


class TriageResponse(BaseModel):
    category: Category
    priority: Priority
    confidence: float = Field(..., ge=0, le=1)
    reason: str = Field(..., max_length=200)


STUB_RESPONSE = TriageResponse(category=Category.other, priority=Priority.normal, confidence=1.0,
                               reason="Stub response.")
FALLBACK_RESPONSE = TriageResponse(category=Category.other, priority=Priority.normal, confidence=0.0,
                                   reason="LLM triage is disabled.")


# ---------------------------------------------------------------- app

app = FastAPI(title="To-do Triage API")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=400, content={"detail": errors})


client = OpenAI(
    base_url=os.getenv("LLM_BASE_URL"),
    api_key=os.getenv("LLM_API_KEY"),
    timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "30")),
)


def load_system_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def call_llm(messages: list[dict]) -> str:
    """Call the model with retries on timeouts, rate limits and server errors."""
    for attempt in range(MAX_RETRIES):
        start = time.time()
        try:
            response = client.chat.completions.create(
                model=os.getenv("LLM_MODEL"),
                messages=messages,
                temperature=0,
            )
            duration_ms = int((time.time() - start) * 1000)
            usage = response.usage
            logger.info(
                "LLM call: prompt_tokens=%s completion_tokens=%s duration_ms=%s",
                usage.prompt_tokens if usage else None,
                usage.completion_tokens if usage else None,
                duration_ms,
            )
            return response.choices[0].message.content or ""
        except (APITimeoutError, APIConnectionError, RateLimitError) as e:
            logger.warning("LLM call failed (attempt %d): %s", attempt + 1, e)
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(2 ** attempt)
        except APIStatusError as e:
            if e.status_code >= 500 and attempt < MAX_RETRIES - 1:
                logger.warning("LLM server error (attempt %d): %s", attempt + 1, e)
                time.sleep(2 ** attempt)
                continue
            raise
    raise RuntimeError("unreachable")


def parse_response(raw: str) -> TriageResponse:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    data = json.loads(text)
    return TriageResponse(**data)


def quarantine(note: str, raw: str, error: str) -> None:
    QUARANTINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(QUARANTINE_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "input": note,
            "raw_output": raw,
            "error": error,
        }) + "\n")


@app.post("/tasks/triage", response_model=TriageResponse)
def triage(request: TriageRequest):
    if os.getenv("LLM_ENABLED", "true").lower() == "false":
        return FALLBACK_RESPONSE
    if os.getenv("LLM_STUB") == "1":
        return STUB_RESPONSE

    messages = [
        {"role": "system", "content": load_system_prompt()},
        {"role": "user", "content": request.text},
    ]

    try:
        raw = call_llm(messages)
    except Exception as e:
        logger.error("LLM call failed: %s", e)
        return JSONResponse(status_code=502, content={"error": "LLM call failed", "detail": str(e)})

    try:
        return parse_response(raw)
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        error = str(e)
        logger.warning("Invalid LLM output, attempting repair: %s", error)

    repair_messages = messages + [
        {"role": "assistant", "content": raw},
        {"role": "user", "content": f"Your previous answer was invalid: {error}. "
                                    "Return only corrected JSON matching the schema."},
    ]
    try:
        raw_repaired = call_llm(repair_messages)
    except Exception as e:
        logger.error("LLM repair call failed: %s", e)
        return JSONResponse(status_code=502, content={"error": "LLM call failed", "detail": str(e)})

    try:
        return parse_response(raw_repaired)
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        quarantine(request.text, raw_repaired, str(e))
        return JSONResponse(
            status_code=422,
            content={"error": "Model output failed validation", "detail": str(e), "raw_output": raw_repaired},
        )
