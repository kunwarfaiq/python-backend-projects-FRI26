"""Authentication with Supabase Auth as the Identity Provider.

Supabase stores the accounts, hashes the passwords and signs the tokens (JWTs).
This module never stores a password and never does any cryptography itself: it
forwards credentials to Supabase and asks Supabase whether a token is genuine.
"""

import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, Request, Security
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, StrictStr, field_validator
from supabase import AuthApiError, AuthRetryableError, Client, ClientOptions, create_client

load_dotenv()
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()  # the public anon / publishable key
if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be set. Copy .env.example to .env and fill them in.")

# Who counts as an admin (for the 403 example). Comma-separated emails in .env.
# Kept in our own config on purpose: marking admins inside Supabase (app_metadata)
# would need the service_role key, which this project never uses.
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}

log = logging.getLogger("uvicorn.error")


def new_client() -> Client:
    """Return a fresh Supabase client.

    The SDK keeps the signed-in session *inside* the client object. On a server
    that handles many users, one shared client would mix their sessions up
    (user B's request could run with user A's session). So every auth request
    gets its own short-lived client, and it never stores or auto-refreshes sessions.
    """
    return create_client(
        SUPABASE_URL,
        SUPABASE_KEY,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def check_connection() -> bool:
    """Ping Supabase Auth once at startup so a bad URL/key shows up immediately."""
    try:
        r = httpx.get(f"{SUPABASE_URL}/auth/v1/settings", headers={"apikey": SUPABASE_KEY}, timeout=10)
        r.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        log.warning("Could not reach Supabase Auth at %s: %s", SUPABASE_URL, exc)
        return False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
router = APIRouter()


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


class Credentials(BaseModel):
    """Body for signup and login. Missing/blank fields -> 400 via main.py's validation handler."""

    email: StrictStr
    password: StrictStr

    @field_validator("email")
    @classmethod
    def email_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @field_validator("password")
    @classmethod
    def password_not_empty(cls, v: str) -> str:
        if not v:  # never strip or alter a password, just require one
            raise ValueError("must not be empty")
        return v


def _supabase_error(exc: AuthApiError) -> JSONResponse:
    """Pass Supabase's own client errors on as 400; anything else is a 502 (upstream failed)."""
    status = exc.status if exc.status in (400, 422, 429) else 502
    return error(400 if status == 422 else status, exc.message)


def _public_user(user) -> dict:
    """Only safe, useful fields: never echo tokens or internal metadata back."""
    return {
        "id": user.id,
        "email": user.email,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.post(
    "/auth/signup",
    status_code=201,
    tags=["auth"],
    summary="Create an account",
    responses={201: {"description": "User created"}, 400: {"description": "Missing/invalid email or password, or already registered"}},
)
def signup(body: Credentials):
    try:
        res = new_client().auth.sign_up({"email": body.email, "password": body.password})
    except AuthApiError as exc:
        return _supabase_error(exc)
    return JSONResponse(status_code=201, content={"user": _public_user(res.user)})


class LoginRateLimiter:
    """Brute-force protection for POST /auth/login.

    After MAX_FAILED wrong passwords for the same (client IP, email) within WINDOW
    seconds, further attempts get 429 until the oldest failure ages out, and they are
    refused *before* the password is sent to Supabase. A successful login clears the
    count. In-memory, so it is per process: fine for one container; several
    instances would share the counts in Redis instead.
    """

    MAX_FAILED = 5
    WINDOW = 15 * 60  # seconds

    def __init__(self):
        self._failures: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()  # sync routes run in a thread pool

    def _recent(self, key, now):
        q = self._failures.get(key)
        if q is None:
            return None
        while q and now - q[0] > self.WINDOW:
            q.popleft()
        if not q:
            del self._failures[key]
            return None
        return q

    def retry_after(self, key) -> int:
        """Seconds the caller must wait, or 0 if it may try now."""
        now = time.monotonic()
        with self._lock:
            q = self._recent(key, now)
            if q is None or len(q) < self.MAX_FAILED:
                return 0
            return max(1, int(self.WINDOW - (now - q[0])) + 1)

    def record_failure(self, key) -> None:
        with self._lock:
            self._failures.setdefault(key, deque()).append(time.monotonic())

    def reset(self, key) -> None:
        with self._lock:
            self._failures.pop(key, None)


login_limiter = LoginRateLimiter()


@router.post(
    "/auth/login",
    tags=["auth"],
    summary="Log in and get a JWT",
    responses={
        200: {"description": "Access + refresh token"},
        400: {"description": "Missing email or password"},
        401: {"description": "Invalid login credentials"},
        429: {"description": "Too many failed attempts; see Retry-After"},
    },
)
def login(body: Credentials, request: Request):
    key = (request.client.host if request.client else "unknown", body.email.lower())
    wait = login_limiter.retry_after(key)
    if wait:
        return JSONResponse(
            status_code=429,
            content={"error": f"Too many failed login attempts. Try again in {wait} seconds."},
            headers={"Retry-After": str(wait)},
        )
    try:
        res = new_client().auth.sign_in_with_password({"email": body.email, "password": body.password})
    except AuthApiError as exc:
        if exc.code == "email_not_confirmed":
            return error(401, "Email not confirmed")
        if exc.status in (400, 401):
            login_limiter.record_failure(key)
            # Same message whether the email exists or not, so attackers can't probe for accounts.
            return error(401, "Invalid login credentials")
        return _supabase_error(exc)
    login_limiter.reset(key)
    session = res.session
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "token_type": "bearer",
        "expires_in": session.expires_in,
        "user": _public_user(res.user),
    }


# ---------------------------------------------------------------------------
# Public and protected gates
# ---------------------------------------------------------------------------
def extract_bearer_token(authorization: str | None) -> str | None:
    """Return the token from 'Authorization: Bearer <token>', or None if absent/malformed.

    Strict on purpose: the scheme must be 'Bearer' (case-insensitive, per RFC 6750)
    followed by exactly one non-empty token. 'Authorization: <token>' without the
    prefix, 'Bearer' with nothing after it, or extra words are all rejected.
    """
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1]


class AuthFailure(Exception):
    """Raised by the guard to stop a request early. Turned into JSON by auth_failure_handler."""

    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message


async def auth_failure_handler(request: Request, exc: AuthFailure) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
    return JSONResponse(status_code=exc.status, content={"error": exc.message}, headers=headers)


@dataclass
class CurrentUser:
    """What the guard hands to a protected route once the token is verified."""

    id: str
    email: str | None
    created_at: str | None
    last_sign_in_at: str | None
    access_token: str  # kept so /auth/logout can end exactly this session

    def public(self) -> dict:
        return {"id": self.id, "email": self.email, "created_at": self.created_at, "last_sign_in_at": self.last_sign_in_at}


# get_user(token) keeps no session state, so one shared client is safe for verifying.
_verifier = new_client()


# Tells Swagger UI these routes need "Authorization: Bearer <JWT>": this is what draws
# the Authorize button and the padlocks. auto_error=False because the guard below does
# its own (stricter) parsing and returns this API's {"error": ...} format.
bearer_scheme = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="Paste the access_token from POST /auth/login (without the word Bearer).",
)


def get_current_user(
    request: Request,
    _docs: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> CurrentUser:
    """THE guard: a FastAPI dependency. Add `user: CurrentUser = Depends(get_current_user)`
    to any route and its body only runs for a verified user. No auth code in the route itself."""
    token = extract_bearer_token(request.headers.get("Authorization"))
    if token is None:
        raise AuthFailure(401, "Access token required")

    # Ask Supabase whether the token is genuine. get_user() is a network call to
    # Supabase, which checks the signature, the expiry, and that the session exists.
    try:
        res = _verifier.auth.get_user(token)
    except AuthApiError:
        raise AuthFailure(401, "Invalid or expired token")
    except (AuthRetryableError, httpx.HTTPError):
        # Supabase unreachable: say so, never pretend the token is valid (fail closed).
        raise AuthFailure(503, "Authentication service unavailable")
    if res is None or res.user is None:  # never trust a "successful" call without a user
        raise AuthFailure(401, "Invalid or expired token")

    u = res.user
    return CurrentUser(
        id=u.id,
        email=u.email,
        created_at=u.created_at.isoformat() if u.created_at else None,
        last_sign_in_at=u.last_sign_in_at.isoformat() if u.last_sign_in_at else None,
        access_token=token,
    )


_GUARDED = {
    401: {"description": "Access token required / Invalid or expired token"},
    503: {"description": "Supabase Auth unreachable"},
}


@router.get("/public/info", tags=["public"], summary="Public info (no auth)")
def public_info():
    return {"message": "Welcome stranger! This info is public."}


@router.get("/protected/profile", tags=["protected"], summary="Your profile", responses=_GUARDED)
def profile(user: CurrentUser = Depends(get_current_user)):
    return user.public()


@router.get("/protected/dashboard", tags=["protected"], summary="Your dashboard", responses=_GUARDED)
def dashboard(user: CurrentUser = Depends(get_current_user)):
    # Reuses the same guard: zero new auth code here.
    return {"message": f"Welcome to your dashboard, {user.email}!", "user_id": user.id}


@router.post(
    "/auth/logout",
    status_code=204,
    tags=["auth"],
    summary="Log out (ends this session)",
    responses={204: {"description": "Logged out"}, **_GUARDED},
)
def logout(user: CurrentUser = Depends(get_current_user)):
    # Server-side note: client.auth.sign_out() would only end the session stored
    # *inside that client object*, and our clients store none. admin.sign_out(jwt)
    # calls Supabase's /logout with the USER'S OWN token (no service key needed),
    # so it ends exactly this user's session. scope="local" = this device only.
    try:
        new_client().auth.admin.sign_out(user.access_token, scope="local")
    except AuthApiError as exc:
        return _supabase_error(exc)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Extra: authorization (403) on top of authentication (401)
# ---------------------------------------------------------------------------
def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Builds on the guard: first "who are you?" (401), then "are you allowed?" (403)."""
    if (user.email or "").lower() not in ADMIN_EMAILS:
        raise AuthFailure(403, "Admin access required")
    return user


@router.get(
    "/protected/admin",
    tags=["protected"],
    summary="Admins only (401 if not logged in, 403 if not an admin)",
    responses={**_GUARDED, 403: {"description": "Logged in, but not an admin"}},
)
def admin_area(user: CurrentUser = Depends(require_admin)):
    return {"message": f"Welcome, admin {user.email}."}


# ---------------------------------------------------------------------------
# Extra: refresh flow
# ---------------------------------------------------------------------------
class RefreshBody(BaseModel):
    refresh_token: StrictStr

    @field_validator("refresh_token")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be empty")
        return v.strip()


@router.post(
    "/auth/refresh",
    tags=["auth"],
    summary="Swap a refresh token for a new access token",
    responses={
        200: {"description": "New access + refresh token"},
        400: {"description": "Missing refresh_token"},
        401: {"description": "Invalid, expired or already-used refresh token"},
    },
)
def refresh(body: RefreshBody):
    # Access tokens live 1 hour; the refresh token gets a new one without asking for the
    # password again. Supabase ROTATES refresh tokens: each one works once, and the
    # response contains the replacement to store.
    try:
        res = new_client().auth.refresh_session(body.refresh_token)
    except AuthApiError as exc:
        if exc.status in (400, 401, 403):
            return error(401, "Invalid or expired refresh token")
        return _supabase_error(exc)
    if res is None or res.session is None:
        return error(401, "Invalid or expired refresh token")
    session = res.session
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "token_type": "bearer",
        "expires_in": session.expires_in,
    }
