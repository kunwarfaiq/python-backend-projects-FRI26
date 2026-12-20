Build a small FastAPI app (Python) with one endpoint, POST /tasks/triage, that uses an LLM to sort a messy to-do note.

- Input: JSON {"text": string, 1-500 characters}. Invalid input returns 400 naming the field, before any model call.
- Output: {"category": one of work|personal|errand|health|learning|other, "priority": one of low|normal|high, "confidence": number 0-1, "reason": one short sentence, max 200 characters}. Define it as a Pydantic model with enums.
- Use the `openai` Python client against any OpenAI-compatible provider, configured only by the env vars LLM_BASE_URL, LLM_API_KEY and LLM_MODEL (load .env with python-dotenv).
- The system prompt lives in a file, prompts/triage-v1.md. Write it: the role, the exact output shape, the rules (never invent a category, only JSON), what to do when unsure (category "other" with confidence below 0.5) and two or three examples. Send the user's note as a separate user message. Temperature 0.
- Parse the model's answer (strip code fences), validate it with the Pydantic model. If it fails, make one repair call that includes the validation error. If that fails too, return 422 and log it to logs/quarantine.jsonl.
- Timeout 30 seconds (configurable with LLM_TIMEOUT_SECONDS). Retry timeouts, 429 and 5xx with exponential backoff; never retry 401.
- Log each model call's token counts and duration.
- LLM_STUB=1 returns a fixed valid answer without calling the model. LLM_ENABLED=false is a kill switch that returns a safe fallback answer without calling the model.

Files: main.py, prompts/triage-v1.md, requirements.txt. Run with `uvicorn main:app`.
