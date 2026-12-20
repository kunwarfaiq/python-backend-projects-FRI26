"""Repository: the ONE module that talks to the database (PostgreSQL via psycopg).

Routes in main.py never see SQL. They call these functions and get plain dicts
back, which is why storage could move memory -> SQLite -> Postgres without the
API changing. Every query uses %s placeholders (parameterized queries); user
input is never glued into SQL text.
"""

import os
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

# Read DATABASE_URL from a git-ignored .env file (real environment variables win,
# which is how docker compose will pass it in later). No credentials in the code.
load_dotenv()
DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

SEED_TASKS = [
    {"title": "Buy groceries", "done": False},
    {"title": "Read a book", "done": True},
    {"title": "Walk the dog", "done": False},
]


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Open a Postgres connection; commit on success, roll back on error, always close."""
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        yield conn


def ping() -> bool:
    """Return True if the database answers SELECT 1 (used by GET /health)."""
    try:
        with psycopg.connect(DATABASE_URL, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False


def init_db() -> None:
    """Create the tasks table if missing and seed three tasks only if it is empty."""
    with get_connection() as conn:  # one transaction: table + seed are all-or-nothing
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id    SERIAL  PRIMARY KEY,
                title TEXT    NOT NULL,
                done  BOOLEAN NOT NULL DEFAULT FALSE
            )
            """
        )
        # Index the column GET /tasks?done= and /stats filter on (see README: EXPLAIN ANALYZE).
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_done ON tasks (done)")
        # Lock the table before counting, so two app instances starting at the
        # same moment can't both see "0 rows" and seed twice.
        conn.execute("LOCK TABLE tasks IN SHARE ROW EXCLUSIVE MODE")
        count = conn.execute("SELECT COUNT(*) AS n FROM tasks").fetchone()["n"]
        if count == 0:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO tasks (title, done) VALUES (%s, %s)",
                    [(t["title"], t["done"]) for t in SEED_TASKS],
                )


def _row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    """Keep the API's task shape exactly as before: id, title, done (bool)."""
    return {"id": row["id"], "title": row["title"], "done": bool(row["done"])}


# Column names can't be placeholders, so ORDER BY is chosen from a fixed whitelist.
# (Postgres has no COLLATE NOCASE; LOWER() gives the same case-insensitive order.)
SORT_COLUMNS = {"id": "id", "title": "LOWER(title), id"}


def get_all_tasks(
    done: bool | None = None,
    search: str | None = None,
    sort: str = "id",
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Return tasks, with filtering, sorting and paging done by SQL (not Python loops)."""
    sql = "SELECT * FROM tasks"
    where: list[str] = []
    params: list[Any] = []

    if done is not None:
        where.append("done = %s")
        params.append(done)
    if search:
        # ILIKE = case-insensitive LIKE. Escape wildcards so "50%" matches literally.
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("title ILIKE %s")
        params.append(f"%{escaped}%")

    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {SORT_COLUMNS[sort]} LIMIT %s OFFSET %s"  # LIMIT NULL = no limit
    params += [limit, offset]

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_row_to_dict(row) for row in rows]


def get_stats() -> dict[str, int]:
    """Count tasks with SQL instead of counting in Python."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE done) AS done FROM tasks"
        ).fetchone()
        return {"total": row["total"], "done": row["done"], "open": row["total"] - row["done"]}


def get_task(task_id: int) -> dict[str, Any] | None:
    """Return one task by id, or None if no row matches."""
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id = %s", (task_id,)).fetchone()
        return _row_to_dict(row) if row else None


def create_task(title: str) -> dict[str, Any]:
    """Insert a new task (done = false). RETURNING hands back the row, id included."""
    with get_connection() as conn:
        row = conn.execute(
            "INSERT INTO tasks (title, done) VALUES (%s, %s) RETURNING *", (title, False)
        ).fetchone()
        return _row_to_dict(row)


def update_task(task_id: int, title: str, done: bool) -> dict[str, Any] | None:
    """Overwrite title/done for a task. Returns the updated task, or None if missing."""
    with get_connection() as conn:
        row = conn.execute(
            "UPDATE tasks SET title = %s, done = %s WHERE id = %s RETURNING *",
            (title, done, task_id),
        ).fetchone()
        return _row_to_dict(row) if row else None


def delete_task(task_id: int) -> bool:
    """Delete a task by id. Returns True if a row was deleted."""
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id = %s", (task_id,))
        return cur.rowcount > 0


def reset_to_seed() -> None:
    """Restore the table to the three seed tasks, with ids starting from 1 again."""
    with get_connection() as conn:
        conn.execute("TRUNCATE tasks RESTART IDENTITY")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO tasks (title, done) VALUES (%s, %s)",
                [(t["title"], t["done"]) for t in SEED_TASKS],
            )
