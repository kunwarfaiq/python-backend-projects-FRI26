"""Database storage layer for Task API using built-in sqlite3."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

# tasks.db lives next to this file, no matter which directory the server is started from.
# It is created automatically on first run and is git-ignored, so every clone starts fresh.
DB_FILE = Path(__file__).resolve().parent / "tasks.db"

SEED_TASKS = [
    {"title": "Buy groceries", "done": False},
    {"title": "Read a book", "done": True},
    {"title": "Walk the dog", "done": False},
]


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success / roll back on error, always close.

    Note: sqlite3's own `with conn:` only commits or rolls back — it does NOT
    close the connection, so we wrap it to make sure the file handle is released.
    """
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Initialize SQLite database: create table and seed if empty."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        cursor.execute("SELECT COUNT(*) FROM tasks")
        count = cursor.fetchone()[0]
        if count == 0:
            cursor.executemany(
                "INSERT INTO tasks (title, done) VALUES (?, ?)",
                [(t["title"], 1 if t["done"] else 0) for t in SEED_TASKS],
            )
            conn.commit()


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a sqlite3.Row into the API's task shape (done as a bool)."""
    return {"id": row["id"], "title": row["title"], "done": bool(row["done"])}


def get_all_tasks() -> list[dict[str, Any]]:
    """Return all tasks from database with boolean done field."""
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM tasks").fetchall()
        return [_row_to_dict(row) for row in rows]


def get_task(task_id: int) -> dict[str, Any] | None:
    """Return one task by id, or None if no row matches."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        return _row_to_dict(row) if row else None


def create_task(title: str) -> dict[str, Any]:
    """Insert a new task (done = 0) and return it with the id SQLite assigned."""
    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO tasks (title, done) VALUES (?, ?)", (title, 0)
        )
        return {"id": cursor.lastrowid, "title": title, "done": False}


def update_task(task_id: int, title: str, done: bool) -> dict[str, Any] | None:
    """Overwrite title/done for a task. Returns the updated task, or None if missing."""
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE tasks SET title = ?, done = ? WHERE id = ?",
            (title, 1 if done else 0, task_id),
        )
        if cursor.rowcount == 0:
            return None
        return {"id": task_id, "title": title, "done": done}


def delete_task(task_id: int) -> bool:
    """Delete a task by id. Returns True if a row was deleted."""
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return cursor.rowcount > 0


def reset_to_seed() -> None:
    """Restore table to seed tasks."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='tasks'")
        cursor.executemany(
            "INSERT INTO tasks (title, done) VALUES (?, ?)",
            [(t["title"], 1 if t["done"] else 0) for t in SEED_TASKS],
        )
        conn.commit()
