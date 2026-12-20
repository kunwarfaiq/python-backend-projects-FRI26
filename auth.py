"""Authentication with Supabase Auth as the Identity Provider.

Supabase stores the accounts, hashes the passwords and signs the tokens (JWTs).
This module never stores a password and never does any cryptography itself: it
forwards credentials to Supabase and asks Supabase whether a token is genuine.
"""

import logging
import os

import httpx
from dotenv import load_dotenv
from supabase import Client, ClientOptions, create_client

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
