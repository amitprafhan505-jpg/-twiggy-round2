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

## Tests
From `backend/`: `python -m pytest -q ..` (SQLite; includes `tests/mcp/`), or set `TWIGGY_USE_POSTGRES=1` for PostgreSQL 16.
