"""Endpoint tests: the same requests/responses as the Assignment 1 curl session.

These tests only talk HTTP to the API. They know nothing about lists, SQLite or
Postgres, so the exact same tests passed against the in-memory version (A1),
SQLite (A2) and Postgres (A3).

They run against a separate database ("tasks_test" on the same server, created
automatically), so your real tasks are never touched. Postgres must be running.

Run with:  python -m unittest -v
"""

import os
import unittest

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

import db
import main

# Same server as DATABASE_URL, different database name (override with TEST_DATABASE_URL).
_params = conninfo_to_dict(db.DATABASE_URL)
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or make_conninfo(
    db.DATABASE_URL, dbname=f"{_params.get('dbname', 'tasks')}_test"
)


def _ensure_test_database() -> None:
    """CREATE DATABASE can't run inside a transaction, hence autocommit."""
    name = conninfo_to_dict(TEST_DATABASE_URL)["dbname"]
    admin_url = make_conninfo(TEST_DATABASE_URL, dbname="postgres")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


_ensure_test_database()


class TaskApiTests(unittest.TestCase):
    def setUp(self):
        # Every test starts from a brand-new table in the test database, so tests
        # never touch your real tasks and never depend on each other.
        self._real_url = db.DATABASE_URL
        db.DATABASE_URL = TEST_DATABASE_URL
        with db.get_connection() as conn:
            conn.execute("DROP TABLE IF EXISTS tasks")
        db.init_db()
        self.client = TestClient(main.app)

    def tearDown(self):
        db.DATABASE_URL = self._real_url

    # -- Read ---------------------------------------------------------------
    def test_list_returns_three_seeded_tasks(self):
        r = self.client.get("/tasks")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(),
            [
                {"id": 1, "title": "Buy groceries", "done": False},
                {"id": 2, "title": "Read a book", "done": True},
                {"id": 3, "title": "Walk the dog", "done": False},
            ],
        )

    def test_get_one_task(self):
        r = self.client.get("/tasks/2")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"id": 2, "title": "Read a book", "done": True})

    def test_get_unknown_task_is_404(self):
        r = self.client.get("/tasks/999")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json(), {"error": "Task 999 not found"})

    # -- Create -------------------------------------------------------------
    def test_create_task(self):
        r = self.client.post("/tasks", json={"title": "Buy milk"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json(), {"id": 4, "title": "Buy milk", "done": False})
        self.assertEqual(len(self.client.get("/tasks").json()), 4)

    def test_create_without_title_is_400(self):
        r = self.client.post("/tasks", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.json())

    def test_create_with_empty_title_is_400(self):
        r = self.client.post("/tasks", json={"title": "   "})
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.json())

    def test_create_with_invalid_json_is_400(self):
        r = self.client.post(
            "/tasks", content="not json", headers={"Content-Type": "application/json"}
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.json())

    # -- Update -------------------------------------------------------------
    def test_update_done(self):
        r = self.client.put("/tasks/1", json={"done": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"id": 1, "title": "Buy groceries", "done": True})
        self.assertEqual(self.client.get("/tasks/1").json()["done"], True)

    def test_update_title_keeps_done(self):
        r = self.client.put("/tasks/2", json={"title": "Read two books"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"id": 2, "title": "Read two books", "done": True})

    def test_update_unknown_task_is_404(self):
        r = self.client.put("/tasks/999", json={"done": True})
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.json())

    def test_update_invalid_body_is_400(self):
        for body in ({}, {"done": "yes"}, {"title": ""}, {"colour": "red"}):
            with self.subTest(body=body):
                r = self.client.put("/tasks/1", json=body)
                self.assertEqual(r.status_code, 400)
                self.assertIn("error", r.json())

    # -- Delete -------------------------------------------------------------
    def test_delete_task(self):
        r = self.client.delete("/tasks/3")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r.content, b"")
        self.assertEqual(self.client.get("/tasks/3").status_code, 404)

    def test_delete_unknown_task_is_404(self):
        r = self.client.delete("/tasks/999")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.json())

    # -- Storage-specific: persistence and seeding ------------------------------
    def test_data_survives_restart(self):
        self.client.post("/tasks", json={"title": "Survive me"})
        # A "restart" = the app starting up again against the same file.
        db.init_db()
        fresh_client = TestClient(main.app)
        titles = [t["title"] for t in fresh_client.get("/tasks").json()]
        self.assertIn("Survive me", titles)

    def test_seed_runs_only_once(self):
        db.init_db()
        db.init_db()
        self.assertEqual(len(self.client.get("/tasks").json()), 3)


if __name__ == "__main__":
    unittest.main()
