# Task API

A CRUD to-do API built with **FastAPI**. It stores tasks in **PostgreSQL**, and the API and the database each run in their own **Docker** container. One command starts the whole stack.

The storage has moved three times while the API stayed the same:

| Assignment | Where tasks live | What runs it |
|------------|------------------|--------------|
| A1 | a Python list in memory | the app itself (lost on restart) |
| A2 | a `tasks.db` file | SQLite (see git tag [`a2`](../../tree/a2)) |
| **A3 (now)** | **rows in Postgres** | **a database server in a container** |

---

## Quick Start (one command)

You need **Docker** with **Docker Compose**, for example Docker Engine in WSL2 Ubuntu or Docker Desktop.

```bash
git clone https://github.com/kunwarfaiq/crud-api.git
cd crud-api
cp .env.example .env        # then set your own password in .env
docker compose up
```

- API: **http://localhost:8000**
- Swagger docs: **http://localhost:8000/docs**

On first start, Postgres creates the `tasks` database and the app creates the `tasks` table and seeds three example tasks. You don't need any manual database setup.

To stop everything, run `docker compose down`. Your tasks are kept in the `taskdata` volume, so the next `docker compose up` brings them back. To start completely fresh, use `docker compose down -v`, which also deletes the volume.

---

## Configuration (`.env`)

All credentials come from environment variables. Nothing is hardcoded in the code or in `compose.yaml`.
`.env` is **git-ignored**. [`.env.example`](.env.example) is committed with placeholder values, so you can see which keys to set.

| Variable | Used by | Example |
|----------|---------|---------|
| `POSTGRES_USER` | the `db` container (creates this user) and the `api` connection string | `postgres` |
| `POSTGRES_PASSWORD` | the same two places | `change-me` |
| `POSTGRES_DB` | the same two places (the database name) | `tasks` |
| `DATABASE_URL` | the app, when run **outside** Docker (`uvicorn main:app`) | `postgres://postgres:change-me@localhost:5432/tasks` |

Inside compose, the app's `DATABASE_URL` is built from the three `POSTGRES_*` values and points at the service name **`db`**, not `localhost`. Inside the compose network, `localhost` would mean the API container itself.

---

## Endpoints

| Method   | Path             | Description                | Success | Error     |
|----------|------------------|----------------------------|---------|-----------|
| `GET`    | `/`              | API metadata               | 200     | —         |
| `GET`    | `/health`        | Health check               | 200     | —         |
| `GET`    | `/tasks`         | List tasks (`?done=`, `?search=`, `?sort=title`, `?limit=`, `?offset=`) | 200 | 400 |
| `GET`    | `/tasks/{id}`    | Get one task               | 200     | 404       |
| `POST`   | `/tasks`         | Create a task              | 201     | 400       |
| `PUT`    | `/tasks/{id}`    | Update title and/or done   | 200     | 400, 404  |
| `DELETE` | `/tasks/{id}`    | Delete a task              | 204     | 404       |
| `GET`    | `/stats`         | Total / done / open counts | 200     | —         |
| `POST`   | `/reset`         | Restore the 3 seed tasks   | 200     | —         |

Every error response is JSON: `{"error": "..."}`.

### Example (`curl -i` against the running stack)

```
$ curl -i -X POST http://localhost:8000/tasks -H "Content-Type: application/json" -d '{"title":"Buy milk"}'
HTTP/1.1 201 Created
date: Sun, 20 Dec 2026 11:36:56 GMT
server: uvicorn
content-length: 40
content-type: application/json

{"id":4,"title":"Buy milk","done":false}

$ curl -i http://localhost:8000/tasks/99
HTTP/1.1 404 Not Found
date: Sun, 20 Dec 2026 11:36:57 GMT
server: uvicorn
content-length: 29
content-type: application/json

{"error":"Task 99 not found"}
```

---

## Swagger UI

Interactive API docs are served at **http://localhost:8000/docs**:

![Swagger UI](docs/swagger.png)

---

## The data in Postgres

![psql showing the tasks table and its rows](docs/postgres-data.png)

You can look at the rows yourself while the stack is running:

```bash
docker compose exec db psql -U postgres -d tasks
tasks=# \dt
tasks=# SELECT * FROM tasks;
tasks=# \q
```

### Schema

```sql
CREATE TABLE IF NOT EXISTS tasks (
    id    SERIAL  PRIMARY KEY,           -- Postgres hands out ids
    title TEXT    NOT NULL,
    done  BOOLEAN NOT NULL DEFAULT FALSE
);
```

The three seed tasks are inserted **only when the table is empty**. The check and the inserts run in one transaction, with the table locked, so restarting (or two app instances starting at once) never duplicates them.

---

## How it's built

| File | Responsibility |
|------|----------------|
| `main.py` | HTTP layer: routes, validation, status codes. These stayed the same from A1 through A3. |
| `db.py` | **Repository**, the only module that talks to the database. It uses psycopg 3 with `%s` placeholders (parameterized queries) everywhere. |
| `Dockerfile` | Multi-stage build of the API image on `python:3.12-alpine`, running uvicorn as a non-root user. |
| `compose.yaml` | Two services, `api` and `db` (`postgres:17-alpine`), plus a named volume `taskdata` for the rows. |
| `.env.example` | The keys you need to set. Copy it to `.env`. |

Details worth knowing:
- **`depends_on: condition: service_healthy`.** The `db` service has a `pg_isready` healthcheck, so the API only starts once Postgres actually accepts connections, not merely once its container exists.
- **Pinned `postgres:17-alpine`.** The alpine variant is smaller. Postgres 18+ moved its data directory, so the unpinned `postgres` image would ignore a volume mounted at `/var/lib/postgresql/data`.
- **`.dockerignore`** keeps `.env`, `.git` and other local files out of the image, so secrets are never baked into it.

---

## Running without Docker for the app (development)

Postgres still runs in Docker, and the app runs directly on your machine:

```bash
docker compose up -d db              # just the database, published on localhost:5432
pip install -r requirements.txt
uvicorn main:app --reload            # reads DATABASE_URL from .env
```

---

## Tests

```bash
python -m unittest -v
```

`test_api.py` has 15 endpoint tests that replay the A1 `curl` session over HTTP. They run against a separate **`tasks_test`** database on the same server, which is created automatically, so your real tasks are never touched. Postgres must be running (for example with `docker compose up -d db`).

### Proof the swap didn't change the API

The same tests have now run against **three storage engines**:

| Version | Storage | Endpoint tests (13) | Persistence/seed tests (2) |
|---------|---------|:---:|:---:|
| A1 (commit `d980cd5`) | Python list | pass | restart test fails (expected: memory has no persistence) |
| A2 (tag `a2`) | SQLite file | pass | pass |
| A3 (now) | Postgres in Docker | pass | pass |

Between A2 and A3, **not one assertion changed**. Comparing the test bodies (`git show a2:test_api.py` against the current file) finds a single difference, a renamed comment. Only the fixture changed: it used to point at a temporary SQLite file and now points at a `tasks_test` Postgres database.

**Why that proves storage is "just an implementation detail":** the tests act like a client. They only send HTTP requests and check status codes and JSON, so they can't see whether a task lives in a list, a file or a database server. Identical tests passing on all three engines means the API's contract held while everything under it was replaced. That works because all SQL lives in one module, `db.py` (the *repository*), and the routes in `main.py` only call its functions. **A15 (Layered architecture)** formalizes exactly this boundary: routes → service → repository. Keeping that seam clean makes changes like "swap the database" or "add a cache" touch one layer instead of the whole app.

---

## Extras

### The mortality experiment (why volumes exist)

**Without a volume.** I ran Postgres with no `-v`, created a table with two rows, removed the container, and started a fresh one from the same image:

```
$ docker run --name mortal ... postgres:17-alpine        # note: no -v
rows before rm: 2
$ docker rm -f mortal
$ docker run --name mortal ... postgres:17-alpine        # fresh container, same image
tasks table after rm: does not exist
```

**With the `taskdata` volume (this stack).** I created two tasks, ran `docker compose down` (which removes both containers) and then `docker compose up`, and both tasks were still there:

```
before down: ... {"id":4,"title":"Survive compose down"}, {"id":5,"title":"Me too"}]
after up:    ... {"id":4,"title":"Survive compose down"}, {"id":5,"title":"Me too"}]
```

A container's own filesystem is thrown away with the container, so a database that only writes there loses everything on `docker rm`. A volume is storage that lives *outside* the container, so the next container that mounts it picks up exactly where the last one left off.

### A real health check

`GET /health` runs `SELECT 1` against Postgres:

```
db up:    HTTP/1.1 200 OK                   {"status":"ok","db":"ok"}
db down:  HTTP/1.1 503 Service Unavailable  {"status":"error","db":"unreachable"}
```

The `api` service in `compose.yaml` has a Docker healthcheck that calls this endpoint, so `docker compose ps` shows `(healthy)` only when the API **and** its database both answer.

**What a load balancer does with it:** it calls `/health` on every app instance every few seconds and stops sending user traffic to any instance that returns an error. Users never reach an instance that can't talk to its database.

### Index on `done`, with `EXPLAIN ANALYZE`

`GET /tasks?done=true` filters on `done`, so the app creates:

```sql
CREATE INDEX IF NOT EXISTS idx_tasks_done ON tasks (done);
```

With only 3 rows, Postgres reads the whole table no matter what. So I measured on a throwaway database with the same table filled with **200,000 tasks (1% done)**:

```
===== BEFORE index =====
 Seq Scan on tasks  (cost=0.00..3178.00 rows=1967 width=16) (actual time=0.021..15.266 rows=2000 loops=1)
   Filter: done
   Rows Removed by Filter: 198000
 Execution Time: 15.368 ms

===== AFTER index =====
 Index Scan using idx_tasks_done on tasks  (cost=0.29..221.64 rows=2007 width=16) (actual time=0.068..1.175 rows=2000 loops=1)
   Index Cond: (done = true)
 Execution Time: 1.291 ms
```

**About 12× faster.** Before the index, Postgres read all 200,000 rows and threw away 198,000 of them (`Seq Scan`). With the index, it jumps straight to the 2,000 matching rows (`Index Scan`). The index only helps because done tasks are rare here. If half the rows matched, reading the whole table would be just as fast.

### Multi-stage Dockerfile: image size before and after

| Dockerfile | Image size |
|------------|-----------:|
| Before: single stage, `python:3.12-slim` | **233 MB** |
| Single stage, `python:3.12-alpine` (measured for comparison) | 130 MB |
| **After: multi-stage, alpine, pip removed from the runtime** | **117 MB** |

That's **50% smaller**. Most of the saving came from the smaller **alpine** base. The multi-stage build itself only helped once I used it properly. My first multi-stage attempt was 134 MB, *bigger* than a plain alpine build, because the copied virtualenv still contained its own pip. Removing pip in the build stage, which the app never needs at runtime, brought it down to 117 MB. Multi-stage builds save the most when the build stage needs heavy tools such as compilers. This project installs prebuilt wheels, so there was less to leave behind. The runtime stage also runs as a **non-root user** (`appuser`).

---

## Stage 6: AI vs me

For both storage migrations, I wrote a prompt from memory, had an AI generate the code **in quarantine** in [`ai-version/`](ai-version/), ran my own checkpoints against it, diffed it against my code, then improved the prompt and regenerated once. My hand-built code in the repo root is the submission and was never touched.

To compare fairly, I wrote [`ai-version/check_contract.py`](ai-version/check_contract.py), which fires the 12 A1 contract rules (status codes and `{"error": ...}` bodies) at any running version. **My API passes 12/12.**

### Results at a glance

| | Round 1 (first prompt) | Round 2 (improved prompt) |
|---|---|---|
| **A2: memory → SQLite** | 7/12 contract. Seed-once and persistence OK. `tasks.db` lands in whatever folder you start from | **12/12**. `tasks.db` stays next to `main.py` |
| **A3: Postgres + Docker** | **Crashed on the first `docker compose up`**. 7/12 contract. **`.env` password baked into the image** | Starts first time. **12/12**. No secret in the image. Password in one place |

### A2 rematch (memory → SQLite)

<details>
<summary><b>My prompt, round 1</b> (<a href="ai-version/a2-sqlite/prompt-v1.md">prompt-v1.md</a>)</summary>

> I have a FastAPI to-do API that keeps tasks in a Python list in memory. Move the storage to SQLite using Python's built-in sqlite3 module.
>
> - Use a database file called tasks.db that is created automatically if it doesn't exist.
> - On startup, create a table `tasks` if it doesn't exist, with columns: id (integer primary key, assigned by the database), title (text), done (boolean stored as 0/1).
> - Seed three example tasks, but only when the table is empty, so restarting doesn't duplicate them.
> - Keep the same five endpoints: GET /tasks, GET /tasks/{id}, POST /tasks, PUT /tasks/{id}, DELETE /tasks/{id}.
> - POST takes {"title": "..."}; a missing or empty title returns 400; success returns 201 with the new task including its id. New tasks start with done = false.
> - PUT updates the title and done fields.
> - An unknown id returns 404 with {"error": "Task not found"}.
> - DELETE returns 204 with an empty body.
> - Use parameterized queries (? placeholders) for everything; never put user input into the SQL string.
</details>

**What it did better**
- **Typed request bodies.** It used Pydantic models (`TaskCreate`, `TaskUpdate`), so Swagger at `/docs` shows the request schema automatically. My `main.py` parses `await request.json()` by hand, so my docs show no body schema at all.
- **Much less code.** It's 109 lines in one file against my 419 across `main.py` and `db.py`. Part of that gap is my extras (search, stats, reset), but my hand-written validation `if` chains are also longer than its declarative models.
- **It matched the assignment's 404 text exactly** (`"Task not found"`). Mine says `"Task 4 not found"`, because I kept A1's wording.

**What it got wrong or quietly ignored** (all measured with `check_contract.py`)
- **422 instead of 400.** A missing title returned FastAPI's default `422` with a `{"detail": [...]}` body.
- **Wrong error shape.** A blank title did return 400, but as `{"detail": "Title cannot be empty"}` instead of `{"error": ...}`, so any client reading `error` breaks.
- **Partial update broken.** `PUT {"done": true}` returned 422, because it requires *both* fields.
- **Empty titles saved.** `PUT {"title": ""}` returned 200 and wrote an empty title into the database. Validation only existed on POST.
- **`tasks.db` follows the working directory.** Starting the server from another folder silently created a second, empty database. I'd hit this myself and fixed it with `Path(__file__)`.
- Titles weren't trimmed, it used the deprecated `@app.on_event`, and connections aren't closed if a query raises.

**What my prompt forgot, and what the AI silently decided**: I never said *how* errors look (400 vs 422, `error` vs `detail`), that PUT is a partial update, that PUT validates titles too, or where the database file lives. The AI filled every gap with a framework default.

**Round 2** ([prompt-v2.md](ai-version/a2-sqlite/prompt-v2.md)): **Spelling out the 400 + `{"error"}` rule, partial PUT, trimming and the file location took the AI from 7/12 to 12/12.**

### A3 rematch (Postgres + Docker)

<details>
<summary><b>My prompt, round 1</b> (<a href="ai-version/a3-postgres/prompt-v1.md">prompt-v1.md</a>)</summary>

> Containerize my FastAPI task CRUD API so it runs on PostgreSQL in Docker.
>
> - Python, FastAPI, and psycopg 3 as the Postgres driver.
> - Write a Dockerfile for the API and a docker compose file with two services: `api` (built from the Dockerfile) and `db` (the official postgres image).
> - The database password must come from a .env file, never hardcoded. Add a .env.example with the keys.
> - Use a named volume for the Postgres data so tasks survive `docker compose down` and `up`.
> - On startup the app creates a `tasks` table if it doesn't exist (id serial primary key, title text, done boolean) and seeds three example tasks only if the table is empty.
> - Same five endpoints and behaviour as before: GET /tasks, GET /tasks/{id}, POST /tasks (201; missing or empty title -> 400), PUT /tasks/{id}, DELETE /tasks/{id} (204). Unknown id -> 404 with {"error": "Task not found"}.
> - Parameterized queries only.
> - Everything should start with one command: docker compose up.
</details>

**What it did better**
- **One query for PUT** (round 2): `UPDATE … SET title = COALESCE(%s, title), done = COALESCE(%s, done) … RETURNING` does a partial update in a single round trip. Mine does a `SELECT` and then an `UPDATE`: two round trips, with a small window where another request could change the row in between.
- **`RETURNING id, title, done` straight from the route**, with psycopg's `dict_row`. No row-to-dict helper needed.
- **A shorter compose file.** `env_file: .env` is less typing than building the URL. That shortcut is exactly what caused its secret problems below, though.

**What it got wrong or quietly ignored** (measured)
- **The first `docker compose up` failed.** `depends_on: [db]` only waits for the container to *exist*. The API connected while Postgres was still initializing, got `Connection refused`, and **exited** (no restart policy). It only worked on a second `up`. Mine uses a `pg_isready` healthcheck with `condition: service_healthy`.
- **The secret was baked into the image.** Its Dockerfile does `COPY . .` with no `.dockerignore`. Inside the built image, `/app/.env` contained `POSTGRES_PASSWORD=changeme`, so anyone who pulls the image gets the password. Mine copies only `main.py db.py`, and `.dockerignore` excludes `.env`.
- **The password was written twice** in its `.env.example`, once in `POSTGRES_PASSWORD` and again inside `DATABASE_URL`. Change one and the app silently can't log in. Mine builds `DATABASE_URL` from the three `POSTGRES_*` values in `compose.yaml`.
- **The same 7/12 contract failures** as the A2 round 1 version: 422s, `detail` instead of `error`, no partial PUT, empty titles saved.
- **A bigger image.** It's 233 MB (single-stage `slim`) against my 117 MB (multi-stage alpine), and it runs as root.

**What my prompt forgot, and what the AI silently decided**: startup ordering (it picked a bare `depends_on`), what must stay out of the image (it picked `COPY . .`), where the password lives (it put it in two places), the error format again, and image size. It also chose `postgres:16`. That was a fine choice, but I didn't ask for any specific version.

**Round 2** ([prompt-v2.md](ai-version/a3-postgres/prompt-v2.md)): **Adding the healthcheck rule, `.dockerignore` with explicit `COPY`, a single-source password and the full HTTP contract made it start first time with 12/12 and no secret in the image. It's still 233 MB, because I never asked for a slim image.**

### The lesson

Both first prompts produced code that *ran*, and a quick demo would have looked fine. Every real bug came from something I didn't specify, and I only knew what to specify, and what to test for, because I had built it by hand first. The AI's output was exactly as good as my specification.

---

## Tech Stack

- Python 3.12, FastAPI, Uvicorn
- PostgreSQL 17 (Docker image `postgres:17-alpine`)
- psycopg 3 (Postgres driver), python-dotenv
- Docker + Docker Compose

---

## History: A2 (SQLite)

The full A2 version, with its README, is preserved under the git tag [`a2`](../../tree/a2). Highlights:
- Storage was a single `tasks.db` file. SQLite was chosen because it needs zero setup and survives restarts.
- The same rows the API served, seen in **DB Browser for SQLite** (`done` is stored as `0`/`1`):

  ![tasks.db open in DB Browser for SQLite](docs/db-browser.png)

- Stage 4 explored SQL by hand. For example, `SELECT * FROM tasks WHERE done = 1;` returned only the one completed task, and changes made in the database showed up in the API instantly, because both read the same file.
- The same `test_api.py` passed against the A1 in-memory version (except the persistence test). That was the first proof that storage is an implementation detail.
