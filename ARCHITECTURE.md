# Twiggy Genie — System Architecture (`ARCHITECTURE.md`)

> Full-stack AI food ordering platform designed for strict per-user isolation, deterministic backend safety, official MCP interoperability, and resistance to prompt injection.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    U["User / Browser<br/>React + Vite + Tailwind<br/>(:5173)"] -->|"REST + Bearer JWT<br/>(/api/*)"| API["FastAPI Commerce API<br/>(:8000)"]
    EXT["External MCP Client / Grader"] -->|"Streamable HTTP + Bearer JWT<br/>(/mcp)"| MCP
    API -->|"In-process ASGITransport<br/>or remote MCP_SERVER_URL"| GENIE["Genie AI Agent<br/>(Gemini function calling)"]
    GENIE -->|"Gemini REST API"| GEM["Gemini<br/>generateContent"]
    GENIE -->|"JSON-RPC 2.0 + User Bearer JWT"| MCP["Official Python MCP Server<br/>(FastMCP, exact 8 tools)"]
    API --> SVC["Commerce & Safety Services<br/>catalog / eta / safety / cart / orders"]
    MCP --> SVC
    SIM["Optional Order Simulator<br/>(disabled by default; dev-only)"] --> DB
    SVC --> DB[("SQLite (local) / PostgreSQL (Render)<br/>SQLAlchemy 2.0 + psycopg v3")]
```

### Core Architectural Principle
**Single source of truth:** All business logic, dietary rules, allergen blocking, pricing, ETA calculation, ownership checks, and confirmation-token verification live inside `backend/app/services/`. Both the REST API (`/api/*`) and the MCP server (`/mcp`) delegate directly to those services. Neither the frontend, nor MCP handlers, nor the LLM ever make authoritative safety or pricing decisions.

---

## 2. Three Primary Subsystems

### 2.1 Twiggy Commerce API (`backend/app/routers/`)
- **Auth & Profiles:** `bcrypt` password hashing (`rounds=12`), `HS256` JWTs with strict production secret fail-safe, `extra="forbid"` on profile updates, and the mandatory `POST /api/eval/token` endpoint that creates a fresh isolated user per request.
- **Catalog & Menu:** Serves the unmodified supplied dataset (`120` restaurants, `3,000` dishes; `description: null` on dishes because `dataset/dishes.json` has no dish descriptions). Free-text city support handles unlisted cities (e.g., `Kakinada`) cleanly with empty results.
- **ETA & Fee Engine:** Great-circle Haversine distance + configurable travel speed (`25 km/h`) + `prep_minutes`. When delivery coordinates are absent, returns `eta_available: false` and `eta_minutes: null` instead of fabricating values.
- **Cart & Orders:** One isolated cart per user, single-restaurant enforcement, two-phase checkout (`order_confirmations` with TTL + SHA-256 `cart_hash`), immutable `order_items` price snapshots, and owner-scoped tracking/cancellation.
- **Manual Restaurant Fulfillment & Optional Simulator:** Orders start in `PLACED` and are accepted/rejected/progressed (`PLACED → ACCEPTED → PREPARING → READY_FOR_PICKUP → OUT_FOR_DELIVERY → DELIVERED`) exclusively by assigned `restaurant_owner` or `restaurant_manager` accounts via `/api/restaurant/orders/{order_id}/status`. The development-only simulator is **disabled by default** (`ORDER_SIMULATOR_ENABLED=false`, `ORDER_SIMULATOR_INTERVAL_SECONDS=15.0`).
- **5-Role RBAC & Invitations:** Supports `owner`, `admin`, `restaurant_owner`, `restaurant_manager`, and `customer` roles with live DB role enforcement, SHA-256-hashed single-use invitations, password reset tokens, audit logs (`admin_audit_logs`), and opt-in `INIT_OWNER_ON_STARTUP=true` initial OWNER bootstrap for Render Free without Shell access.
- **Voice Support:** Browser Web Speech API (input) + SpeechSynthesis (output) supporting English (`en-IN`) and Telugu (`te-IN`) transcripts routed through the same `/api/genie/chat` safety pipeline.

### 2.2 Twiggy MCP Server (`backend/app/mcp_server.py`)
- Built with the official Python MCP SDK (`mcp 1.29.0`, `FastMCP`) using Streamable HTTP (`stateless_http=True`, `json_response=True`).
- Routed directly at **`/mcp`** (and `/mcp/`) via `MCPDispatchMiddleware` with **no `307` redirect**.
- Authenticates every request using the existing `decode_access_token()` helper, rejects deactivated accounts (`is_active=false` → `403`), and binds `user.id` into a request-scoped `ContextVar`.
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
- **Genie Orchestrator (`POST /api/genie/chat`):** Connects Gemini REST `generateContent` to the live `/mcp` server via `MCPToolClient`, validates every LLM argument against the live MCP JSON Schema (`jsonschema`), enforces deterministic action guardrails, and handles Gemini `503`/`504`/`502` errors gracefully without leaking secrets or stack traces.
- **React + Vite + Tailwind Frontend (`frontend/`):** Responsive SPA covering login/eval session launcher, signup, dietary profile management, restaurant/menu discovery with real filters, cart CRUD, two-phase checkout modal (with explicit & `> ₹2,000` checkboxes), polled live order timeline (`3s` while active), and Genie AI chat with expandable MCP tool-call traces.

---

## 3. Two-Phase Order Confirmation Flow

```mermaid
sequenceDiagram
    actor User
    participant Client as Web App / Genie AI
    participant MCP as /mcp (Bearer JWT)
    participant Orders as orders.py + safety.py
    participant DB as SQLite

    User->>Client: Request order preview
    Client->>MCP: preview_order(delivery_address?)
    MCP->>Orders: Validate open store, diet, allergens, ETA, total
    Orders->>DB: Insert order_confirmations (TTL=300s, cart_hash, used_at=NULL)
    Orders-->>Client: Preview + confirmation_id + warnings (> ₹2,000 flag)
    Note over Client,User: No order exists yet. Explicit confirmation required.
    User->>Client: Confirm (plus high-value checkbox if total > ₹2,000)
    Client->>MCP: place_order(confirmation_id, confirmed=true)
    MCP->>Orders: Revalidate TTL, unused, user_id, cart_hash, open store, diet, allergens
    Orders->>DB: Atomically mark used_at, insert Order + OrderItems snapshot, clear Cart
    Orders-->>Client: OrderRead (status=PLACED)
```

---

## 4. Order Lifecycle & Cancellation Rules

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED: simulator tick
    ACCEPTED --> PREPARING: simulator tick
    PREPARING --> OUT_FOR_DELIVERY: simulator tick
    OUT_FOR_DELIVERY --> DELIVERED: simulator tick
    PLACED --> CANCELLED: owner cancels
    ACCEPTED --> CANCELLED: owner cancels
    DELIVERED --> [*]
    CANCELLED --> [*]
```

Invalid transitions (including cancelling from `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, or `CANCELLED`) are rejected with `HTTP 409 Conflict`.

---

## 5. Multi-Layer Safety & Prompt-Injection Defense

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

## 6. Verification & Evaluation Summary

| Suite | Command | Verified Result |
|---|---|---|
| Backend automated tests (SQLite isolated + PG dialect checks) | `cd backend && python -m pytest -v` | **`153 passed, 0 failed, 4 skipped, 2 warnings`** (`481.58s`; 4 skipped tests in `test_postgres_orders_checkout.py` require `TEST_DATABASE_URL`) |
| Frontend voice utility tests | `cd frontend && node --test tests/speechUtils.test.mjs` | **`6/6 groups passed`** (`1` test file passed) |
| End-to-end eval harness (Module 6, historical) | `python eval/run_eval.py --mode scripted` | **`35/35 passed (100.0%)`** (`25` from `dataset/intents.json` + `10` supplementary; `0` skipped) |
| Frontend production build | `cd frontend && npm run build` | **`tsc -b && vite build` passed (`0` errors, `24.51s`)** |
| Database support | SQLite (local/tests) & PostgreSQL (`psycopg>=3.2.0`) | `120` restaurants, `3,000` dishes; auto-seeded idempotently on startup with PostgreSQL advisory lock |

---

## 7. Known Limitations
1. **Live PostgreSQL order tests blocked in agent shell:** `test_postgres_orders_checkout.py` (4 tests) requires `TEST_DATABASE_URL` in the test runner environment.
2. **Render Free PostgreSQL expiry:** Render Free PostgreSQL expires after 30 days; plan backups (`pg_dump`) or migration before expiry.
3. **Live Gemini key:** Set a real `GEMINI_API_KEY` to run live LLM chat and `python eval/run_eval.py --mode live`.
4. **Physical voice hardware testing:** Web Speech API / SpeechSynthesis require manual microphone and speaker testing in Chrome.
5. **In-memory `request_id` cache:** Bounded to 512 entries per process (swap for Redis/DB when scaling horizontally).
6. **Dataset gaps documented:** `dishes.json` lacks dish descriptions; `spice_level` spans `0–5`; Pune has `0` veg biryani dishes; Hyderabad has `0` Chinese/`soy` dishes; `intents.json` repeats 13 unique texts across 40 rows.
7. **Production DB invariant:** When `APP_ENV=production`, `create_db_engine()` refuses to fall back to SQLite and requires a PostgreSQL `DATABASE_URL`.
