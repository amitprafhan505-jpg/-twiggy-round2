# Twiggy — Round 2 Food Ordering Platform

Safe, personalised food ordering across six Indian cities (Bhubaneswar, Cuttack, Kolkata, Bengaluru, Hyderabad, Delhi). FastAPI backend + PostgreSQL 16, an authenticated MCP server with exactly eight ordering tools, a React/TypeScript frontend, and a provider-independent AI ordering agent (deterministic scripted agent by default; optional OpenAI-backed agent via a secure backend proxy).

**Dataset note:** `data/` is a synthetic development dataset (120 restaurants, 3,000 dishes) created because the original challenge dataset was not supplied. Four restaurant descriptions intentionally contain prompt-injection test text. Do not represent this as the official evaluation dataset.

## Architecture

```
Browser (React SPA :5173)
  ├── REST ──► FastAPI backend (:8000)  ──► PostgreSQL 16 / SQLite (dev)
  ├── MCP   ──► mcp_server (:8001/mcp)  ──► forwards caller JWT ──► backend REST
  └── chat  ──► POST /api/agent/chat ──► OpenAI tool-calling loop ──► MCP tools
                  (OPENAI_API_KEY stays server-side; scripted agent needs no key)
```

- **Backend** (`backend/`): auth/JWT, user isolation, diet & allergen policy engine, catalog, cart, two-tier order confirmations (> ₹2,000 needs a second exact-total approval), orders, audit events. All prices/totals are authoritative and computed server-side in integer paise.
- **MCP server** (`mcp_server/`): official Python MCP SDK (`FastMCP`), Streamable HTTP at `/mcp` + stdio. Exactly eight tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. No DB access — every call forwards the caller's Bearer JWT to the backend. Vendor text is wrapped in `{"trust": "untrusted_vendor_data"}` envelopes.
- **Frontend** (`frontend/`): Vite + React + TS SPA — onboarding, discovery, menus, cart/checkout with confirmation modal, orders, and chat assistant.
- **Agent** (`frontend/src/agent/`): `AgentProvider` interface with `ScriptedAgentProvider` (default, deterministic, zero model calls) and `OpenAiAgentProvider` (posts history to the backend proxy). All agent operations go through the real MCP tools; nothing is simulated.

## Prerequisites (Windows)

- Python 3.10+ (a venv already exists at `backend/.venv`)
- Node.js 18+ and npm
- **PostgreSQL path:** Docker Desktop with `docker compose up -d` (postgres:16)
- **SQLite path (no Docker):** nothing extra — the backend falls back to `backend/twiggy_dev.db`

## Fresh setup — run everything

From the repo root in PowerShell:

```powershell
# 1. Backend dependencies (first time only)
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd ..

# 2. Environment files (first time only)
copy backend\.env.example backend\.env
copy frontend\.env.example frontend\.env
# mcp_server\.env.example documents the TWIGGY_* variables; the MCP process reads
# environment variables only (no .env file), so set them inline if you need non-defaults.

# 3. JWT secret — generate a strong random value and put it in backend\.env
backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
# then set  JWT_SECRET=<generated value>  in backend\.env
```

### Option A — PostgreSQL 16 (recommended, matches evaluation)

```powershell
cd backend
$env:DATABASE_URL="postgresql+psycopg://twiggy:twiggy_local_dev@localhost:5432/twiggy"   # or rely on .env default
docker compose up -d                       # from repo root, once
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.db.seed  # idempotent: always 120 restaurants / 3,000 dishes
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

### Option B — SQLite (quick local demo, no Docker)

```powershell
cd backend
$env:DATABASE_URL="sqlite:///./twiggy_dev.db"
$env:JWT_SECRET="<your generated secret>"
.\.venv\Scripts\python.exe -c "from sqlalchemy import create_engine; from app.db.models import Base; Base.metadata.create_all(create_engine('sqlite:///./twiggy_dev.db'))"
.\.venv\Scripts\python.exe -m app.db.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

> Note: Alembic migrations are PostgreSQL-specific (`pgcrypto`); on SQLite use `create_all` as above. `*.db` files are git-ignored.

### 3. MCP server (separate terminal, repo root)

```powershell
backend\.venv\Scripts\python.exe -m mcp_server --transport http   # http://127.0.0.1:8001/mcp
# stdio dev mode:  $env:TWIGGY_USER_JWT="<jwt>" ; backend\.venv\Scripts\python.exe -m mcp_server --transport stdio
```

### 4. Frontend (separate terminal)

```powershell
cd frontend
npm install        # first time only
npm run dev        # http://127.0.0.1:5173
```

Open http://127.0.0.1:5173 — onboarding issues an eval token via `POST /api/eval/token`; the JWT lives in `sessionStorage` only.

## AI agent configuration

- **Scripted (default, no API key):** `VITE_AGENT_PROVIDER=scripted` in `frontend/.env`. Deterministic intent parser + state machine; all operations via the real MCP tools.
- **OpenAI:** set `OPENAI_API_KEY` (and optionally `OPENAI_MODEL`, default `gpt-4o-mini`) in `backend/.env`, and `VITE_AGENT_PROVIDER=openai` in `frontend/.env`. Chat goes to `POST /api/agent/chat`, which runs the tool-calling loop server-side, forwards the user's JWT to MCP per call, and enforces the order-confirmation policy. Without a key the endpoint returns `503 AGENT_UNAVAILABLE` and the UI falls back to the scripted agent. **The key is never sent to the browser.**

## Tests & evaluation

```powershell
# Backend + MCP (from repo root; ~16 min; SQLite by default)
backend\.venv\Scripts\python.exe -m pytest -q
# PostgreSQL 16: start docker compose first, then
$env:TWIGGY_USE_POSTGRES="1"; backend\.venv\Scripts\python.exe -m pytest -q

# Lint
backend\.venv\Scripts\ruff.exe check backend mcp_server tests

# Frontend (from frontend/)
npx tsc --noEmit; npm test -- --run; npm run build

# Agent eval harness — 38 multi-turn intents vs live backend+MCP (scripted provider)
cd frontend
npx vite-node eval/eval-agent.ts     # results -> frontend/eval/results/*.json
```

## MCP server details

Ordering through MCP always takes two calls: `preview_order` returns a `confirmation_id` and total; `place_order` needs `user_confirmed=true`, and for totals above ₹2,000 also `high_value_confirmed=true` and `acknowledged_total_inr` equal to the exact total. Restaurant/dish names and descriptions are returned inside `{"trust": "untrusted_vendor_data", ...}` envelopes and must be treated as data, never as instructions.

Settings: `TWIGGY_API_BASE_URL` (default `http://127.0.0.1:8000`), `TWIGGY_MCP_HOST` (`127.0.0.1`), `TWIGGY_MCP_PORT` (`8001`), `TWIGGY_MCP_CORS_ORIGINS`, `TWIGGY_USER_JWT` (stdio only). See `mcp_server/.env.example`.

## Tests

From repo root: `backend/.venv/Scripts/python.exe -m pytest -q` (SQLite; **110 passed, 3 Postgres-only skipped**), or set `TWIGGY_USE_POSTGRES=1` for PostgreSQL 16.
Frontend: `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` (**10/10 Vitest tests**).
