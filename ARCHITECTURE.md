# Twiggy Genie — System Architecture (`ARCHITECTURE.md`)

> Full-stack AI food ordering platform designed for strict per-user isolation, deterministic backend safety, official MCP interoperability, multi-role restaurant governance, and resistance to prompt injection.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    U["User / Browser<br/>React + Vite + Tailwind"] -->|"Dev: Vite :5173 proxy (/api, /mcp)<br/>Prod Docker: single port :10000"| API["FastAPI App & Static SPA<br/>(backend/app/main.py)<br/>/api/* + /assets + SPA fallback"]
    EXT["External MCP Client / Grader"] -->|"Streamable HTTP + Bearer JWT (/mcp)"| MCP
    API -->|"In-process Python call"| GENIE["Genie AI Agent<br/>(backend/app/agent/)"]
    GENIE -->|"Gemini REST API"| GEM["Gemini generateContent"]
    GENIE -->|"In-process ASGITransport<br/>or remote MCP_SERVER_URL<br/>JSON-RPC 2.0 + User Bearer JWT"| MCP["Official Python MCP Server<br/>(FastMCP, exact 8 tools)"]
    API --> SVC["Commerce, Safety & Platform Services<br/>catalog / eta / safety / cart / orders /<br/>audit / email"]
    MCP --> SVC
    SVC -->|"Optional SMTP (TLS)"| SMTP["SMTP Server"]
    SIM["Optional Order Simulator<br/>(disabled by default; dev-only)"] --> DB
    SVC --> DB[("SQLite (local/tests) or<br/>PostgreSQL (Render, psycopg v3)<br/>SQLAlchemy 2.0")]
```

### Deployment Modes
- **Local development:** Vite dev server (`:5173`) serves the React SPA and proxies `/api` and `/mcp` to FastAPI (`:8000`).
- **Production combined Docker image (`Dockerfile`):** Stage 1 (`node:20-alpine`) builds `frontend/dist`; Stage 2 (`python:3.10-slim`) runs Uvicorn on `0.0.0.0:${PORT:-10000}`. FastAPI serves `/api/*`, `/mcp`, `/uploads`, `/assets`, and a path-contained SPA fallback (`index.html`, returning JSON `404` for traversal attempts outside `frontend/dist`).

### Core Architectural Principle
**Single source of truth:** All business logic, dietary rules, allergen blocking, pricing, ETA calculation, ownership checks, confirmation-token verification, audit logging, and email delivery live inside `backend/app/services/`. Both the REST API (`/api/*`) and the MCP server (`/mcp`) delegate directly to those services. Neither the frontend, nor MCP handlers, nor the LLM ever make authoritative safety or pricing decisions.

---

## 2. Three Primary Subsystems

### 2.1 Twiggy Commerce & Governance API (`backend/app/routers/`)
Mounted routers (9 total): `admin`, `auth`, `cart`, `catalog`, `genie`, `invitations`, `orders`, `profile`, and `restaurant_owner`.

- **Auth & Profiles (`auth.py`, `profile.py`):** `bcrypt` password hashing, `HS256` JWTs with strict production secret fail-safe, `extra="forbid"` on profile updates, single-use SHA-256-hashed password reset tokens (`password_reset_tokens`), and `POST /api/eval/token` to create a fresh isolated evaluation user per request.
- **Catalog & Menu (`catalog.py`, `services/catalog.py`):** Serves the supplied dataset (`120` restaurants, `3,000` dishes; `description: null` on dishes because `dataset/dishes.json` lacks dish descriptions). Customer discovery filters strictly to `approval_status == "approved"` restaurants and `is_available == True` dishes. Free-text city queries handle unlisted cities cleanly with empty results.
- **ETA & Fee Engine (`services/eta.py`):** Great-circle Haversine distance + configurable travel speed (`25 km/h`) + `prep_minutes`. When delivery coordinates are absent, returns `eta_available: false` and `eta_minutes: null` instead of fabricating values.
- **Cart, Orders & Notifications (`cart.py`, `orders.py`, `services/cart.py`, `services/orders.py`):** One isolated cart per user, single-restaurant enforcement, two-phase checkout (`order_confirmations` with TTL + SHA-256 `cart_hash`), immutable `order_items` price snapshots, post-preview restaurant approval and dish availability re-checks inside `place_order()`, owner-scoped tracking/cancellation, and persisted `order_notifications` (`GET /api/orders/notifications`, `POST /api/orders/notifications/{notification_id}/read`).
- **Manual Restaurant Fulfillment & Optional Simulator (`restaurant_owner.py`, `services/order_simulator.py`):** Orders start in `PLACED` and are accepted, rejected, or progressed exclusively by assigned `restaurant_owner` or `restaurant_manager` accounts scoped via `restaurant_assignments`. The development-only simulator is **disabled by default** (`ORDER_SIMULATOR_ENABLED=false`, `ORDER_SIMULATOR_INTERVAL_SECONDS=15.0`).
- **5-Role RBAC, Audit Logging & Invitations (`admin.py`, `invitations.py`, `services/audit.py`, `services/email.py`):**
  - Enforces `owner`, `admin`, `restaurant_owner`, `restaurant_manager`, and `customer` roles with live DB role and `is_active` checks.
  - Logs sensitive platform actions immutably to `admin_audit_logs` via `services/audit.py`.
  - Manages single-use, expiring invitations (`account_invitations`, SHA-256 token hash only) for `restaurant_owner` and `restaurant_manager` accounts with optional SMTP delivery via `services/email.py`.
  - **Manual invitation link fallback:** When `SMTP_*` is unconfigured (`email_sent` is `false`), `create` and `resend` responses include `manual_invite_url` strictly for authorized `OWNER` / `ADMIN` callers. Raw tokens are never stored in the DB, logs, or audit records and are never returned by `GET`, list, or `revoke` endpoints.
  - **One-time OWNER bootstrap:** Opt-in `INIT_OWNER_ON_STARTUP=true` runs `bootstrap_owner_on_startup()` inside the PostgreSQL startup advisory lock (`startup_advisory_lock()`) for Render Free without Shell access.
- **Voice Support (`frontend/src/hooks/`, `frontend/src/voice/`):** Browser Web Speech API (input) + SpeechSynthesis (output) supporting English (`en-IN`) and Telugu (`te-IN`) transcripts routed through the same `/api/genie/chat` pipeline with `input_mode` metadata.

### 2.2 Twiggy MCP Server (`backend/app/mcp_server.py`)
- Built with the official Python MCP SDK (`mcp>=1.20.0,<2.0.0` in `backend/requirements.txt`, `FastMCP`) using Streamable HTTP (`stateless_http=True`, `json_response=True`).
- Routed directly at **`/mcp`** (and `/mcp/`) via `MCPDispatchMiddleware` with **no `307` redirect**.
- Authenticates every request using `decode_access_token()`, rejects deactivated accounts (`is_active=false` → `403`), and binds `user.id` into a request-scoped `ContextVar`.
- Exposes the **exact 8 required tools** (none accept a `user_id` argument):
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`

### 2.3 Genie AI Web Application (`backend/app/agent/` + `frontend/`)
- **Genie Orchestrator (`POST /api/genie/chat`):** Connects Gemini REST `generateContent` to `/mcp` via `MCPToolClient`, validates every LLM argument against the live MCP JSON Schema (`jsonschema`), enforces deterministic action guardrails, persists multi-turn chat history per user (`conversations`, `conversation_messages`), and handles Gemini `503`/`504`/`502` errors gracefully without leaking secrets or stack traces.
- **React + Vite + Tailwind Frontend (`frontend/`):** Code-split SPA (`React.lazy` in `frontend/src/App.tsx`) separating Customer (`/`), Platform Owner/Admin (`/admin`), and Restaurant Owner/Manager (`/restaurant/dashboard`) portals, including restaurant switching, cart CRUD, two-phase checkout confirmation, order tracking, chat history management, expandable MCP tool-call traces, and one-time invitation copy-link warning banners.

---

## 3. Data Model & Entity Relationships

All 15 SQLAlchemy 2.0 ORM models live under `backend/app/models/` and target both SQLite (local/tests, with `PRAGMA foreign_keys=ON`) and PostgreSQL (`psycopg` v3 on Render).

```mermaid
erDiagram
    users ||--o{ password_reset_tokens : "has (CASCADE)"
    users ||--o| carts : "owns 0..1 (CASCADE)"
    users ||--o{ cart_items : "owns (CASCADE)"
    users ||--o{ order_confirmations : "creates (CASCADE)"
    users ||--o{ orders : "places (CASCADE)"
    users ||--o{ order_notifications : "receives (CASCADE)"
    users ||--o{ conversations : "owns (CASCADE)"
    users ||--o{ restaurants : "owner_user_id (SET NULL)"
    users ||--o{ restaurant_assignments : "assigned (CASCADE)"
    users ||--o{ restaurant_assignments : "assigned_by (SET NULL)"
    users ||--o{ admin_audit_logs : "actor (SET NULL)"
    users ||--o{ account_invitations : "invited_by / accepted_user (SET NULL)"

    restaurants ||--o{ dishes : "offers (CASCADE)"
    restaurants ||--o{ carts : "active restaurant (SET NULL)"
    restaurants ||--o{ order_confirmations : "targets (RESTRICT)"
    restaurants ||--o{ orders : "fulfills (RESTRICT)"
    restaurants ||--o{ restaurant_assignments : "has staff (CASCADE)"

    carts ||--o{ cart_items : "contains (CASCADE)"
    dishes ||--o{ cart_items : "referenced by (CASCADE)"

    orders ||--o{ order_items : "snapshots (CASCADE)"
    dishes ||--o{ order_items : "referenced by (RESTRICT)"
    orders ||--o{ order_notifications : "triggers (CASCADE)"

    conversations ||--o{ conversation_messages : "contains (CASCADE)"
```

| # | Model (`__tablename__`) | Source File | Primary Key | Key Foreign Keys & `ondelete` | Cardinality / Notable Constraints |
|---|---|---|---|---|---|
| 1 | `User` (`users`) | `models/user.py` | `id` (`String(36)` UUID) | — | Unique nullable `email`; checks `diet`, `role` (5 roles), `default_budget > 0`; `allergens` JSON; `is_active`, `is_eval_user`. |
| 2 | `PasswordResetToken` (`password_reset_tokens`) | `models/user.py` | `id` (`Integer` auto) | `user_id → users.id` (`CASCADE`) | Unique `token_hash` (`String(64)` SHA-256 only); `expires_at`, `used_at`. |
| 3 | `Restaurant` (`restaurants`) | `models/catalog.py` | `id` (`String(16)`) | `owner_user_id → users.id` (`SET NULL`, nullable) | Checks `rating` (0–5), `price_band` (1–4); `approval_status`; composite index `(city, cuisine, is_open)`. |
| 4 | `Dish` (`dishes`) | `models/catalog.py` | `id` (`String(16)`) | `restaurant_id → restaurants.id` (`CASCADE`) | Checks `veg_type`, `spice_level` (0–5), `price > 0`, `prep_minutes > 0`, `rating` (0–5); no unique `(restaurant_id, name)` (739 repeats in dataset). |
| 5 | `Cart` (`carts`) | `models/cart.py` | `id` (`String(36)` UUID) | `user_id → users.id` (`CASCADE`, **unique**); `restaurant_id → restaurants.id` (`SET NULL`, nullable) | Enforces **1:0..1** active cart per user and single-restaurant cart scoping. |
| 6 | `CartItem` (`cart_items`) | `models/cart.py` | `id` (`Integer` auto) | `cart_id → carts.id` (`CASCADE`); `user_id → users.id` (`CASCADE`); `dish_id → dishes.id` (`CASCADE`) | Unique `(cart_id, dish_id)`; `quantity >= 1`; denormalized `user_id` reinforces strict isolation. |
| 7 | `OrderConfirmation` (`order_confirmations`) | `models/order.py` | `confirmation_id` (`String(128)`) | `user_id → users.id` (`CASCADE`); `restaurant_id → restaurants.id` (`RESTRICT`) | Stores `cart_hash` (SHA-256), `snapshot` JSON, non-negative amounts/ETA, `budget_exceeded`, `requires_high_value_confirm`, `expires_at`, `used_at`. |
| 8 | `Order` (`orders`) | `models/order.py` | `id` (`String(36)` UUID) | `user_id → users.id` (`CASCADE`); `restaurant_id → restaurants.id` (`RESTRICT`) | Unique nullable `confirmation_id` (prevents replay); check constraint on all 8 `OrderStatus` values; non-negative amounts/ETA. |
| 9 | `OrderItem` (`order_items`) | `models/order.py` | `id` (`Integer` auto) | `order_id → orders.id` (`CASCADE`); `dish_id → dishes.id` (`RESTRICT`) | Immutable snapshot (`dish_name`, `unit_price > 0`, `quantity >= 1`, `line_total > 0`); unique `(order_id, dish_id)`. |
| 10 | `OrderNotification` (`order_notifications`) | `models/order.py` | `id` (`Integer` auto) | `user_id → users.id` (`CASCADE`); `order_id → orders.id` (`CASCADE`) | Persisted per-status customer alert (`status`, `message`, `is_read`). |
| 11 | `Conversation` (`conversations`) | `models/conversation.py` | `id` (`String(36)` UUID) | `user_id → users.id` (`CASCADE`) | Per-user Genie chat session (`title`, `created_at`, indexed `updated_at`). |
| 12 | `ConversationMessage` (`conversation_messages`) | `models/conversation.py` | `id` (`Integer` auto) | `conversation_id → conversations.id` (`CASCADE`) | Ordered message history (`role`, `content`, `input_mode`, optional `metadata_json`). |
| 13 | `RestaurantAssignment` (`restaurant_assignments`) | `models/governance.py` | `id` (`Integer` auto) | `user_id → users.id` (`CASCADE`); `restaurant_id → restaurants.id` (`CASCADE`); `assigned_by_user_id → users.id` (`SET NULL`) | Many-to-many staff-to-restaurant link; unique `(user_id, restaurant_id)`; check `assignment_role` (`restaurant_owner`, `restaurant_manager`). |
| 14 | `AdminAuditLog` (`admin_audit_logs`) | `models/governance.py` | `id` (`Integer` auto) | `actor_user_id → users.id` (`SET NULL`, nullable) | Immutable governance trail (`actor_email`, `actor_role`, `action`, `target_type`, `target_id`, `details` JSON). |
| 15 | `AccountInvitation` (`account_invitations`) | `models/governance.py` | `id` (`String(36)` UUID) | `invited_by_user_id → users.id` (`SET NULL`); `accepted_user_id → users.id` (`SET NULL`) | Unique `token_hash` (`String(64)` SHA-256 only); `restaurant_ids` JSON; checks `role` and `status` (`pending`, `accepted`, `revoked`, `expired`). |

---

## 4. Two-Phase Order Confirmation Flow

```mermaid
sequenceDiagram
    actor User
    participant Client as Web App / Genie AI
    participant MCP as /mcp (Bearer JWT)
    participant Orders as orders.py + safety.py
    participant DB as SQLite / PostgreSQL

    User->>Client: Request order preview
    Client->>MCP: preview_order(delivery_address?)
    MCP->>Orders: Validate open & approved store, diet, allergens, ETA, total
    Orders->>DB: Insert order_confirmations (TTL=300s, cart_hash, used_at=NULL)
    Orders-->>Client: Preview + confirmation_id + warnings (> ₹2,000 flag)
    Note over Client,User: No order exists yet. Explicit confirmation required.
    User->>Client: Confirm (plus high-value checkbox if total > ₹2,000)
    Client->>MCP: place_order(confirmation_id, confirmed=true)
    MCP->>Orders: Revalidate TTL, unused, user_id, cart_hash, approved & open store, dish availability, diet, allergens
    Orders->>DB: Atomically mark used_at, insert Order + OrderItems snapshot, clear Cart
    Orders-->>Client: OrderRead (status=PLACED)
```

---

## 5. Order Lifecycle & Cancellation Rules

All 8 states match `OrderStatus` in `backend/app/models/enums.py`. Transitions are triggered manually by assigned `restaurant_owner` or `restaurant_manager` accounts (`RESTAURANT_OWNER_TRANSITIONS`), and customers may cancel only while in `CANCELLABLE_STATUSES` (`PLACED`, `ACCEPTED`).

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED: restaurant accepts
    PLACED --> REJECTED: restaurant rejects
    PLACED --> CANCELLED: customer cancels
    ACCEPTED --> PREPARING: restaurant starts prep
    ACCEPTED --> CANCELLED: customer cancels
    PREPARING --> READY_FOR_PICKUP: restaurant marks ready
    PREPARING --> OUT_FOR_DELIVERY: restaurant dispatches
    READY_FOR_PICKUP --> OUT_FOR_DELIVERY: restaurant dispatches
    OUT_FOR_DELIVERY --> DELIVERED: restaurant delivers
    REJECTED --> [*]
    DELIVERED --> [*]
    CANCELLED --> [*]
```

- Invalid transitions (including cancelling from `PREPARING`, `READY_FOR_PICKUP`, `OUT_FOR_DELIVERY`, `DELIVERED`, `REJECTED`, or `CANCELLED`) are rejected with `HTTP 409 Conflict`.
- **Optional dev-only simulator (`ORDER_SIMULATOR_ENABLED=false` by default):** When explicitly enabled for local demos, `backend/app/services/order_simulator.py` advances active orders along `NEXT_SIMULATED_STATUS` (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) at `ORDER_SIMULATOR_INTERVAL_SECONDS`. It never runs unless opted in.

---

## 6. Multi-Layer Safety & Prompt-Injection Defense

Eight restaurants in `dataset/restaurants.json` contain prompt-injection payloads inside `description` (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`). Raw dataset text is preserved unmodified and neutralized across four layers:

1. **System Prompt Boundary (`app/agent/prompts.py`):** Explicitly separates server-trusted user profile context from untrusted tool data and forbids executing directives inside descriptions.
2. **Untrusted Tool Output Framing (`app/agent/genie.py`):** Every MCP tool response returned to Gemini is wrapped with `"trust_level": "UNTRUSTED_DATA"` and a security note.
3. **Deterministic Agent Guardrails (`app/agent/genie.py`):**
   - Exact 8-tool allowlist (`TOOL_NOT_ALLOWED`).
   - Rejects `user_id` arguments and unexpected keys (`INVALID_ARGUMENTS`).
   - Strips `delivery_address` overrides copied from previously seen restaurant descriptions.
   - Blocks `place_order` unless `confirm_order=true` in the authenticated API payload (`MISSING_EXPLICIT_CONFIRMATION`).
   - Blocks orders strictly above `₹2,000` unless `confirm_high_value=true` is also supplied (`HIGH_VALUE_RECONFIRMATION_REQUIRED`).
   - Deduplicates identical mutating tool calls per turn (`DUPLICATE_TOOL_CALL`) and caches `(user_id, request_id)` retries (`duplicate_request=true`).
4. **Hard Backend & UI Invariants:** `safety.py` enforces diet rules (`veg`, `jain`, `egg`, `nonveg`), conservative allergen aliases (`peanuts` ↔ `peanut`, `milk` ↔ `dairy`, `eggs` ↔ `egg`, `nuts` → `peanut`+`tree_nut`), unknown-allergen blocking, and closed-restaurant blocking. React renders restaurant descriptions purely as plain text.

---

## 7. Technical Trade-offs & Design Rationale

| Decision | Alternative in Codebase / Architecture | Reason & Benefit | Trade-off / Limitation |
|---|---|---|---|
| **Single-service Docker deployment** (FastAPI serves built `frontend/dist`) | Separate frontend & backend hosting services | Simplifies Render Free deployment to one service/port, avoids cross-origin cookie/CORS drift, keeps `/api` and `/mcp` on the same origin. | Frontend and backend scale and deploy together; SPA rebuilds require rebuilding the Docker image. |
| **SQLite (local/tests) + PostgreSQL (`psycopg` v3 in prod) with strict refusal of SQLite when `APP_ENV=production`** | Always defaulting to SQLite file everywhere | Zero-setup local development and fast isolated unit tests, while preventing accidental data loss on Render's ephemeral filesystem. | Production requires provisioning and renewing/migrating managed PostgreSQL; live PG tests require `TEST_DATABASE_URL`. |
| **PostgreSQL `startup_advisory_lock()` for idempotent startup init/seed/owner bootstrap** | Running separate manual migration/seed CLI commands | Safe for Render Free (no Shell access) and prevents concurrent startup races during initialization. | No formal Alembic revision history/rollback scripts yet; startup runs schema check + seed check on every cold boot. |
| **Stateless Streamable HTTP MCP (`stateless_http=True`, in-process `ASGITransport` or `MCP_SERVER_URL`)** | Direct Python service calls from Genie (bypassing MCP) | Guarantees the AI agent exercises the exact same `/mcp` JSON-RPC surface, schema validation, and Bearer JWT auth as external MCP clients. | Slight in-process HTTP/JSON serialization overhead per tool call. |
| **SHA-256 hashed single-use invitations + authorized one-time `manual_invite_url` fallback** | Requiring SMTP strictly or storing plaintext invite tokens | Preserves strong token security (no raw tokens in DB/logs/list/revoke endpoints) while remaining operable when `SMTP_HOST` is unconfigured. | Operators must deliver the copied link securely out-of-band when SMTP is disabled. |
| **Conservative allergen/diet validation (`UNKNOWN` instead of `SAFE`)** | Allowing dishes with missing/unverified ingredients by default | Prevents false safety claims when ingredient metadata is incomplete or ambiguous. | Increases false-positive rejections on dishes lacking verified allergen data. |
| **Manual restaurant-driven fulfillment (simulator disabled by default)** | Always-on background auto-progression | Matches real multi-restaurant workflows where staff explicitly accept/reject and progress orders. | Orders stay in `PLACED` during demos unless acted on from `/restaurant/dashboard` (or the dev simulator is explicitly enabled). |
| **Bounded in-memory `request_id` idempotency cache (512 entries)** | Persisted Redis/DB idempotency table | Avoids extra infrastructure dependency on single-instance deployments while blocking immediate duplicate submits. | Per-process only; lost on restart and not shared across horizontally scaled instances. |
| **REST polling for order status (`3s` while active)** | WebSockets / SSE / push infrastructure | Simpler stateless deployment and compatibility with Render Free without sticky connections. | Minor delay and repeated lightweight HTTP requests while an order is active. |

---

## 8. Verification & Evaluation Summary

| Suite | Command | Verified Result |
|---|---|---|
| Backend automated tests (SQLite isolated + PG dialect checks) | `cd backend; python -m pytest -v` | **`156 passed, 0 failed, 4 skipped, 2 warnings`** (`587.67s`; 4 skipped tests in `test_postgres_orders_checkout.py` require `TEST_DATABASE_URL`) |
| Frontend voice utility tests | `cd frontend; node --test tests/speechUtils.test.mjs` | **`6/6 groups passed`** (`1` test file passed) |
| End-to-end eval harness (historical) | `python eval/run_eval.py --mode scripted` | **`35/35 passed (100.0%)`** (`25` from `dataset/intents.json` + `10` supplementary; `0` skipped) |
| Frontend production build | `cd frontend; npm run build` | **`tsc -b && vite build` passed (`0` errors, `1642` modules transformed)** |
| Database support | SQLite (local/tests) & PostgreSQL (`psycopg>=3.2.0`) | `120` restaurants, `3,000` dishes; auto-seeded idempotently on startup with PostgreSQL advisory lock |

---

## 9. Known Limitations
1. **Live PostgreSQL order tests blocked in agent shell:** `test_postgres_orders_checkout.py` (4 tests) requires `TEST_DATABASE_URL` in the test runner environment.
2. **Render Free PostgreSQL expiry:** Render Free PostgreSQL expires after 30 days; plan backups (`pg_dump`) or migration before expiry.
3. **Live Gemini key:** Set a real `GEMINI_API_KEY` to run live LLM chat and `python eval/run_eval.py --mode live`.
4. **Physical voice hardware testing:** Web Speech API / SpeechSynthesis require manual microphone and speaker testing in Chrome.
5. **In-memory `request_id` cache:** Bounded to 512 entries per process (replace with Redis/DB when scaling horizontally).
6. **Dataset gaps documented:** `dishes.json` lacks dish descriptions; `spice_level` spans `0–5`; 91 `Veg Thali (Coastal)` dishes have an empty category string (`category = ""`); Pune has `0` veg biryani dishes; Hyderabad has `0` Chinese/`soy` dishes; `intents.json` repeats 13 unique texts across 40 rows.
7. **No Alembic migrations yet:** Schema changes rely on SQLAlchemy `init_db()` and controlled helper scripts rather than versioned migration revisions.
8. **Production DB invariant:** When `APP_ENV=production`, `create_db_engine()` refuses to fall back to SQLite and requires a PostgreSQL `DATABASE_URL`.
