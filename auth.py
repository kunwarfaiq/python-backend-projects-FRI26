"""Authentication with Supabase Auth as the Identity Provider.

Supabase stores the accounts, hashes the passwords and signs the tokens (JWTs).
This module never stores a password and never does any cryptography itself: it
forwards credentials to Supabase and asks Supabase whether a token is genuine.
"""

import logging
import os

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr, field_validator
from supabase import AuthApiError, AuthRetryableError, Client, ClientOptions, create_client

load_dotenv()
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()  # the public anon / publishable key
if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be set. Copy .env.example to .env and fill them in.")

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


@router.post(
    "/auth/login",
    tags=["auth"],
    summary="Log in and get a JWT",
    responses={200: {"description": "Access + refresh token"}, 400: {"description": "Missing email or password"}, 401: {"description": "Invalid login credentials"}},
)
def login(body: Credentials):
    try:
        res = new_client().auth.sign_in_with_password({"email": body.email, "password": body.password})
    except AuthApiError as exc:
        if exc.code == "email_not_confirmed":
            return error(401, "Email not confirmed")
        if exc.status in (400, 401):
            # Same message whether the email exists or not, so attackers can't probe for accounts.
            return error(401, "Invalid login credentials")
        return _supabase_error(exc)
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


def unauthorized(message: str) -> JSONResponse:
    """401 with a JSON error, plus the standard header telling clients which scheme to use."""
    return JSONResponse(status_code=401, content={"error": message}, headers={"WWW-Authenticate": "Bearer"})


@router.get("/public/info", tags=["public"], summary="Public info (no auth)")
def public_info():
    return {"message": "Welcome stranger! This info is public."}


@router.get(
    "/protected/profile",
    tags=["protected"],
    summary="Your profile (requires a Bearer token)",
    responses={
        401: {"description": "Access token required / Invalid or expired token"},
        503: {"description": "Supabase Auth unreachable"},
    },
)
def profile(authorization: str | None = Header(default=None)):
    token = extract_bearer_token(authorization)
    if token is None:
        return unauthorized("Access token required")

    # Ask Supabase whether the token is genuine. get_user() is a network call to
    # Supabase, which checks the signature, the expiry, and that the session exists.
    try:
        res = _verifier.auth.get_user(token)
    except AuthApiError:
        return unauthorized("Invalid or expired token")
    except (AuthRetryableError, httpx.HTTPError):
        # Supabase unreachable: say so, never pretend the token is valid (fail closed).
        return error(503, "Authentication service unavailable")
    if res is None or res.user is None:  # never trust a "successful" call without a user
        return unauthorized("Invalid or expired token")
    user = res.user
    return {
        "id": user.id,
        "email": user.email,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_sign_in_at": user.last_sign_in_at.isoformat() if user.last_sign_in_at else None,
    }


# get_user(token) keeps no session state, so one shared client is safe for verifying.
_verifier = new_client()
