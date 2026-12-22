# Twiggy Backend

FastAPI backend with PostgreSQL 16 (SQLAlchemy 2.x + Alembic), bcrypt password hashing, JWT authentication, and database-backed user isolation.

## Run locally
1. Start PostgreSQL 16 (from repo root): `docker compose up -d`
2. Activate the virtual environment: `.\.venv\Scripts\Activate.ps1` (install via `pip install -r requirements.txt` if needed).
3. Copy `.env.example` to `.env` and set a strong random `JWT_SECRET` (at least 32 bytes; no default secret is allowed outside `APP_ENV=test`):
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
4. Run migrations and seed the preserved synthetic dataset:
   ```powershell
   alembic upgrade head
   python -m app.db.seed
   ```
5. Start the API server (note: starter `app.py` was replaced by the `app` package):
   ```powershell
   uvicorn app.main:app --reload --port 8000
   ```

## Phase 2 Endpoints
- `GET /health`, `GET /ready`
- `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`
- `GET /api/me`, `PATCH /api/me/profile`
- `POST /api/eval/token` (returns exact `{"token": "<jwt>"}`, creates a new DB user row per call)

## Phase 3–4 Endpoints (all require `Authorization: Bearer <jwt>`)
- Catalog: `GET /api/cities`, `/api/cuisines`, `/api/allergens`, `/api/restaurants`, `/api/restaurants/{id}`, `/api/restaurants/{id}/menu`, `/api/dishes/search`, `/api/dishes/{id}`
- Cart: `GET/DELETE /api/cart`, `POST /api/cart/items`, `PATCH/DELETE /api/cart/items/{dish_id}`
- Confirmations: `POST /api/confirmations`, `GET /api/confirmations/{id}`, `POST /api/confirmations/{id}/confirm`, `POST /api/confirmations/{id}/confirm-high-value` (only when total > ₹2,000), `POST /api/confirmations/{id}/cancel`
- Orders: `POST /api/orders` (201 new, 200 idempotent replay), `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`

## MCP server
See the root `README.md` (`python -m mcp_server`, run from the repo root).

## Tests
Run from `backend/` with the virtual environment active:
```powershell
python -m pytest -q ..             # in-memory SQLite (PostgreSQL-only tests are skipped); includes tests/mcp
$env:TWIGGY_USE_POSTGRES="1"; python -m pytest -q ..   # real PostgreSQL 16 (uses TEST_DATABASE_URL, default twiggy_test DB)
```

Dataset files in `../data` are preserved unchanged (120 restaurants, 3,000 dishes).
