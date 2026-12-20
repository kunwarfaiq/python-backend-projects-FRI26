Containerize my FastAPI task CRUD API so it runs on PostgreSQL in Docker, started with one command. Follow these rules exactly.

Stack
- Python 3.12, FastAPI, psycopg 3. Dockerfile + compose.yaml with services `api` and `db`.
- Pin the database image to postgres:17-alpine and mount the named volume at /var/lib/postgresql/data.
- `db` gets a healthcheck using pg_isready; `api` uses depends_on with condition: service_healthy so it never starts before Postgres accepts connections. Both services restart: unless-stopped.
- Add a .dockerignore so .env, .git and caches are NEVER copied into the image. In the Dockerfile copy only requirements.txt and the app code (no `COPY . .`).

Secrets / config
- .env holds POSTGRES_USER, POSTGRES_PASSWORD and POSTGRES_DB only; the password must be written in exactly one place. compose builds the app's DATABASE_URL from those three variables and points it at the service name `db`. Commit a .env.example with placeholder values; nothing is hardcoded in compose or code.
- The app reads DATABASE_URL from the environment and fails with a clear message if it is missing.

Database
- On startup (FastAPI lifespan, not on_event): CREATE TABLE IF NOT EXISTS tasks (id SERIAL PRIMARY KEY, title TEXT NOT NULL, done BOOLEAN NOT NULL DEFAULT FALSE); seed "Buy groceries" (false), "Read a book" (true), "Walk the dog" (false) only if the table is empty, in one transaction.
- %s placeholders for every value.

HTTP contract (must not change)
- GET /tasks -> 200 array of {id, title, done}. GET /tasks/{id} -> 200 or 404 {"error": "Task not found"}.
- POST /tasks {"title"} -> 201 created task; title is trimmed; done starts false.
- PUT /tasks/{id} is a PARTIAL update (title and/or done; unsent fields keep their values; unknown fields rejected).
- DELETE /tasks/{id} -> 204 empty body, or 404.
- Every invalid request returns 400 (never 422) with {"error": "<message>"}: invalid JSON, missing title on POST, title not a string or blank after trimming, done not a boolean, empty PUT body, unknown fields.
