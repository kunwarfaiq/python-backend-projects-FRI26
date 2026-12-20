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
