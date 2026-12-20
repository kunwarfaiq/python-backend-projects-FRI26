"""POST /tasks/triage - a messy to-do note in, a schema-checked category + priority out (A17)."""

import os

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from llm import cache, client, pipeline
from llm.schema import Category, Priority, TriageRequest, TriageResult

router = APIRouter(tags=["triage (A17)"])

# Stub mode: a fixed, schema-valid answer and zero model calls - for building and testing
# without spending quota.
STUB_RESULT = TriageResult(
    category=Category.errand,
    priority=Priority.normal,
    confidence=1.0,
    reason="Stub mode (LLM_STUB=1): fixed answer, no model was called.",
)


def stub_mode() -> bool:
    return os.getenv("LLM_STUB", "").strip() == "1"


# Kill switch: LLM_ENABLED=false stops every model call at once, no deploy needed (provider outage,
# bill spike, embarrassing answers). The caller gets this safe, deterministic answer instead:
# "other" with confidence 0 means "nobody looked at this yet", never a pretend classification.
FALLBACK_RESULT = TriageResult(
    category=Category.other,
    priority=Priority.normal,
    confidence=0.0,
    reason="Automatic triage is switched off right now; please sort this note by hand.",
)


def llm_enabled() -> bool:
    return os.getenv("LLM_ENABLED", "true").strip().lower() not in ("false", "0", "no", "off")


@router.post(
    "/tasks/triage",
    response_model=TriageResult,
    summary="Triage a to-do note with an LLM",
    description="Sorts a messy to-do note into one category and one priority from fixed lists. "
                "Invalid input is rejected with 400 before any model call. Header X-Triage-Source says "
                "where the answer came from: model, cache, stub (LLM_STUB=1) or fallback (LLM_ENABLED=false).",
    responses={
        400: {"description": "Invalid input",
              "content": {"application/json": {"example": {"error": "body.text: Field required"}}}},
        502: {"description": "The model provider failed (bad credentials, 5xx after retries)"},
        503: {"description": "The model provider is rate-limiting us (Retry-After set)"},
        504: {"description": "The model did not answer within LLM_TIMEOUT_SECONDS"},
        422: {"description": "The model's answer failed validation twice (quarantined)",
              "content": {"application/json": {"example": {
                  "error": "The model's answer did not match the schema, even after one repair attempt.",
                  "detail": "category: Input should be 'work', 'personal', 'errand', 'health', 'learning' or 'other'"}}}},
    },
)
def triage(body: TriageRequest, response: Response):
    if not llm_enabled():
        response.headers["X-Triage-Source"] = "fallback"
        return FALLBACK_RESULT
    if stub_mode():
        response.headers["X-Triage-Source"] = "stub"
        return STUB_RESULT
    cache_key = None
    if cache.enabled():
        cache_key = cache.key(body.text, client.prompt_version(), client.model_name())
        cached = cache.get(cache_key)
        if cached is not None:
            response.headers.update({"X-Triage-Source": "cache", "X-Triage-Prompt-Version": client.prompt_version()})
            return cached
    try:
        outcome = pipeline.run_triage(body.text)
    except client.LLMUnavailable as exc:
        # 504 when the model was too slow, 503 when rate-limited, 502 for other provider failures.
        headers = {"Retry-After": str(max(1, round(exc.retry_after)))} if exc.retry_after else None
        return JSONResponse(status_code=exc.http_status, content={"error": exc.message}, headers=headers)
    if outcome.result is None and outcome.refused:
        # A refusal is a normal response, not a crash: say so plainly, no repair was attempted.
        return JSONResponse(status_code=422, content={
            "error": "The model declined to sort this note.",
            "detail": "Refusals are not retried. The note was quarantined for review.",
        })
    if outcome.result is None:
        # Valid JSON or not, the model's answer broke the contract twice. The raw text stays in
        # logs/quarantine.jsonl; the caller gets a clear 422, never the model's words.
        return JSONResponse(status_code=422, content={
            "error": "The model's answer did not match the schema, even after one repair attempt.",
            "detail": outcome.error,
        })
    response.headers["X-Triage-Source"] = "model"
    response.headers["X-Triage-Prompt-Version"] = client.prompt_version()
    response.headers["X-Triage-Model"] = client.model_name() + (" +schema" if client.structured_output() else "")
    response.headers["X-Triage-Repairs"] = str(outcome.repairs)
    if cache_key:
        cache.put(cache_key, outcome.result)  # only validated answers are ever cached
    return outcome.result
