# Twiggy Genie

Full-stack AI food ordering platform (FastAPI + SQLite/SQLAlchemy + MCP + Gemini + React/Vite/Tailwind).

> Status: **Modules 1–8 complete** — full-stack AI food ordering platform with FastAPI Commerce API, official Streamable HTTP MCP Server (`/mcp`), Genie AI Agent (`/api/genie/chat`), 35-scenario evaluation harness, React + Vite + Tailwind frontend, and architecture docs.

---

## Documentation
- [ARCHITECTURE.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/ARCHITECTURE.md) — System diagrams, security layers, confirmation flow, and limitations
- [DATASET_ANALYSIS.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/DATASET_ANALYSIS.md) — Read-only audit of `dataset/`
- [DATABASE_SCHEMA.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/DATABASE_SCHEMA.md) — SQLite schema (`8` tables), constraints, indexes, and seeding
- [COMMERCE_API.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/COMMERCE_API.md) — Restaurants, menus, ETA, safety engine, cart, orders & simulator
- [MCP_SERVER.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/MCP_SERVER.md) — Streamable HTTP `/mcp` server, auth, and all 8 tools
- [GENIE_AGENT.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/GENIE_AGENT.md) — Gemini function calling, `/api/genie/chat`, guardrails & prompt-injection defense
- [eval/EVAL_REPORT.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/eval/EVAL_REPORT.md) — 35-scenario end-to-end evaluation report

---

## Project Layout

```text
Twiggy-Genie/
├── dataset/            # Read-only supplied restaurants, dishes & intents
├── backend/            # FastAPI + SQLAlchemy + SQLite + MCP server + Genie agent + pytest
├── eval/               # End-to-end evaluation script & reports (run_eval.py, EVAL_REPORT.md)
├── frontend/           # React + Vite + Tailwind CSS TypeScript SPA
├── ARCHITECTURE.md
├── COMMERCE_API.md
├── DATABASE_SCHEMA.md
├── DATASET_ANALYSIS.md
├── GENIE_AGENT.md
├── MCP_SERVER.md
└── README.md
```

---

## Environment Variables

Copy `backend/.env.example` to `backend/.env` and set your own secrets (never commit `.env`):

| Variable | Description | Default / Example |
|---|---|---|
| `APP_NAME` | FastAPI application title | `Twiggy Genie API` |
| `APP_ENV` | Environment (`development` / `production`) | `development` |
| `DEBUG` | FastAPI debug mode | `true` |
| `DATABASE_URL` | SQLAlchemy database URL | `sqlite:///./twiggy_genie.db` |
| `DATASET_DIR` | Path to dataset folder (relative to `backend/`) | `../dataset` |
| `JWT_SECRET_KEY` | Strong random secret for signing JWTs (**required in production**) | `CHANGE_ME_TO_A_STRONG_RANDOM_SECRET` |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT access token lifetime | `60` |
| `ORDER_CONFIRMATION_TTL_SECONDS` | Expiring `preview_order` token lifetime | `300` |
| `AVG_DELIVERY_SPEED_KMH` | Assumed speed for Haversine travel ETA | `25.0` |
| `DELIVERY_BASE_FEE` | Base delivery fee (INR) | `25` |
| `DELIVERY_FEE_PER_KM` | Distance fee component (INR/km) | `5` |
| `HIGH_VALUE_ORDER_THRESHOLD` | Threshold triggering high-value warning | `2000` |
| `ORDER_SIMULATOR_ENABLED` | Enable background order status simulator | `true` |
| `ORDER_SIMULATOR_INTERVAL_SECONDS` | Seconds per simulated status transition | `5.0` |
| `GEMINI_API_KEY` | Gemini API key (used by Genie AI Agent) | `your_gemini_api_key_here` |
| `GEMINI_MODEL` | Gemini model name | `gemini-2.5-flash` |
| `GEMINI_TIMEOUT_SECONDS` | Gemini / MCP request timeout (seconds) | `30.0` |
| `GEMINI_MAX_TOOL_ROUNDS` | Max tool-calling rounds per chat turn | `8` |
| `MCP_SERVER_URL` | Optional remote `/mcp` URL (blank = in-process) | `` |
| `CORS_ORIGINS` | Comma-separated allowed origins | `http://localhost:5173,http://127.0.0.1:5173` |

> In `development`, if `JWT_SECRET_KEY` is unset or left as the placeholder, the server generates an ephemeral random secret per process and logs a warning. For persistent local tokens, generate a strong key into `backend/.env` (which is gitignored — never commit it):
>
> ```powershell
> python -c "import secrets; print(secrets.token_urlsafe(48))"
> ```
>
> In `production`, the application fails fast with a `RuntimeError` if `JWT_SECRET_KEY` is missing or still set to the placeholder value.

---

## Local Setup & Run

```powershell
cd backend
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m app.init_db
uvicorn app.main:app --reload
```

Run tests:

```powershell
cd backend
python -m pytest -v
```

---

## Authentication & Profile API

Supported `diet` values: `veg`, `nonveg`, `jain`, `eggetarian` (normalized to `egg`).

### 1. Signup — `POST /api/auth/signup`
Request:
```json
{
  "email": "user@example.com",
  "password": "StrongPassword123!",
  "full_name": "Asha Nair",
  "address": "12 MG Road",
  "city": "Bengaluru",
  "diet": "veg",
  "allergens": ["peanuts"],
  "default_budget": 500
}
```
Response (`201 Created`):
```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "user": {
    "id": "...",
    "email": "user@example.com",
    "full_name": "Asha Nair",
    "diet": "veg",
    "allergens": ["peanuts"],
    "city": "Bengaluru",
    "default_budget": 500,
    "address": "12 MG Road",
    "lat": null,
    "lng": null,
    "is_eval_user": false,
    "created_at": "...",
    "updated_at": "..."
  }
}
```

### 2. Login — `POST /api/auth/login`
Request:
```json
{
  "email": "user@example.com",
  "password": "StrongPassword123!"
}
```
Response (`200 OK`): same format as signup (`access_token`, `token_type`, `user`).

### 3. Mandatory Evaluation Token — `POST /api/eval/token`
Creates a fresh isolated user on every request (no signup/login required) and returns a Bearer JWT.

Request:
```json
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Kakinada",
  "budget": 500
}
```
Response (`200 OK`):
```json
{
  "token": "<jwt>"
}
```

### 4. Using Bearer Authentication
Pass the JWT from `/api/auth/signup`, `/api/auth/login`, or `/api/eval/token` in the `Authorization` header:

```bash
curl http://localhost:8000/api/auth/me \
  -H "Authorization: Bearer <jwt>"

curl http://localhost:8000/api/profile \
  -H "Authorization: Bearer <jwt>"

curl -X PUT http://localhost:8000/api/profile \
  -H "Authorization: Bearer <jwt>" \
  -H "Content-Type: application/json" \
  -d '{"diet": "jain", "allergens": ["gluten"], "default_budget": 400}'
```

Missing, malformed, invalid-signature, or expired tokens return `HTTP 401 Unauthorized`.

---

## MCP Server (`/mcp`)

Twiggy Genie exposes an official Python MCP SDK **Streamable HTTP** server at `http://localhost:8000/mcp` (and `/mcp/`) using the same per-user Bearer JWT authentication.

- Registered tools (exact names): `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- Quick test after obtaining a token from `/api/auth/login` or `/api/eval/token`:
  ```bash
  curl -X POST http://localhost:8000/mcp \
    -H "Authorization: Bearer <jwt>" \
    -H "Accept: application/json, text/event-stream" \
    -H "Content-Type: application/json" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
  ```
- See [MCP_SERVER.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/MCP_SERVER.md) for input schemas, output examples, error handling, and Python MCP client usage.

---

## Verified Test Results (Modules 1–5)

Command: `Set-Location backend; python -m pytest -v`

- **Status:** **`62 passed, 0 failed, 2 warnings in 47.04s`**
  - Module 1 (`tests/test_database.py`): `10` passed
  - Module 2 (`tests/test_auth.py`): `19` passed
  - Module 3 (`tests/test_commerce.py`): `16` passed
  - Module 4 (`tests/test_mcp.py`): `6` passed
  - Module 5 (`tests/test_genie.py`): `11` passed
- **Database integrity (`backend/twiggy_genie.db`):** `8` tables, `120` restaurants, `3,000` dishes, `PRAGMA integrity_check = ok`, `PRAGMA foreign_key_check = []`.

---

## Frontend Setup & Run (Module 7)

```powershell
cd frontend
npm install
npx vite --host 127.0.0.1 --port 5173
```

- Production build (`tsc -b && vite build`): `npm run build` (output in `frontend/dist/`).
- Local dev proxies `/api` and `/mcp` to `http://127.0.0.1:8000` (configured in [vite.config.ts](file:///c:/Users/deept/Desktop/Twiggy-Genie/frontend/vite.config.ts)).
- Pages: `/login`, `/signup`, `/restaurants`, `/restaurants/:restaurantId`, `/cart`, `/orders`, `/genie`, `/profile`.
- **Note:** On Windows PowerShell, prefer `npx vite --host 127.0.0.1 --port 5173` rather than `npm run dev -- --host ...` if flags are stripped by npm.

---

## End-to-End Evaluation (Module 6)

```powershell
# Repeatable scripted Gemini mode (exercises real /api/eval/token, /api/genie/chat, and /mcp)
python eval/run_eval.py --mode scripted

# Live Gemini API mode (requires valid GEMINI_API_KEY in backend/.env)
python eval/run_eval.py --mode live
```

- **Latest verified run (`scripted` mode, `2026-12-23T17:36:02Z`):** **`35` total (`25` from `dataset/intents.json` + `10` supplementary), `35` passed, `0` failed, `0` skipped — `100.0%`**.
- Reports: [eval/EVAL_REPORT.md](file:///c:/Users/deept/Desktop/Twiggy-Genie/eval/EVAL_REPORT.md) and [eval/eval_results.json](file:///c:/Users/deept/Desktop/Twiggy-Genie/eval/eval_results.json).
