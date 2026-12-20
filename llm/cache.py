"""A small in-memory answer cache for /tasks/triage (A17 extra).

Key = sha256(prompt version + model + the note with whitespace/case normalised). The prompt
version and model are IN the key, so changing either makes yesterday's answers stale
automatically. Only validated answers are stored; failures, refusals and fallbacks never are.

Honest trade-off: to-do notes are mostly unique, so in real use the hit rate will be low.
It pays off for repeats (retries from a client, re-running the eval while developing).
"""

import hashlib
import os
import threading
import time
from collections import OrderedDict

from llm.schema import TriageResult

MAX_ENTRIES = 1000
TTL_SECONDS = 3600

_lock = threading.Lock()
_store: "OrderedDict[str, tuple[float, TriageResult]]" = OrderedDict()
stats = {"hits": 0, "misses": 0}


def enabled() -> bool:
    return os.getenv("LLM_CACHE", "on").strip().lower() not in ("off", "false", "0", "no")


def key(note: str, prompt_version: str, model: str) -> str:
    normalised = " ".join(note.lower().split())
    mode = "structured" if os.getenv("LLM_STRUCTURED", "off").strip().lower() in ("on", "1", "true", "strict") else "plain"
    day = time.strftime("%Y-%m-%d", time.gmtime())  # prompts with {today} change meaning every day
    return hashlib.sha256(f"{prompt_version}\n{model}\n{mode}\n{day}\n{normalised}".encode("utf-8")).hexdigest()


def get(k: str) -> TriageResult | None:
    with _lock:
        item = _store.get(k)
        if item is None or time.monotonic() - item[0] > TTL_SECONDS:
            _store.pop(k, None)
            stats["misses"] += 1
            return None
        _store.move_to_end(k)  # least-recently-used entries are evicted first
        stats["hits"] += 1
        return item[1]


def put(k: str, result: TriageResult) -> None:
    with _lock:
        _store[k] = (time.monotonic(), result)
        _store.move_to_end(k)
        while len(_store) > MAX_ENTRIES:
            _store.popitem(last=False)


def clear() -> None:
    with _lock:
        _store.clear()
        stats.update(hits=0, misses=0)
