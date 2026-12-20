"""Repository: the ONE module that talks to the database.

A3 moves storage from SQLite to PostgreSQL (running in Docker), one stage at a time:
  Stage 1 - connect to Postgres via DATABASE_URL, create + seed the table
  Stage 2 - reads move to Postgres  (this commit)
  Stage 3 - writes move to Postgres, SQLite is removed
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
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
    _init_sqlite()  # temporary: reads/writes still use SQLite until Stages 2-3


# ---------------------------------------------------------------------------
# Legacy SQLite storage (A2). Removed once every function has moved to Postgres.
# ---------------------------------------------------------------------------
DB_FILE = Path(__file__).resolve().parent / "tasks.db"


@contextmanager
def _sqlite_connection() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _init_sqlite() -> None:
    with _sqlite_connection() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tasks ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)"
        )
        if conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO tasks (title, done) VALUES (?, ?)",
                [(t["title"], 1 if t["done"] else 0) for t in SEED_TASKS],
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
    """Insert a new task (done = 0) and return it with the id SQLite assigned."""
    with _sqlite_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO tasks (title, done) VALUES (?, ?)", (title, 0)
        )
        return {"id": cursor.lastrowid, "title": title, "done": False}


def update_task(task_id: int, title: str, done: bool) -> dict[str, Any] | None:
    """Overwrite title/done for a task. Returns the updated task, or None if missing."""
    with _sqlite_connection() as conn:
        cursor = conn.execute(
            "UPDATE tasks SET title = ?, done = ? WHERE id = ?",
            (title, 1 if done else 0, task_id),
        )
        if cursor.rowcount == 0:
            return None
        return {"id": task_id, "title": title, "done": done}


def delete_task(task_id: int) -> bool:
    """Delete a task by id. Returns True if a row was deleted."""
    with _sqlite_connection() as conn:
        cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return cursor.rowcount > 0


def reset_to_seed() -> None:
    """Restore table to seed tasks."""
    with _sqlite_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='tasks'")
        cursor.executemany(
            "INSERT INTO tasks (title, done) VALUES (?, ?)",
            [(t["title"], 1 if t["done"] else 0) for t in SEED_TASKS],
        )
        conn.commit()
