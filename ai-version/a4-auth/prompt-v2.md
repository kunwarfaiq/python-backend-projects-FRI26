Build a secure FastAPI (Python) API that uses Supabase Auth as the identity provider, with the `supabase` Python SDK. This is a multi-user SERVER, so follow these rules exactly.

Config & keys
- Read SUPABASE_URL and SUPABASE_KEY from .env. SUPABASE_KEY is the public anon/publishable key; never use or mention the service_role key. Never log tokens or passwords.

Supabase client & sessions
- The SDK stores the signed-in session inside the client object. Do NOT share one client for sign_up / sign_in / sign_out: create a fresh client per request with ClientOptions(persist_session=False, auto_refresh_token=False). A shared client is fine only for auth.get_user(token), which is stateless.
- Logout must end exactly the CALLER's session: call auth.admin.sign_out(<the caller's access token>, scope="local") (this hits Supabase's /logout with the user's own JWT; no service key needed). Do not call auth.sign_out() on a shared client.

Error format & status codes
- Every error is JSON {"error": "<message>"}; never FastAPI's {"detail": ...}. Request validation errors are 400, never 422.
- POST /auth/signup {email, password}: missing/blank -> 400; Supabase rejects -> 400 with its message; success -> 201 {"user": {id, email, created_at}} (only these fields).
- POST /auth/login: missing/blank -> 400; bad credentials -> 401 {"error": "Invalid login credentials"} (same message whether or not the email exists); success -> 200 {access_token, refresh_token, token_type, expires_in}.
- POST /auth/logout: protected; 204 empty body.
- GET /protected/profile: protected; 200 {id, email, created_at}.
- GET /public/info: 200 {"message": "Welcome stranger! This info is public."}.

The guard (one reusable dependency)
- Parse the Authorization header strictly: exactly "Bearer <token>" (scheme case-insensitive). No header, "Bearer" alone, a bare token without the prefix, another scheme, or extra words -> 401 {"error": "Access token required"} (401, NOT 403) with header WWW-Authenticate: Bearer.
- Verify with auth.get_user(token). If it raises an auth error OR returns no user -> 401 {"error": "Invalid or expired token"}. If Supabase is unreachable (network error) -> 503 {"error": "Authentication service unavailable"}. Never let a request through on any error (fail closed).
- Swagger: use HTTPBearer(auto_error=False) so /docs shows the Authorize padlock on protected routes, while the guard itself produces the 401 responses above.
