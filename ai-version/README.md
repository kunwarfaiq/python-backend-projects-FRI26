# ai-version/ (quarantine)

AI-generated versions for the "AI rematch" of A2 and A3 (Stage 6) and A4 (Stage 7), the A9 scraper (Bonus) and the A17 LLM triage endpoint (Bonus). **None of this is the submission**: the hand-built app lives in the repo root and the scraper in `scraper/`. Results and the full write-ups are in the main README ("AI vs me") and in `scraper/README.md` ("Bonus: AI vs me").

| Folder | What |
|--------|------|
| `check_contract.py` | Fires the 12 A1 contract rules at any running version: `python check_contract.py http://localhost:8000` |
| `a2-sqlite/prompt-v1.md`, `v1/` | A2 round 1: prompt and generated code (7/12) |
| `a2-sqlite/prompt-v2.md`, `v2/` | A2 round 2: improved prompt and regenerated code (12/12) |
| `a3-postgres/prompt-v1.md`, `v1/` | A3 round 1 (crashes on first `up`, secret baked into image, 7/12) |
| `a3-postgres/prompt-v2.md`, `v2/` | A3 round 2 (starts first time, 12/12, no secret in image) |
| `check_auth.py` | Fires the A4 auth checkpoints (14 rules, two fresh users): `python check_auth.py http://localhost:8000` |
| `a4-auth/prompt-v1.md`, `v1/` | A4 round 1 (6/14, logout signs out the wrong user, 403 instead of 401) |
| `a4-auth/prompt-v2.md`, `v2/` | A4 round 2 (14/14) |
| `check_scraper.py` | Fires the A9 scraper checkpoints at any version (cold run, offline rerun, broken page): `python check_scraper.py <dir> --command "python scraper.py"` |
| `a9-scraper/prompt-v1.md`, `v1/` | A9 round 1 (15/17: `Â£` mojibake on every price, `fetched_at` rewritten on rerun, retries 404/403) |
| `a9-scraper/prompt-v2.md`, `v2/` | A9 round 2 (17/17, same data as mine on all 60 books) |
| `check_triage.py` | Fires the A17 triage checkpoints (16 rules) at any version, against a fake misbehaving provider on localhost: `python check_triage.py a17-triage/v2` |
| `a17-triage/prompt-v1.md`, `v1/` | A17 round 1 (10/16: raw model text in the 422, 9 calls and a 502 on timeout, blank note sent to the model) |
| `a17-triage/prompt-v2.md`, `v2/` | A17 round 2 (16/16) |

Run an A2 version: `cd ai-version/a2-sqlite/v2 && uvicorn main:app --port 8771`
Run an A3 version: `cd ai-version/a3-postgres/v2 && cp .env.example .env && docker compose -p aiv2 up` (stop the main stack first, since both use ports 8000).
Run an A4 version (from the repo root, so it finds `.env`): `uvicorn main:app --app-dir ai-version/a4-auth/v2 --port 8772`
Run an A9 version: `cd ai-version/a9-scraper/v2 && python scraper.py` (writes `output/` and `cache/` next to it, both git-ignored).
Run an A17 version (from the repo root, so it reads `.env`): `uvicorn main:app --app-dir ai-version/a17-triage/v2 --port 8773`
