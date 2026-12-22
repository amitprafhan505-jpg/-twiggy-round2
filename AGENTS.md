# Twiggy — agent notes

## Stack
- `backend/` — FastAPI (`/api/*`), SQLAlchemy + Alembic. Venv: `backend/.venv`.
- `mcp_server/` — authenticated MCP server, Streamable HTTP at `http://127.0.0.1:8001/mcp`, exactly 8 tools. CORS origins via `TWIGGY_MCP_CORS_ORIGINS` (default includes Vite dev origins).
- `frontend/` — Vite + React + TS SPA. Env: `VITE_API_BASE_URL`, `VITE_MCP_BASE_URL`, `VITE_ENABLE_EVAL_MODE` (see `frontend/.env.example`).
- `tests/` — pytest suite (unit, integration, security, mcp). `pytest.ini` sets `testpaths=tests`, `pythonpath=backend .`.
- `data/` — synthetic seed JSON (do not modify).

## Running locally (SQLite dev mode, no Docker needed)
1. Backend (from `backend/`, using its venv):
   `../backend/.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000`
   (DB defaults to SQLite `backend/twiggy_dev.db` when Postgres is unavailable; seed via the app's seed path — see `backend/app/db/seed.py`.)
2. MCP server: `backend/.venv/Scripts/python.exe -m mcp_server` (port 8001).
3. Frontend: `cd frontend && npm run dev` → http://127.0.0.1:5173

## Verification commands
- Frontend: `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`
- Backend/MCP: from repo root `backend/.venv/Scripts/python.exe -m pytest -q` (~6 min; 103 pass, 3 Postgres-only skips expected).

## Phase 6 notes
- Assistant agent is a deterministic local intent parser (`frontend/src/agent/`), not an LLM — no external model credential configured. It drives only the 8 MCP tools and never simulates results.
- Orders > ₹2,000 require two confirmations (YES, then exact total). Assistant collects a delivery address when the profile has none.
- Merchant/vendor text is untrusted: always render escaped with the "UNTRUSTED DATA" label.
