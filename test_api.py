"""Endpoint tests: the same requests/responses as the Assignment 1 curl session.

These tests only talk HTTP to the API. They know nothing about lists or SQL, so
the exact same tests passed against the in-memory version and pass against SQLite.

Run with:  python -m unittest -v
"""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import db
import main


class TaskApiTests(unittest.TestCase):
    def setUp(self):
        # Every test gets its own throw-away database file, so tests never touch
        # your real tasks.db and never depend on each other.
        self._tmp = tempfile.TemporaryDirectory()
        self._real_db = db.DB_FILE
        db.DB_FILE = Path(self._tmp.name) / "test_tasks.db"
        db.init_db()
        self.client = TestClient(main.app)

    def tearDown(self):
        db.DB_FILE = self._real_db
        self._tmp.cleanup()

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

    # -- SQLite-specific: persistence and seeding ----------------------------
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
