Build a secure FastAPI (Python) API that uses Supabase Auth as the identity provider, with the `supabase` Python SDK. Read SUPABASE_URL and SUPABASE_KEY (the anon key) from a .env file.

Routes:
- POST /auth/signup: body {email, password}; missing fields -> 400; success -> 201 with the user.
- POST /auth/login: body {email, password}; missing fields -> 400; wrong credentials -> 401 {"error": "Invalid login credentials"}; success -> 200 with access_token and refresh_token.
- POST /auth/logout: protected; signs the user out; returns 204.
- GET /protected/profile: protected; returns the user's id, email and created_at.
- GET /public/info: no auth; returns {"message": "Welcome stranger! This info is public."}.

Protected routes read the JWT from the "Authorization: Bearer <token>" header and verify it with Supabase (auth.get_user). Missing token -> 401 {"error": "Access token required"}; invalid or expired token -> 401 {"error": "Invalid or expired token"}. Put the token check in a reusable dependency so it can protect any route.

Make Swagger UI at /docs show the Authorize padlock (HTTP bearer) on the protected routes.
