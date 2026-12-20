import os
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, field_validator

DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise SystemExit("DATABASE_URL is not set (copy .env.example to .env and use docker compose up)")

SEED = [("Buy groceries", False), ("Read a book", True), ("Walk the dog", False)]


def connect() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def init_db() -> None:
    with connect() as conn:  # one transaction, committed on exit
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                done BOOLEAN NOT NULL DEFAULT FALSE
            )
            """
        )
        if conn.execute("SELECT COUNT(*) AS c FROM tasks").fetchone()["c"] == 0:
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO tasks (title, done) VALUES (%s, %s)", SEED)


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


def _clean_title(v):
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("must be a non-empty string")
    return v


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: StrictStr

    @field_validator("title")
    @classmethod
    def clean_title(cls, v):
        return _clean_title(v)


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: StrictStr | None = None
    done: StrictBool | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, v):
        return _clean_title(v)


@app.get("/tasks")
def list_tasks():
    with connect() as conn:
        return conn.execute("SELECT id, title, done FROM tasks ORDER BY id").fetchall()


@app.get("/tasks/{task_id}")
def get_task(task_id: int):
    with connect() as conn:
        row = conn.execute("SELECT id, title, done FROM tasks WHERE id = %s", (task_id,)).fetchone()
    return row if row else error(404, "Task not found")


@app.post("/tasks", status_code=201)
def create_task(task: TaskCreate):
    with connect() as conn:
        return conn.execute(
            "INSERT INTO tasks (title, done) VALUES (%s, %s) RETURNING id, title, done",
            (task.title, False),
        ).fetchone()


@app.put("/tasks/{task_id}")
def update_task(task_id: int, task: TaskUpdate):
    changes = task.model_dump(exclude_unset=True)
    if not changes:
        return error(400, "Request body must contain title and/or done")
    with connect() as conn:
        # COALESCE keeps the stored value for any field that wasn't sent -> one round trip
        row = conn.execute(
            """
            UPDATE tasks
               SET title = COALESCE(%s, title),
                   done  = COALESCE(%s, done)
             WHERE id = %s
         RETURNING id, title, done
            """,
            (changes.get("title"), changes.get("done"), task_id),
        ).fetchone()
    return row if row else error(404, "Task not found")


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id = %s", (task_id,))
    if cur.rowcount == 0:
        return error(404, "Task not found")
    return Response(status_code=204)
