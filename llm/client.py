"""Talking to the model: one OpenAI-compatible client, configured only from the environment (A17).

LLM_BASE_URL / LLM_API_KEY / LLM_MODEL decide the provider (Groq, OpenRouter, Ollama, ...).
The prompt is loaded from prompts/<LLM_PROMPT_VERSION>.md, never written inline in a route.
"""

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
TEMPERATURE = 0  # classification: same input should give the same answer, not creativity


def prompt_version() -> str:
    return os.getenv("LLM_PROMPT_VERSION", "triage-v1")


@lru_cache
def load_prompt(version: str) -> str:
    return (PROMPTS_DIR / f"{version}.md").read_text(encoding="utf-8")


@lru_cache
def get_client() -> OpenAI:
    return OpenAI(
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ["LLM_API_KEY"],
        timeout=30.0,
        max_retries=0,
    )


def model_name() -> str:
    return os.environ["LLM_MODEL"]


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int


def complete(system_prompt: str, note: str, repair: tuple[str, str] | None = None) -> Completion:
    """One model call. The note goes in its own user message, JSON-encoded, so it can never
    become part of the instructions or break out of its own quotes.

    repair=(broken_answer, error) turns this into the repair retry: the model sees its own
    rejected answer and exactly why it was rejected.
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
    res = get_client().chat.completions.create(model=model_name(), temperature=TEMPERATURE, messages=messages)
    usage = res.usage
    return Completion(
        text=res.choices[0].message.content or "",
        input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        output_tokens=getattr(usage, "completion_tokens", 0) or 0,
    )
