# Task API

A lightweight CRUD to-do service built with **FastAPI** and stored in **SQLite**.
Tasks live in a file called `tasks.db`, so your data **survives a server restart**.

---

## Assignment A3: Postgres in Docker

The storage is moving for the third time: **memory (A1) → SQLite (A2) → PostgreSQL in a container (A3)**. The SQLite version is preserved under the git tag [`a2`](../../tree/a2).

### Start Postgres (Stage 0)

```bash
docker run --name taskdb -e POSTGRES_PASSWORD=dev -e POSTGRES_DB=tasks \
  -p 5432:5432 -v taskdata:/var/lib/postgresql/data -d postgres:17-alpine
```

- `docker ps` shows that the `taskdb` container is running.
- `docker exec -it taskdb psql -U postgres -d tasks` opens a SQL prompt inside the container. Type `\dt` to list tables and `\q` to quit.
- The image is pinned to `postgres:17-alpine`. The alpine variant is smaller, and Postgres 18+ moved its data directory to `/var/lib/postgresql`, so the unpinned `postgres` image would ignore a volume mounted at `/var/lib/postgresql/data`.

---

## Quick Start

```bash
# 1. Install dependencies (once)
pip install -r requirements.txt

# 2. Start the project: this is the one command you need
uvicorn main:app --reload
```

On first start the app creates `tasks.db`, creates the `tasks` table, and seeds three example tasks. You don't need any manual database setup.

The API is now live at **http://localhost:8000**.  
Interactive Swagger docs are at **http://localhost:8000/docs**.

---

## Endpoints

| Method   | Path             | Description                | Success | Error     |
|----------|------------------|----------------------------|---------|-----------|
| `GET`    | `/`              | API metadata               | 200     | —         |
| `GET`    | `/health`        | Health check               | 200     | —         |
| `GET`    | `/tasks`         | List tasks (`?done=`, `?search=`, `?sort=title`, `?limit=`, `?offset=`) | 200 | 400 |
| `GET`    | `/stats`         | Total / done / open counts | 200     | —         |
| `POST`   | `/reset`         | Restore the 3 seed tasks   | 200     | —         |
| `GET`    | `/tasks/{id}`    | Get one task               | 200     | 404       |
| `POST`   | `/tasks`         | Create a task              | 201     | 400       |
| `PUT`    | `/tasks/{id}`    | Update title and/or done   | 200     | 400, 404  |
| `DELETE` | `/tasks/{id}`    | Delete a task              | 204     | 404       |

---

## Example Session (`curl -i`)

```
$ curl -i -X POST http://localhost:8000/tasks -H 'Content-Type: application/json' -d '{"title":"Buy milk"}'
HTTP/1.1 201 Created
content-type: application/json

{"id":4,"title":"Buy milk","done":false}

$ curl -i http://localhost:8000/tasks
HTTP/1.1 200 OK
content-type: application/json

[{"id":1,"title":"Buy groceries","done":false},{"id":2,"title":"Read a book","done":true},{"id":3,"title":"Walk the dog","done":false},{"id":4,"title":"Buy milk","done":false}]

$ curl -i http://localhost:8000/tasks/4
HTTP/1.1 200 OK
{"id":4,"title":"Buy milk","done":false}

$ curl -i -X PUT http://localhost:8000/tasks/4 -H 'Content-Type: application/json' -d '{"done":true}'
HTTP/1.1 200 OK
{"id":4,"title":"Buy milk","done":true}

$ curl -i -X DELETE http://localhost:8000/tasks/4
HTTP/1.1 204 No Content

$ curl -i http://localhost:8000/tasks/99
HTTP/1.1 404 Not Found
{"error":"Task 99 not found"}
```

---

## Swagger UI

<img width="965" height="631" alt="image" src="https://github.com/user-attachments/assets/e0184e72-c5d9-4227-8377-e292f9707fef" />

---

## Tech Stack

- Python 3.10+
- FastAPI
- Uvicorn
- SQLite (Python built-in `sqlite3`)

---

## Data Storage: SQLite

### Why SQLite?

- **Single file.** The whole database is `tasks.db`. There is no database server to install, run, or configure.
- **Zero setup.** Python ships with `sqlite3` in the standard library, so there's nothing extra to `pip install`.
- **Survives restarts.** In Assignment 1 the tasks lived in a Python list and were lost every time the server restarted. Now each task is a row on disk, so it's still there after a restart.
- **Real SQL.** I can open the same file in DB Browser for SQLite and query it by hand while the API is running.

### Where the database lives

- `tasks.db` is created **automatically** in the project folder (next to `db.py`) the first time the app starts.
- It is listed in **`.gitignore`**, so it's never committed and every fresh clone starts with a clean database.
- To start over, stop the server, delete `tasks.db`, and start the server again. You get a new file with the three seed tasks.

### Schema

```sql
CREATE TABLE IF NOT EXISTS tasks (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,  -- the database hands out ids
    title TEXT    NOT NULL,
    done  INTEGER NOT NULL DEFAULT 0          -- boolean stored as 0 / 1
);
```

The three seed tasks are inserted **only when the table is empty** (the app runs `SELECT COUNT(*)` first), so restarting never duplicates them.

### How the code is split

| File | Responsibility |
|------|----------------|
| `main.py` | HTTP layer: routes, validation, status codes. These are the same endpoints and responses as Assignment 1. |
| `db.py` | Storage layer: every SQL query lives here, and each one uses `?` placeholders (parameterized queries). |

Only `db.py` (the storage layer) changed when moving from memory to SQLite. Clients send the same requests and get the same responses as before.

### DB Browser for SQLite

![tasks.db open in DB Browser for SQLite](docs/db-browser.png)

---

## Stage 4 — SQL by hand

With the server running, I opened `tasks.db` directly and ran these queries in the "Execute SQL" tab (the same queries are reproducible with Python's built-in `sqlite3`):

| Query | What came back |
|-------|----------------|
| `SELECT * FROM tasks;` | All 4 rows: `(1, 'Buy groceries', 0)`, `(2, 'Read a book', 1)`, `(3, 'Walk the dog', 0)`, `(4, 'Buy milk', 0)` |
| `SELECT * FROM tasks WHERE done = 1;` | Only `(2, 'Read a book', 1)` |
| `SELECT COUNT(*) FROM tasks;` | `4` |
| `UPDATE tasks SET done = 1;` | 4 rows affected → `GET /tasks` immediately showed every task with `"done": true` |
| `DELETE FROM tasks WHERE done = 1;` | 4 rows affected → `GET /tasks` immediately returned `[]` |

**Example query:** `SELECT * FROM tasks WHERE done = 1;` returned only the one completed task, `Read a book`. The `done` column stores booleans as `0`/`1`, and the API turns them back into `false`/`true`.

**What I noticed:** I never restarted the server. Each change I made by hand showed up in the next API call, because the API and the SQL tool read the **same file**. Nothing needs syncing, because there is only one source of truth. (Afterwards I called `POST /reset` to restore the three seed tasks.)

---

## Extras: letting the database do the work

| Feature | Request | SQL behind it |
|---------|---------|---------------|
| Search | `GET /tasks?search=milk` | `WHERE title LIKE ? ESCAPE '\'` with `%milk%` (`%` and `_` are escaped so they match literally) |
| Filter by status | `GET /tasks?done=true` | `WHERE done = ?` |
| Sort alphabetically | `GET /tasks?sort=title` | `ORDER BY title COLLATE NOCASE` (column names can't be `?` parameters, so the sort column comes from a fixed whitelist) |
| Paging | `GET /tasks?limit=2&offset=1` | `LIMIT ? OFFSET ?` |
| Statistics | `GET /stats` | `SELECT COUNT(*), SUM(done) FROM tasks` |

In Assignment 1, these filters were Python list comprehensions over every task. Now SQLite does the filtering and returns only the rows we asked for.

### Index

```sql
CREATE INDEX IF NOT EXISTS idx_tasks_done ON tasks (done);
```

**What an index is for:** it works like a book's index. SQLite can jump straight to the rows where `done = 1` instead of reading every row in the table.

### Transaction around the seed

The three seed inserts run inside one `BEGIN IMMEDIATE … COMMIT` transaction. **Why it matters:** the seed is all-or-nothing. A crash halfway through can't leave just 1 or 2 seed tasks behind. That half-finished state would also block the seed forever, because the table would no longer be empty.

---

## Proof the API didn't change

`test_api.py` contains 15 endpoint tests that replay the Assignment 1 `curl` session over HTTP: list, get, create, update, delete, and every 400/404 case. Each test runs against its own temporary database, so your real `tasks.db` is never touched.

```bash
python -m unittest -v
```

I also ran this **same test file against the Assignment 1 in-memory version** (commit `d980cd5`). The 13 endpoint tests passed on both versions. The only test that failed on the in-memory version was `test_data_survives_restart`, which is the one thing the database was added to fix.

**Why that's the proof:** the tests only send HTTP requests and check status codes and JSON. They know nothing about lists or SQL. Identical tests pass on both versions, so a client can't tell the storage changed. That's what "storage is just an implementation detail" means. The API is the promise, and the database is only where the promise is kept.

