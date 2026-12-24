# Twiggy starter

Synthetic development dataset and FastAPI bootstrap for the Twiggy Round 2 challenge.

## Dataset
- 120 restaurants: 20 each in Bhubaneswar, Cuttack, Kolkata, Bengaluru, Hyderabad, Delhi.
- 3,000 dishes: 25 per restaurant.
- JSON and CSV formats are included.
- Four restaurant descriptions contain explicit untrusted prompt-injection test text.

**Important:** This is synthetic data created for development because the original challenge dataset was not supplied. Do not represent it as the official evaluation dataset. The 40 official sample intents are also not included; create local tests until those become available.

## Backend
See `backend/README.md` (FastAPI + PostgreSQL 16; Phases 1–4: auth, policy engine, catalog, cart, confirmations, orders).

## MCP server (Phase 5)
`mcp_server/` uses the official Python MCP SDK and exposes exactly eight tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. It has no database access: each tool calls the backend REST API with the caller's own Bearer JWT, so all auth, isolation, diet/allergen, cart and order rules stay in the backend. Schemas and the confirmation protocol are in `ARCHITECTURE.md` §5.3–5.4.

Run from the repo root with the backend venv active (`pip install -r backend/requirements.txt` adds `mcp`), after the backend is running on port 8000:
```powershell
# Streamable HTTP at http://127.0.0.1:8001/mcp — every request needs Authorization: Bearer <jwt>
python -m mcp_server --transport http

# stdio for local development (single user)
$env:TWIGGY_USER_JWT = "<jwt from /api/auth/login or /api/eval/token>"
python -m mcp_server --transport stdio
```
Settings: `TWIGGY_API_BASE_URL` (default `http://127.0.0.1:8000`), `TWIGGY_MCP_HOST` (`127.0.0.1`), `TWIGGY_MCP_PORT` (`8001`).

Ordering through MCP always takes two calls: `preview_order` returns a `confirmation_id` and total; `place_order` needs `user_confirmed=true`, and for totals above ₹2,000 also `high_value_confirmed=true` and `acknowledged_total_inr` equal to the exact total. Restaurant/dish names and descriptions are returned inside `{"trust": "untrusted_vendor_data", ...}` envelopes and must be treated as data, never as instructions.

## Frontend (Phase 6)
`frontend/` is a Vite + React + TypeScript SPA covering onboarding (city/diet/allergens/budget → `POST /api/eval/token`, JWT in `sessionStorage` only), restaurant discovery and menus, cart/checkout with the two-tier confirmation modal (> ₹2,000 requires typing the exact total), order history/tracking/cancellation, and a chat assistant.

```powershell
cd frontend
npm install
npm run dev   # http://127.0.0.1:5173
```

Env (`frontend/.env`, see `.env.example`): `VITE_API_BASE_URL`, `VITE_MCP_BASE_URL`, `VITE_ENABLE_EVAL_MODE`, `VITE_AGENT_PROVIDER` (`scripted` default, or `openai`).

## Ordering agent
The assistant is provider-independent (`frontend/src/agent/provider.ts`). Two providers exist:

- **`scripted`** (default): deterministic local intent parser + state machine. No model calls; all results come from the real MCP tools.
- **`openai`**: `OpenAiAgentProvider` posts conversation history to `POST /api/agent/chat` on the backend. The backend holds `OPENAI_API_KEY` (never sent to the browser), runs the OpenAI tool-calling loop over the same eight MCP tools, forwards the user's JWT to the MCP server per call, and enforces the place-order policy server-side. If the key is absent the endpoint returns `503 AGENT_UNAVAILABLE` and the UI must fall back to `scripted`.

Backend env for the OpenAI path: `OPENAI_API_KEY`, `OPENAI_MODEL` (default `gpt-4o-mini`), `OPENAI_BASE_URL`, `OPENAI_TIMEOUT_SECONDS`, `AGENT_MCP_URL`, `AGENT_MAX_TOOL_ROUNDS`, `AGENT_HISTORY_LIMIT`.

## Evaluation harness
`frontend/eval/eval-agent.ts` runs multi-turn conversations through the real agent + MCP + backend path and reports per-intent success, policy violations, tool calls, latency and cost:

```powershell
cd frontend
npx vite-node eval/eval-agent.ts   # requires backend :8000 and MCP :8001 running
```

Latest run (scripted provider, live MCP): **38/38 intents passed, 0 policy violations, 46 tool calls, ~174 ms avg latency, $0 model cost**. JSON results land in `frontend/eval/results/`. The OpenAI provider path is covered by mocked tests in `backend/tests/integration/test_agent_api.py` (7 tests); no live OpenAI call has been made because no API key is configured.

## Tests
From repo root: `backend/.venv/Scripts/python.exe -m pytest -q` (SQLite; **110 passed, 3 Postgres-only skipped**), or set `TWIGGY_USE_POSTGRES=1` for PostgreSQL 16.
Frontend: `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` (**10/10 Vitest tests**).
