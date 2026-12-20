"""The contract for POST /tasks/triage, written down before any model is called (A17).

TriageRequest is what a caller may send; TriageResult is the ONLY shape the endpoint
ever returns. The two closed lists from JOB-CARD.md are enums: a model answer with a
category or priority outside them is a validation failure, never a new category.
"""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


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

    text: str = Field(min_length=1, max_length=500, description="The messy to-do note, 1-500 characters",
                      examples=["pay electricity bill before friday!!"])


class TriageResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Category
    priority: Priority
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1, max_length=200)
