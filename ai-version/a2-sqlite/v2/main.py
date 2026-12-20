import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, field_validator

DB_PATH = Path(__file__).resolve().parent / "tasks.db"

SEED = [("Buy groceries", 0), ("Read a book", 1), ("Walk the dog", 0)]


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(connect()) as conn:
        with conn:  # one transaction: table + count + seed
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            if conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0:
                conn.executemany("INSERT INTO tasks (title, done) VALUES (?, ?)", SEED)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    field = ".".join(str(p) for p in first["loc"] if p != "body") or "body"
    return error(400, f"{field}: {first['msg']}")


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: StrictStr

    @field_validator("title")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must be a non-empty string")
        return v


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: StrictStr | None = None
    done: StrictBool | None = None

    @field_validator("title")
    @classmethod
    def not_blank(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("must be a non-empty string")
        return v


def row_to_task(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "title": row["title"], "done": bool(row["done"])}


def fetch_task(conn: sqlite3.Connection, task_id: int):
    return conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()


@app.get("/tasks")
def list_tasks():
    with closing(connect()) as conn:
        return [row_to_task(r) for r in conn.execute("SELECT * FROM tasks ORDER BY id")]


@app.get("/tasks/{task_id}")
def get_task(task_id: int):
    with closing(connect()) as conn:
        row = fetch_task(conn, task_id)
    return row_to_task(row) if row else error(404, "Task not found")


@app.post("/tasks", status_code=201)
def create_task(task: TaskCreate):
    with closing(connect()) as conn, conn:
        cur = conn.execute("INSERT INTO tasks (title, done) VALUES (?, ?)", (task.title, 0))
        return {"id": cur.lastrowid, "title": task.title, "done": False}


@app.put("/tasks/{task_id}")
def update_task(task_id: int, task: TaskUpdate):
    changes = task.model_dump(exclude_unset=True)
    if not changes:
        return error(400, "Request body must contain title and/or done")
    with closing(connect()) as conn, conn:
        row = fetch_task(conn, task_id)
        if row is None:
            return error(404, "Task not found")
        title = changes.get("title", row["title"])
        done = changes.get("done", bool(row["done"]))
        conn.execute(
            "UPDATE tasks SET title = ?, done = ? WHERE id = ?",
            (title, 1 if done else 0, task_id),
        )
        return {"id": task_id, "title": title, "done": done}


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    with closing(connect()) as conn, conn:
        cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    if cur.rowcount == 0:
        return error(404, "Task not found")
    return Response(status_code=204)
