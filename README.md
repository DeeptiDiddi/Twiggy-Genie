# Twiggy Genie

**AI-powered food ordering platform** built with FastAPI, SQLite, SQLAlchemy, MCP, Gemini, React, Vite, and Tailwind CSS.

Twiggy Genie allows users to discover restaurants, explore menus, manage carts, preview orders, and place orders through a web interface or an AI assistant connected through the Model Context Protocol (MCP).

## Project Features

- FastAPI commerce API with SQLite (local/tests) and PostgreSQL (`psycopg` v3 on Render).
- Streamable HTTP MCP server at `/mcp`.
- Genie AI Agent using Gemini function calling.
- Eight MCP tools for restaurant discovery and order management.
- Multi-role authentication (`customer`, `owner`, `admin`, `restaurant_owner`, `restaurant_manager`) and personalized dietary profiles.
- Dietary and allergen filtering with conservative handling of unknown ingredients.
- Order preview and explicit confirmation before placement.
- High-value order confirmation safeguards.
- React, Vite, and Tailwind CSS frontend with separate Customer, Admin, and Restaurant portals.
- Scripted end-to-end evaluation harness.

### Feature Status

Status below was verified directly against the current repository code (`backend/app/` and `frontend/src/`).

| Feature | Status | Notes |
|---|---|---|
| Commerce API (auth, profile, catalog, cart, orders) | **Completed** | FastAPI routers in `backend/app/routers/`. |
| Multi-role RBAC & separate portals (`/`, `/admin`, `/restaurant/dashboard`) | **Completed** | Backend role guards plus frontend route guards in `frontend/src/App.tsx`. |
| MCP server (`/mcp`) with 8 tools & Bearer JWT auth | **Completed** | Streamable HTTP transport with per-user auth and deactivated-user rejection. |
| Genie AI assistant (Gemini function calling) | **Completed** | Tool-calling loop, guardrails, and prompt-injection defenses. |
| Order preview, explicit confirmation & high-value safeguard | **Completed** | Re-checks restaurant approval and dish availability inside `place_order()` before creation. |
| Admin Console & Restaurant Owner/Manager portals | **Completed** | Approvals, multi-restaurant assignments, menu/order management, analytics, audit logs, OWNER-only admin/settings views. |
| Secure invitation flow & one-time manual link fallback | **Completed** | Cryptographic single-use expiring tokens; returns `manual_invite_url` only to authorized creators when `email_sent` is `false`. |
| Production deployment & PostgreSQL support | **Completed** | Multi-stage `Dockerfile`, idempotent startup seeding with advisory lock, and production refusal of SQLite fallback. |
| Voice input / speech output (`en-IN` / `te-IN`) | **Partial** | Web Speech API hooks and unit tests (`6/6`) are implemented; physical Chrome microphone/speaker hardware testing is still pending. |
| Allergen & ingredient verification | **Partial** | Backend blocks known conflicts and treats missing ingredient data as `UNKNOWN` (never `SAFE`), but seeded dishes are not externally allergen-certified. |
| SMTP email delivery (invitations & password resets) | **Partial** | SMTP integration exists (`backend/app/services/email.py`), and manual copy-link fallback works for invitations, but automated email requires configured `SMTP_*` credentials. |
| Live PostgreSQL order integration tests | **Partial** | Suite exists in `backend/tests/test_postgres_orders_checkout.py`, but requires `TEST_DATABASE_URL` to run (skipped when unset). |
| Seeded dish categories | **Partial** | 2,909 unambiguous dishes are categorized; 91 Veg Thali dishes remain `Uncategorized`. |
| Order notifications | **Partial** | In-app customer notifications API (`GET /api/orders/notifications`) is implemented; no push, SMS, email alerts, or WebSockets. |
| Formal database migrations (Alembic) | **Partial** | Schema initialization is handled via SQLAlchemy `init_db()` and CLI helpers; no Alembic migration directory is configured. |
| Online payment gateway (e.g., Razorpay / Stripe) | **Not Implemented** | Orders are recorded without live payment processing, refunds, or webhooks. |
| Live GPS / map-based delivery rider tracking | **Not Implemented** | Distance/ETA is calculated heuristically (`backend/app/services/eta.py`); no live map or courier feed. |
| Real-time WebSocket / push / SMS updates | **Not Implemented** | Status updates use REST polling/fetching rather than push sockets or SMS. |
| Public restaurant self-registration | **Not Implemented** | Restaurant accounts are strictly created via Admin/Owner invitation only. |
| Coupons, loyalty points, and customer reviews | **Not Implemented** | No promo-code, loyalty, or rating-submission endpoints exist. |

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture, security layers, confirmation flow, and limitations.
- [DATASET_ANALYSIS.md](DATASET_ANALYSIS.md) — Dataset audit and analysis.
- [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) — SQLite schema, constraints, indexes, and seeding.
- [COMMERCE_API.md](COMMERCE_API.md) — Restaurants, menus, ETA, safety engine, carts, and orders.
- [MCP_SERVER.md](MCP_SERVER.md) — Streamable HTTP MCP server, authentication, and tools.
- [GENIE_AGENT.md](GENIE_AGENT.md) — Gemini function calling, Genie API, guardrails, and prompt-injection defense.
- [eval/EVAL_REPORT.md](eval/EVAL_REPORT.md) — End-to-end evaluation report.

## Project Structure

```text
Twiggy-Genie/
├── backend/            # FastAPI, SQLAlchemy, SQLite, MCP, Genie Agent
├── dataset/            # Restaurant, dish, and intent datasets
├── eval/               # Evaluation scripts and reports
├── frontend/           # React + Vite + Tailwind CSS
├── ARCHITECTURE.md
├── COMMERCE_API.md
├── DATABASE_SCHEMA.md
├── DATASET_ANALYSIS.md
├── GENIE_AGENT.md
├── MCP_SERVER.md
└── README.md
```

## Environment Variables

Copy `backend/.env.example` to `backend/.env` and configure your own values.

Never commit your actual `.env` file or expose API keys and secrets.

| Variable | Description | Default / Example |
|---|---|---|
| `APP_NAME` | FastAPI application title | `Twiggy Genie API` |
| `APP_ENV` | Application environment | `development` |
| `DEBUG` | FastAPI debug mode | `true` |
| `DATABASE_URL` | SQLAlchemy database URL | `sqlite:///./twiggy_genie.db` |
| `DATASET_DIR` | Dataset directory relative to backend | `../dataset` |
| `JWT_SECRET_KEY` | JWT signing secret | Set a strong random value |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime | `60` |
| `ORDER_CONFIRMATION_TTL_SECONDS` | Order preview confirmation lifetime | `300` |
| `AVG_DELIVERY_SPEED_KMH` | Assumed delivery speed | `25.0` |
| `DELIVERY_BASE_FEE` | Base delivery fee in INR | `25` |
| `DELIVERY_FEE_PER_KM` | Distance-based delivery fee | `5` |
| `HIGH_VALUE_ORDER_THRESHOLD` | High-value order threshold in INR | `2000` |
| `ORDER_SIMULATOR_ENABLED` | Enable dev-only order status simulator | `false` |
| `ORDER_SIMULATOR_INTERVAL_SECONDS` | Simulator transition interval | `15.0` |
| `INIT_OWNER_ON_STARTUP` | Opt-in one-time OWNER bootstrap on Render Free | `false` |
| `GEMINI_API_KEY` | Gemini API key | Your API key |
| `GEMINI_MODEL` | Gemini model | `gemini-2.5-flash` |
| `GEMINI_TIMEOUT_SECONDS` | Gemini request timeout | `30.0` |
| `GEMINI_MAX_TOOL_ROUNDS` | Maximum tool-calling rounds | `8` |
| `MCP_SERVER_URL` | Optional remote MCP server URL | Blank for in-process mode |
| `CORS_ORIGINS` | Allowed frontend origins | Local frontend URLs |

For production (e.g., Render Docker Web Service), configure a PostgreSQL `DATABASE_URL`, `APP_ENV=production`, and a persistent, strong `JWT_SECRET_KEY`. The backend refuses to start in production without `JWT_SECRET_KEY` or if `DATABASE_URL` points to SQLite. Never use placeholder secrets in production.

Generate a random secret locally with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Local Setup and Run

### Backend

```powershell
cd backend
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m app.init_db
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Backend health endpoint:

```text
http://127.0.0.1:8000/api/health
```

### Frontend

Open another terminal:

```powershell
cd frontend
npm install
npx vite --host 127.0.0.1 --port 5173
```

Frontend:

```text
http://127.0.0.1:5173
```

The local Vite development server proxies `/api` and `/mcp` requests to the backend.

## Authentication and Profile API

Supported diet values:

- `veg`
- `nonveg`
- `jain`
- `eggetarian` (normalized to `egg`)

### 1. Signup

`POST /api/auth/signup`

Example request:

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

Returns an access token and user profile.

### 2. Login

`POST /api/auth/login`

Example request:

```json
{
  "email": "user@example.com",
  "password": "StrongPassword123!"
}
```

Returns an access token and user profile.

### 3. Evaluation Token

`POST /api/eval/token`

Creates an isolated evaluation user and returns a Bearer JWT.

Example request:

```json
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Bengaluru",
  "budget": 500
}
```

Example response:

```json
{
  "token": "<jwt>"
}
```

### 4. Bearer Authentication

Pass the returned JWT in the `Authorization` header:

```http
Authorization: Bearer <jwt>
```

Example:

```bash
curl http://localhost:8000/api/auth/me \
  -H "Authorization: Bearer <jwt>"
```

Missing, malformed, invalid-signature, or expired tokens return `HTTP 401 Unauthorized`.

### 5. Demo / Test Login Credentials

This repository does **not** ship with pre-seeded demo user accounts or hardcoded passwords. `backend/app/seed/seed_db.py` seeds only restaurants and dishes (`Restaurant` and `Dish` tables), and `backend/app/init_db.py` never creates default users.

To test each role safely in your own environment:

- **Customer account:** Register through `/signup` in the UI or call `POST /api/auth/signup` with your own email and password (as shown in step 1 above).
- **Isolated evaluation customer (API/MCP):** Call `POST /api/eval/token` (step 3 above) to create a temporary evaluation user and receive a Bearer JWT.
- **Platform OWNER account:** Run the CLI bootstrap helper with environment variables (never hardcoded):
  ```powershell
  cd backend
  $env:OWNER_EMAIL="owner@example.com"
  $env:OWNER_PASSWORD="<strong-password-min-10-chars>"
  python -m app.init_owner
  ```
  On Render Free (no Shell access), temporarily set `INIT_OWNER_ON_STARTUP=true`, `OWNER_EMAIL`, and `OWNER_PASSWORD` for one deploy, then remove `OWNER_PASSWORD` and set `INIT_OWNER_ON_STARTUP=false`.
- **Platform ADMIN account:** Run `python -m app.init_admin` with `ADMIN_EMAIL` and `ADMIN_PASSWORD` environment variables set (or create an admin from the OWNER-only `/admin/admins` page).
- **Restaurant Owner / Manager account:** There is no public restaurant signup. Sign in as `OWNER` or `ADMIN`, invite the account from the Admin Console (`/admin/restaurants`, `/admin/owners`, or `/admin/managers`), open the invitation link (emailed via SMTP or copied via the authorized one-time fallback banner when SMTP is unset), set a password, and sign in at `/restaurant/login`.

Never commit real credentials or reuse production passwords for testing.

## MCP Server

Twiggy Genie exposes a Streamable HTTP MCP server at:

```text
http://localhost:8000/mcp
```

The server uses per-user Bearer JWT authentication.

### Registered MCP Tools

1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

Order placement requires a valid confirmation ID returned by `preview_order`.

See [MCP_SERVER.md](MCP_SERVER.md) for tool schemas, request examples, and error handling.

## Testing

Run backend tests:

```powershell
cd backend
python -m pytest -v
```

Latest verified backend test run (`cd backend; python -m pytest -v`):

**156 passed, 0 failed, 4 skipped, 2 warnings in 587.67s (0:09:47).**

- The `4` skipped tests are live PostgreSQL integration tests in `backend/tests/test_postgres_orders_checkout.py`. They were skipped because `TEST_DATABASE_URL` was not set in the test runner environment; by design, those tests strictly refuse to fall back to `DATABASE_URL` or SQLite.
- To run those 4 skipped tests, set `TEST_DATABASE_URL` to a dedicated PostgreSQL test database and run:
  ```powershell
  cd backend
  python -m pytest -v tests/test_postgres_orders_checkout.py
  ```
- Frontend voice utility tests (`cd frontend; node --test tests/speechUtils.test.mjs`): **6/6 test groups passed.**
- Frontend production build (`cd frontend; npm run build`): **`tsc -b && vite build` passed (`0` errors).**

## Frontend Build

Build the frontend for production:

```powershell
cd frontend
npm install
npm run build
```

The production build is generated in `frontend/dist/`.

## End-to-End Evaluation

The project includes scripted and live Gemini evaluation modes.

### Scripted evaluation

```powershell
python eval/run_eval.py --mode scripted
```

### Live Gemini evaluation

Requires a valid `GEMINI_API_KEY` in `backend/.env`.

```powershell
python eval/run_eval.py --mode live
```

### Previously recorded evaluation result

The recorded scripted evaluation run on `2026-12-23T17:36:02Z` reported:

- Total scenarios: 35
- Passed: 35
- Failed: 0
- Skipped: 0
- Reported success rate: 100%

The evaluation report and results are available here:

- [EVAL_REPORT.md](eval/EVAL_REPORT.md)
- [eval_results.json](eval/eval_results.json)

## AI Usage Log

This project uses AI both as a **runtime product feature** and as a **development assistant**:

### Runtime AI (in the application)
- **Google Gemini API (`GEMINI_MODEL`, default `gemini-2.5-flash`)** powers the Genie assistant (`/api/genie/chat`) via function calling across the 8 MCP tools. All safety checks (dietary/allergen validation, order preview, confirmation token checks, RBAC, and restaurant scoping) are enforced deterministically in backend code, not left to the LLM prompt.

### AI-Assisted Development
- **Coding assistant (Google Antigravity):** Used during development for code exploration, debugging, drafting targeted backend/frontend edits, writing and updating automated pytest and unit tests, PostgreSQL compatibility checks, Docker deployment configuration, security/history audits, and documentation updates.
- **Human ownership & review:** Project requirements, business rules (such as multi-role separation, conservative handling of unknown allergens, and order-confirmation workflows), production environment variables (PostgreSQL, JWT secret, SMTP credentials, and initial OWNER bootstrap), manual review of diffs/proposals, explicit approval before database or code changes, and real inbox/deployment verification were performed and approved by the project author.
- **Known verification boundary:** Physical Chrome microphone and speaker hardware tests were intentionally left as pending rather than simulated or claimed as passed.

## Security Notes

- Keep `.env` files private.
- Use strong production JWT secrets.
- Authenticate MCP requests using Bearer tokens.
- Require explicit confirmation before placing an order.
- Validate dietary and allergen constraints.
- Do not expose credentials in source code or public repositories.

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy |
| Database | SQLite (local/tests), PostgreSQL (`psycopg` v3 on Render) |
| AI | Gemini |
| Agent integration | MCP, Python MCP SDK |
| Frontend | React, TypeScript, Vite |
| Styling | Tailwind CSS |
| Testing | Pytest, scripted evaluation |

---

**Repository:** [Twiggy Genie on GitHub](https://github.com/DeeptiDiddi/Twiggy-Genie)