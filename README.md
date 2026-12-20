# Task API

A lightweight in-memory CRUD to-do service built with **FastAPI**.

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the server
uvicorn main:app --reload
```

The API is now live at **http://localhost:8000**.  
Interactive Swagger docs are at **http://localhost:8000/docs**.

---

## Endpoints

| Method   | Path             | Description                | Success | Error     |
|----------|------------------|----------------------------|---------|-----------|
| `GET`    | `/`              | API metadata               | 200     | —         |
| `GET`    | `/health`        | Health check               | 200     | —         |
| `GET`    | `/tasks`         | List all tasks             | 200     | —         |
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

---

## Note on Data Storage

The data for this API is stored entirely in memory (a Python list). This means that whenever the server restarts (e.g., when you stop the uvicorn process or it reloads due to code changes), all tasks you have created, updated, or deleted will be lost, and the state will revert back to the initial seed tasks.

This motivates the need for a database (like SQLite, PostgreSQL, etc.) or a file-based storage mechanism in a real-world application to ensure data persistence across server restarts.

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
