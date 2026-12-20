import os

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, StrictStr, field_validator
from supabase import AuthApiError, AuthRetryableError, Client, ClientOptions, create_client

load_dotenv()
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]  # public anon / publishable key


def fresh_client() -> Client:
    """One client per auth request: the SDK keeps the session inside the client object."""
    return create_client(
        SUPABASE_URL, SUPABASE_KEY,
        options=ClientOptions(persist_session=False, auto_refresh_token=False),
    )


verifier = fresh_client()  # only used for stateless get_user(token)

app = FastAPI(title="Supabase Auth API")
bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
    return JSONResponse(status_code=exc.status, content={"error": exc.message}, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    e = exc.errors()[0]
    field = ".".join(str(p) for p in e["loc"] if p != "body")
    return JSONResponse(status_code=400, content={"error": f"{field}: {e['msg']}"})


class Credentials(BaseModel):
    email: StrictStr
    password: StrictStr

    @field_validator("email", "password")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be empty")
        return v


def safe_user(u) -> dict:
    return {"id": u.id, "email": u.email, "created_at": u.created_at.isoformat() if u.created_at else None}


def get_current_user(request: Request, _: HTTPAuthorizationCredentials | None = Security(bearer)):
    parts = (request.headers.get("Authorization") or "").split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "Access token required")
    token = parts[1]
    try:
        res = verifier.auth.get_user(token)
    except AuthApiError:
        raise ApiError(401, "Invalid or expired token")
    except (AuthRetryableError, httpx.HTTPError):
        raise ApiError(503, "Authentication service unavailable")
    if res is None or res.user is None:
        raise ApiError(401, "Invalid or expired token")
    return {"user": res.user, "token": token}


@app.post("/auth/signup", status_code=201)
def signup(body: Credentials):
    try:
        res = fresh_client().auth.sign_up({"email": body.email.strip(), "password": body.password})
    except AuthApiError as e:
        raise ApiError(400, e.message)
    return {"user": safe_user(res.user)}


@app.post("/auth/login")
def login(body: Credentials):
    try:
        res = fresh_client().auth.sign_in_with_password({"email": body.email.strip(), "password": body.password})
    except AuthApiError:
        raise ApiError(401, "Invalid login credentials")
    s = res.session
    return {"access_token": s.access_token, "refresh_token": s.refresh_token,
            "token_type": "bearer", "expires_in": s.expires_in}


@app.post("/auth/logout", status_code=204)
def logout(current=Depends(get_current_user)):
    fresh_client().auth.admin.sign_out(current["token"], scope="local")
    return Response(status_code=204)


@app.get("/protected/profile")
def profile(current=Depends(get_current_user)):
    return safe_user(current["user"])


@app.get("/public/info")
def public_info():
    return {"message": "Welcome stranger! This info is public."}
