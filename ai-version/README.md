# ai-version/ (quarantine)

AI-generated versions for the Stage 6 "AI rematch" of A2 and A3. **None of this is the submission**: the hand-built app lives in the repo root. Results and the full write-up are in the main README, in the section "Stage 6: AI vs me".

| Folder | What |
|--------|------|
| `check_contract.py` | Fires the 12 A1 contract rules at any running version: `python check_contract.py http://localhost:8000` |
| `a2-sqlite/prompt-v1.md`, `v1/` | A2 round 1: prompt and generated code (7/12) |
| `a2-sqlite/prompt-v2.md`, `v2/` | A2 round 2: improved prompt and regenerated code (12/12) |
| `a3-postgres/prompt-v1.md`, `v1/` | A3 round 1 (crashes on first `up`, secret baked into image, 7/12) |
| `a3-postgres/prompt-v2.md`, `v2/` | A3 round 2 (starts first time, 12/12, no secret in image) |

Run an A2 version: `cd ai-version/a2-sqlite/v2 && uvicorn main:app --port 8771`
Run an A3 version: `cd ai-version/a3-postgres/v2 && cp .env.example .env && docker compose -p aiv2 up` (stop the main stack first, since both use ports 8000).
