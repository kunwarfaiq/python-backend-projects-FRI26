"""Auth tests that never call Supabase: Supabase's answers are simulated with mocks.

They pin down the security rules of the guard: strict Bearer parsing, fail-closed
verification, 401 vs 403 vs 503, and the login rate limiter.

Run with:  python -m unittest -v
"""

import unittest
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi.testclient import TestClient
from supabase import AuthApiError

import auth
import main

FAKE_USER = SimpleNamespace(id="user-123", email="someone@example.com", created_at=None, last_sign_in_at=None)


def current_user(email="someone@example.com"):
    return auth.CurrentUser(id="user-123", email=email, created_at=None, last_sign_in_at=None, access_token="t")


class BearerParsingTests(unittest.TestCase):
    def test_accepts_only_bearer_plus_one_token(self):
        cases = {
            None: None,
            "": None,
            "Bearer": None,                 # prefix but no token
            "Bearer ": None,
            "abc.def.ghi": None,            # token without the "Bearer " prefix must NOT slip through
            "Basic abc": None,              # wrong scheme
            "Bearer abc def": None,         # extra words
            "Bearer abc.def.ghi": "abc.def.ghi",
            "bearer abc.def.ghi": "abc.def.ghi",  # scheme is case-insensitive (RFC 6750)
        }
        for header, expected in cases.items():
            with self.subTest(header=header):
                self.assertEqual(auth.extract_bearer_token(header), expected)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_missing_or_malformed_header_is_401_without_calling_supabase(self):
        with mock.patch.object(auth._verifier.auth, "get_user") as get_user:
            for headers in ({}, {"Authorization": "abc.def.ghi"}, {"Authorization": "Bearer"}):
                with self.subTest(headers=headers):
                    r = self.client.get("/protected/profile", headers=headers)
                    self.assertEqual(r.status_code, 401)
                    self.assertEqual(r.json(), {"error": "Access token required"})
                    self.assertEqual(r.headers.get("www-authenticate"), "Bearer")
            get_user.assert_not_called()

    def test_supabase_rejects_token_is_401(self):
        err = AuthApiError("invalid JWT", 403, "bad_jwt")
        with mock.patch.object(auth._verifier.auth, "get_user", side_effect=err):
            r = self.client.get("/protected/profile", headers={"Authorization": "Bearer forged"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json(), {"error": "Invalid or expired token"})

    def test_no_user_in_response_is_401_fail_closed(self):
        for result in (None, SimpleNamespace(user=None)):
            with self.subTest(result=result), mock.patch.object(auth._verifier.auth, "get_user", return_value=result):
                r = self.client.get("/protected/profile", headers={"Authorization": "Bearer x"})
                self.assertEqual(r.status_code, 401)

    def test_supabase_unreachable_is_503_never_200(self):
        with mock.patch.object(auth._verifier.auth, "get_user", side_effect=httpx.ConnectError("down")):
            r = self.client.get("/protected/profile", headers={"Authorization": "Bearer x"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json(), {"error": "Authentication service unavailable"})

    def test_valid_token_reaches_route_and_returns_safe_fields(self):
        with mock.patch.object(auth._verifier.auth, "get_user", return_value=SimpleNamespace(user=FAKE_USER)):
            r = self.client.get("/protected/profile", headers={"Authorization": "Bearer good"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"id", "email", "created_at", "last_sign_in_at"})  # no token echoed back

    def test_same_guard_protects_every_protected_route(self):
        for method, path in (("get", "/protected/profile"), ("get", "/protected/dashboard"),
                             ("get", "/protected/admin"), ("post", "/auth/logout")):
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def tearDown(self):
        main.app.dependency_overrides.clear()

    def test_logged_in_non_admin_gets_403(self):
        main.app.dependency_overrides[auth.get_current_user] = lambda: current_user("user@example.com")
        with mock.patch.object(auth, "ADMIN_EMAILS", {"admin@example.com"}):
            r = self.client.get("/protected/admin")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json(), {"error": "Admin access required"})

    def test_admin_gets_200(self):
        main.app.dependency_overrides[auth.get_current_user] = lambda: current_user("Admin@Example.com")
        with mock.patch.object(auth, "ADMIN_EMAILS", {"admin@example.com"}):
            r = self.client.get("/protected/admin")
        self.assertEqual(r.status_code, 200)


class InputValidationTests(unittest.TestCase):
    def test_missing_or_blank_credentials_are_400(self):
        client = TestClient(main.app)
        for path in ("/auth/signup", "/auth/login"):
            for body in ({}, {"email": "a@b.co"}, {"password": "x"}, {"email": " ", "password": "x"}, {"email": "a@b.co", "password": ""}):
                with self.subTest(path=path, body=body):
                    r = client.post(path, json=body)
                    self.assertEqual(r.status_code, 400)
                    self.assertIn("error", r.json())


class LoginRateLimiterTests(unittest.TestCase):
    def test_blocks_after_max_failures_and_recovers_after_window(self):
        limiter = auth.LoginRateLimiter()
        key = ("1.2.3.4", "victim@example.com")
        clock = [1000.0]
        with mock.patch.object(auth.time, "monotonic", side_effect=lambda: clock[0]):
            for _ in range(limiter.MAX_FAILED - 1):
                limiter.record_failure(key)
            self.assertEqual(limiter.retry_after(key), 0)        # 4 failures: still allowed
            limiter.record_failure(key)
            self.assertGreater(limiter.retry_after(key), 0)      # 5 failures: blocked
            self.assertEqual(limiter.retry_after(("1.2.3.4", "other@example.com")), 0)  # other account unaffected
            clock[0] += limiter.WINDOW + 1
            self.assertEqual(limiter.retry_after(key), 0)        # window passed: allowed again

    def test_success_resets_count(self):
        limiter = auth.LoginRateLimiter()
        key = ("1.2.3.4", "a@example.com")
        for _ in range(limiter.MAX_FAILED):
            limiter.record_failure(key)
        limiter.reset(key)
        self.assertEqual(limiter.retry_after(key), 0)


class SwaggerTests(unittest.TestCase):
    def test_padlock_only_on_protected_routes(self):
        spec = TestClient(main.app).get("/openapi.json").json()
        self.assertEqual(spec["components"]["securitySchemes"]["HTTPBearer"]["scheme"], "bearer")
        locked = {(m.upper(), p) for p, ops in spec["paths"].items() for m, op in ops.items() if "security" in op}
        self.assertEqual(locked, {("POST", "/auth/logout"), ("GET", "/protected/profile"),
                                  ("GET", "/protected/dashboard"), ("GET", "/protected/admin")})


if __name__ == "__main__":
    unittest.main()
