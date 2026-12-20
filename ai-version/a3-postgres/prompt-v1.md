Containerize my FastAPI task CRUD API so it runs on PostgreSQL in Docker.

- Python, FastAPI, and psycopg 3 as the Postgres driver.
- Write a Dockerfile for the API and a docker compose file with two services: `api` (built from the Dockerfile) and `db` (the official postgres image).
- The database password must come from a .env file, never hardcoded. Add a .env.example with the keys.
- Use a named volume for the Postgres data so tasks survive `docker compose down` and `up`.
- On startup the app creates a `tasks` table if it doesn't exist (id serial primary key, title text, done boolean) and seeds three example tasks only if the table is empty.
- Same five endpoints and behaviour as before: GET /tasks, GET /tasks/{id}, POST /tasks (201; missing or empty title -> 400), PUT /tasks/{id}, DELETE /tasks/{id} (204). Unknown id -> 404 with {"error": "Task not found"}.
- Parameterized queries only.
- Everything should start with one command: docker compose up.
