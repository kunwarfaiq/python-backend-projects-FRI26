"""POST /tasks/triage - a messy to-do note in, a schema-checked category + priority out (A17)."""

import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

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
    # Stage 2 wires the real model call in here. Until then: say so, don't fake an answer.
    return JSONResponse(status_code=501, content={"error": "Model call not wired yet; set LLM_STUB=1"})
