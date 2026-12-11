# Oracle Database Manager Web

A React/Vite and FastAPI workspace for inspecting Oracle Database through native SQL. Batch 1 implements real Oracle authentication, isolated server-side sessions, and a read-only table explorer. Production code has no sample-data fallback.

**Status:** implemented and locally tested. Live Oracle acceptance and browser visual inspection are pending. Nothing has been deployed to Azure. See [the project plan](docs/PROJECT_PLAN.md).

## Run locally on Windows

Prerequisites: Python 3.11+, Node.js 24 (tested), npm, and an authorized Oracle account. Keep the existing SSH tunnel open. No Oracle Client installation is needed: the asynchronous driver uses [Thin mode](https://python-oracledb.readthedocs.io/en/stable/user_guide/asyncio.html).

If the tunnel is not already running, use your existing SSH configuration in a separate terminal. Replace the example destination with your approved SSH alias or user/host:

```powershell
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:11521:127.0.0.1:1521 YOUR_SSH_ALIAS
```

This forwards only a local port and does not change the Oracle container. Do not start a duplicate tunnel if port 11521 is already occupied.

Backend, from the repository root:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers
```

Copy `.env.example` only on first setup; preserve an existing `.env`. The defaults are `ORACLE_HOST=127.0.0.1`, `ORACLE_PORT=11521`, and `ORACLE_SERVICE=FREEPDB1`. Enter the Oracle password in the application, never in `.env`. `requirements.txt` contains runtime dependencies; `requirements-dev.txt` adds tests and lint. Both are pinned; `.in` files record direct dependency ranges.

Frontend, in another terminal from the repository root:

```powershell
cd frontend
npm ci
npm run dev
```

Open **http://127.0.0.1:5173**. Vite proxies `/api` to localhost port 8000. Use the same hostname throughout a session. No CORS configuration or browser-side database target is needed. Stop each local server with Ctrl+C. Restarting the backend ends all web sessions.

## Use the explorer

1. Enter the Oracle username and password. Connect verifies the authenticated session through `SYS_CONTEXT`, then issues an HttpOnly cookie.
2. Select a table from your schema. Filter names locally, refresh the list, or refresh the selected table's structure and records.
3. Inspect position, type, nullability, character/byte length, precision, and scale. The full column structure comes from `USER_TAB_COLUMNS`.
4. Preview up to 200 unordered rows. Oracle applies `ROWNUM <= :row_limit` with a bound value of 201; the extra row only detects additional records.
5. Log out to invalidate the cookie session and close its Oracle connection.

Numbers are returned as text using decimal fetching, avoiding JavaScript precision loss. Dates and timestamps use explicit ISO-style formats; timestamp fractions retain nine digits, and local time zone timestamps use UTC. NULL has a separate display. RAW values use hexadecimal text. Character values and CLOB/NCLOB prefixes are bounded in SQL; previews display at most **500 characters per cell** and mark truncation. To bound memory, previews include the **first 64 columns**, with an explicit omitted-column notice; structure still lists all columns. Unsupported types (including LONG, BLOB/BFILE, native JSON, VECTOR, and user-defined objects) are labeled `preview unavailable`, including when their underlying value might be NULL. Their contents are never materialized or replaced with invented values.

The explorer does not execute user-supplied SQL or perform DML/DDL. It uses your Oracle privileges, without SYSDBA or proxy authentication. A dropped or changed table produces an explicit refresh error. Dictionary views are used, not undocumented SYS base tables; instructor acceptance of the term “system tables” remains a clarification.

## Configuration and security

Configuration is loaded from `backend/.env`; actual environment variables take precedence. Public `/api/config` exposes only the database label and configured service, not the host, port, or credentials.

| Setting | Default | Purpose |
|---|---|---|
| `ORACLE_HOST`, `ORACLE_PORT`, `ORACLE_SERVICE` | `127.0.0.1`, `11521`, `FREEPDB1` | One server-approved Oracle destination |
| `DATABASE_LABEL` | `Oracle Database Free` | Login display label |
| `APP_ENV` | `development` | Production mode requires HTTPS settings |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Exact origins allowed for POST requests; no trailing slash |
| `COOKIE_SECURE` | `false` | Must be `true` under production HTTPS |
| `SESSION_IDLE_SECONDS` | `1800` | Idle expiration, checked on requests and by the sweeper |
| `SESSION_MAX_SECONDS` | `28800` | Absolute session lifetime and cookie maximum age |
| `SESSION_SWEEP_SECONDS` | `30` | Expired connection cleanup interval |
| `MAX_SESSIONS` | `5` | Maximum active plus pending Oracle sessions |
| `MAX_LOGIN_CONCURRENCY` | `2` | Maximum simultaneous connection attempts |
| `LOGIN_ATTEMPTS`, `LOGIN_GLOBAL_ATTEMPTS` | `8`, `40` | Per-client and global attempts per sliding window |
| `LOGIN_WINDOW_SECONDS` | `300` | Login rate-limit window |
| `CONNECT_TIMEOUT_SECONDS` | `10` | Connection plus identity-check deadline |
| `QUERY_TIMEOUT_SECONDS` | `15` | Database operation and session-lock wait limit |

Each web session owns one Oracle connection and an async lock. Oracle passwords are used only for connection establishment and are not retained by the session store. The application does not write them to disk, URLs, logs, or browser storage. Cookies contain only a random session ID, use `HttpOnly` and `SameSite=Strict`, and use the `__Host-` prefix when secure. CSRF protection requires an exact allowed Origin and JSON for POST, plus a session-bound `X-CSRF-Token` on logout. The token is held in React memory. Protected responses are not cached. Browser requests are aborted on table switches/logout, and late responses cannot populate another selection/session.

Oracle cursors are closed after operations. Connections close on logout, expiration, fatal database failures, timeouts, and application shutdown. Query results are discarded if logout or expiry occurred while a request was running. Invalid credentials, insufficient privileges, unavailable tables, network errors, and timeouts have distinct sanitized responses. Logs contain only error codes/types, never raw Oracle messages or SQL. Login request bodies are limited to 8 KiB.

**Single worker only:** sessions and rate limits are in process memory. Multiple workers or replicas would not share sessions. Backend restart requires reconnecting. Keep `--no-proxy-headers` locally; do not trust arbitrary `X-Forwarded-For`. With the current production approach, the per-client limiter would see Nginx as one client unless trusted proxy handling is explicitly configured in Batch 4. The global limiter still applies.

## API

| Method and path | Access | Behavior |
|---|---|---|
| `GET /api/health` | Public | API status; Oracle is explicitly `not_checked` |
| `GET /api/config` | Public | Non-secret service information |
| `POST /api/auth/login` | Allowed Origin + JSON | Real Oracle credentials, identity verification, session cookie |
| `GET /api/auth/me` | Session | Ping Oracle; return verified identity and CSRF token |
| `POST /api/auth/logout` | Allowed Origin + JSON + CSRF for active session | Invalidate session and release connection |
| `GET /api/tables` | Session | Tables from `USER_TABLES` |
| `GET /api/tables/detail?name=...` | Session | Column metadata and bounded data preview |

Errors have the shape `{"error":{"code":"...","message":"..."}}`. Table requests also send `X-Session-Token` using the in-memory CSRF token: an old tab cannot accidentally load a different user's tables after the shared cookie changes. A mismatch clears the workspace and requires a connection check. Dictionary lookups bind names as values. Preview identifiers are quoted only after Oracle confirms the table and supplies its column names; the owner comes from verified session identity.

## Verification

From `backend`:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pytest -q
```

From `frontend`:

```powershell
npm run lint
npm test
npm run build
```

The implementation check passed **66 backend tests** (one live test skipped) and **16 frontend tests**, plus Ruff, ESLint, and the production build. Starlette currently emits a test-only deprecation warning for its supported `httpx` compatibility path. The backend tests cover authorization, Origin/CSRF, sanitized errors, identity verification, cookie flags, session isolation, logout races, expiration, connection cleanup, rate/capacity limits, metadata, safe identifiers, type serialization, and SQL/fetch row limits. Frontend tests exercise the actual API client with isolated fetch mocks: login, session restoration, selection, refresh, loading/empty/error states, safe rendering, late responses, and logout. Mocks exist only in test files.

The optional live test is **read-only** and uses an existing dedicated test table. To run it without placing a password in command history, use this in the backend terminal:

```powershell
$env:ORACLE_LIVE_TESTS = '1'
$env:ORACLE_TEST_USERNAME = Read-Host 'Oracle test username'
$env:ORACLE_TEST_TABLE = Read-Host 'Existing test table name (exact case)'
$oracleTestSecret = Read-Host 'Oracle test password' -AsSecureString
$env:ORACLE_TEST_PASSWORD = [System.Net.NetworkCredential]::new('', $oracleTestSecret).Password
try {
    .\.venv\Scripts\python.exe -m pytest -q -m live
} finally {
    Remove-Item Env:ORACLE_TEST_PASSWORD, Env:ORACLE_TEST_USERNAME, Env:ORACLE_TEST_TABLE, Env:ORACLE_LIVE_TESTS
    $oracleTestSecret.Dispose()
}
```

Live verification is not part of a successful mock test run. During implementation the local SSH endpoint was unavailable; no Oracle credentials were attempted. Manually verify correct/incorrect login, displayed identity, tables against Oracle, a table with over 200 rows, an empty table, quoted names, refresh after a table change, expiration, logout/reconnect, and desktop/mobile layout. No connected browser was available to the implementation tools, so visual verification remains pending.

## Deployment readiness review — no deployment performed

- The dependency lock successfully downloaded binary wheels for CPython 3.12 on Linux ARM64, including `oracledb`, `cryptography`, and `pydantic-core`. This confirms package availability, not a tested VPS installation. [Oracle installation documentation](https://python-oracledb.readthedocs.io/en/stable/user_guide/installation.html) describes Thin mode and supported platforms.
- Build the frontend locally using `npm run build`; later Nginx will serve `frontend/dist` and proxy `/api` to one Uvicorn worker on `127.0.0.1:8000`, supervised by systemd. No persistent Node process is needed in production.
- The VPS has a reported 950 MiB RAM and heavy Oracle swapping. Bounded previews, low connection limits, and one worker reduce pressure; current VPS free memory, CPU, and swap under representative usage **have not been measured**. Those measurements are a deployment prerequisite, not evidence from local tests.
- The eventual backend target is `127.0.0.1:1521/FREEPDB1`; that internal connection remains unverified here. Preserve `oracle-bd2` and its data.
- A domain, valid TLS certificate, approved Nginx/systemd configuration, production HTTPS origin, secure cookies, and approved network settings are still prerequisites. No services, DNS, Azure rules, firewall, certificates, or Oracle container settings were changed.

SQL execution, object creation/modification, DDL export, other object categories, and multiple profiles belong to later batches and are not exposed as placeholder controls.
