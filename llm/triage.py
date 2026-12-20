"""POST /tasks/triage - a messy to-do note in, a schema-checked category + priority out (A17)."""

import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from llm import client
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


@router.post(
    "/tasks/triage",
    response_model=TriageResult,
    summary="Triage a to-do note with an LLM",
    description="Sorts a messy to-do note into one category and one priority from fixed lists. "
                "Invalid input is rejected with 400 before any model call.",
    responses={400: {"description": "Invalid input",
                     "content": {"application/json": {"example": {"error": "body.text: Field required"}}}}},
)
def triage(body: TriageRequest):
    if stub_mode():
        return STUB_RESULT
    # Stage 2: real model call, raw text returned AS-IS for inspection only.
    # Stage 3 replaces this with parse -> validate -> repair -> quarantine.
    version = client.prompt_version()
    result = client.complete(client.load_prompt(version), body.text)
    return JSONResponse(content={"prompt_version": version, "model": client.model_name(),
                                 "raw_model_text": result.text})
