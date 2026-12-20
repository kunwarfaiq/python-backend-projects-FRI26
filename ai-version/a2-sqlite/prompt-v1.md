I have a FastAPI to-do API that keeps tasks in a Python list in memory. Move the storage to SQLite using Python's built-in sqlite3 module.

- Use a database file called tasks.db that is created automatically if it doesn't exist.
- On startup, create a table `tasks` if it doesn't exist, with columns: id (integer primary key, assigned by the database), title (text), done (boolean stored as 0/1).
- Seed three example tasks, but only when the table is empty, so restarting doesn't duplicate them.
- Keep the same five endpoints: GET /tasks, GET /tasks/{id}, POST /tasks, PUT /tasks/{id}, DELETE /tasks/{id}.
- POST takes {"title": "..."}; a missing or empty title returns 400; success returns 201 with the new task including its id. New tasks start with done = false.
- PUT updates the title and done fields.
- An unknown id returns 404 with {"error": "Task not found"}.
- DELETE returns 204 with an empty body.
- Use parameterized queries (? placeholders) for everything; never put user input into the SQL string.
