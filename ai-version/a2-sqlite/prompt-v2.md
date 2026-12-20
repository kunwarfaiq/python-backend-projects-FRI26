I have a FastAPI to-do API that keeps tasks in a Python list in memory. Move the storage to SQLite using Python's built-in sqlite3 module. The HTTP behaviour must stay byte-for-byte compatible with the current API, so follow these rules exactly.

Storage
- The database file is tasks.db, located next to main.py (resolve the path from __file__, not the current working directory), created automatically.
- On startup (use FastAPI's lifespan, not the deprecated on_event), create table `tasks` if missing: id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0 (0/1).
- Seed exactly three tasks only when the table is empty: "Buy groceries" (not done), "Read a book" (done), "Walk the dog" (not done). Do the count and the inserts in one transaction.
- Every query uses ? placeholders. Always close connections, even when an error happens.

Endpoints (same five as now)
- GET /tasks -> 200, JSON array of {id, title, done} with done as a JSON boolean.
- GET /tasks/{id} -> 200 task, or 404 {"error": "Task not found"}.
- POST /tasks with {"title": "..."} -> 201 with the created task. Trim surrounding whitespace from title. done starts false.
- PUT /tasks/{id} is a PARTIAL update: the body may contain title, done, or both; fields not sent keep their stored values. Unknown fields are rejected.
- DELETE /tasks/{id} -> 204 with an empty body, or 404.

Validation: every invalid request returns HTTP 400 (never FastAPI's default 422) with the body {"error": "<human-readable message>"}. Invalid means: body is not valid JSON or not an object; title missing on POST; title not a string or empty after trimming (on POST and PUT); done not a boolean; PUT body empty or containing unknown fields.
