# ---- Stage 1: build ---------------------------------------------------------
# Install dependencies into an isolated virtualenv. pip, its cache and any build
# leftovers stay in this stage and never reach the final image.
FROM python:3.12-alpine AS build

RUN python -m venv /venv
COPY requirements.txt .
RUN /venv/bin/pip install --no-cache-dir -r requirements.txt \
 && /venv/bin/pip uninstall -y pip   # the app never needs pip at runtime

# ---- Stage 2: runtime -------------------------------------------------------
# Start again from a clean, small base and copy in only the finished virtualenv + code.
FROM python:3.12-alpine

COPY --from=build /venv /venv
ENV PATH="/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY main.py db.py auth.py ./
COPY llm/ ./llm/
COPY prompts/ ./prompts/

# Don't run as root inside the container
RUN adduser -D -H appuser && mkdir logs && chown appuser logs   # logs/quarantine.jsonl (A17)
USER appuser

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
