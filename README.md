# Oracle Database Manager Web

A React/Vite and FastAPI workspace for inspecting Oracle Database through native SQL. Batch 1 implements real Oracle authentication, isolated server-side sessions, and a read-only table explorer. Production code has no sample-data fallback.

**Status:** Batch 1 authentication and table exploration are implemented and verified against real Oracle, including the React login/refresh/logout flow through Vite's proxy in a DOM integration test. Browser visual inspection remains pending. Nothing has been deployed to Azure. See [the project plan](docs/PROJECT_PLAN.md).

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
.\.venv\Scripts\python.exe -m app
```

Copy `.env.example` only on first setup; preserve an existing `.env`. The defaults are `ORACLE_HOST=127.0.0.1`, `ORACLE_PORT=11521`, and `ORACLE_SERVICE=FREEPDB1`. Enter the Oracle password in the application, never in `.env`. `requirements.txt` contains runtime dependencies; `requirements-dev.txt` adds tests and lint. Both are pinned; `.in` files record direct dependency ranges. The `python -m app` entry point selects the compatible Windows Python 3.11 event loop before Uvicorn starts. For custom Uvicorn options, explicitly include `--loop app.runtime:create_event_loop`; the old default command is rejected on the affected runtime instead of allowing a misleading login timeout.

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

Configuration is loaded from `backend/.env`; actual environment variables take precedence. Restart the backend after changing configuration, then reload the browser. Public `/api/config` exposes the database label, configured service, and derived browser request budgets, not the host, port, or credentials.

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
| `CONNECT_TIMEOUT_SECONDS` | `10` | Oracle connection establishment deadline |
| `QUERY_TIMEOUT_SECONDS` | `15` | Separate session-initialization deadline; database operation and session-lock wait limit |
| `AUTH_DIAGNOSTICS` | `false` | Safe stage timings in the backend console; no credentials or session tokens |

Each web session owns one Oracle connection and an async lock. Oracle passwords are used only for connection establishment and are not retained by the session store. The application does not write them to disk, URLs, logs, or browser storage. Cookies contain only a random session ID, use `HttpOnly` and `SameSite=Strict`, and use the `__Host-` prefix when secure. CSRF protection requires an exact allowed Origin and JSON for POST, plus a session-bound `X-CSRF-Token` on logout. The token is held in React memory. Protected responses are not cached. Browser requests are aborted on table switches/logout, and late responses cannot populate another selection/session.

Oracle cursors are closed after operations. Connections close on logout, expiration, fatal database failures, timeouts, and application shutdown. Query results are discarded if logout or expiry occurred while a request was running. Invalid credentials, insufficient privileges, unavailable tables, network errors, and timeouts have distinct sanitized responses. Logs contain only error codes/types, never raw Oracle messages or SQL. Login request bodies are limited to 8 KiB.

**Single worker only:** sessions and rate limits are in process memory. Multiple workers or replicas would not share sessions. Backend restart requires reconnecting. Keep `--no-proxy-headers` locally; do not trust arbitrary `X-Forwarded-For`. With the current production approach, the per-client limiter would see Nginx as one client unless trusted proxy handling is explicitly configured in Batch 4. The global limiter still applies.

## Diagnose authentication timeouts

The reproduced root cause on Windows / Python 3.11.3 / python-oracledb 26.2.0 was `ProactorEventLoop` delivering a `bytearray` to the Oracle Thin protocol, which expects `bytes`. Its receive callback raised `TypeError: Expected bytes, got bytearray`, leaving connection establishment waiting until timeout. Synchronous authentication succeeded with the same target and credentials. Selecting `SelectorEventLoop` before server startup fixed the real async and HTTP login. This matches the [upstream Windows asyncio issue](https://github.com/oracle/python-oracledb/issues/557). `app.runtime.create_event_loop` applies the compatibility selection only to Windows Python below 3.12; other runtimes keep their default loop.

The connection and session initialization have independent deadlines. Browser budgets come from `/api/config` and include connection, query/lock waits, cleanup, and a small HTTP margin; a fixed 25-second browser timer must not cut off a configured 30-second backend operation. The response distinguishes `connect_timeout`, `initialization_timeout`, and a browser-side `request_timeout`.

To compare the working synchronous driver with the asynchronous driver and application login, run from `backend`:

```powershell
.\.venv\Scripts\python.exe -m app.diagnose_auth
```

Enter credentials only at its hidden prompts. The command runs each comparison in a fresh process, changes only that connection's time zone, reads session identity, and closes it. It prints stage timings and error codes, never credentials, Oracle identity values, SQL, or tokens. It stops on the first failed probe to avoid repeating invalid credentials. A process watchdog also detects a blocked event loop. Share the complete printed diagnostic output, not credentials or packet traces.

For the actual HTTP login, stop the old local backend with Ctrl+C and restart it from `backend`:

```powershell
$env:AUTH_DIAGNOSTICS = 'true'
.\.venv\Scripts\python.exe -m app
```

Reload the browser and try one login. Share the `auth_runtime` startup line and all `auth attempt=...` lines for that attempt, plus the login request's HTTP status and error `code`/`message` from the browser Network panel. Do not share the request payload, cookies, or request headers. A diagnostic attempt ID is generated independently of session IDs and cannot authenticate a request. Disable diagnostics afterwards by removing `Env:AUTH_DIAGNOSTICS` and restarting.

Interpret the last stage: `oracle_connect` identifies driver connection establishment; `session_initialize` is session-only SQL; `identity_execute`/`identity_fetch` identify the verification query; `expired_session_cleanup`/`previous_session_cleanup` identify cleanup waits. `session_register` and `login_response` show that login completed in the backend. If all probes pass but the browser fails, use the HTTP trace to check the running process and response path. An already running backend does not pick up Python or `.env` edits without a restart.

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

The timeout-fix check passed **81 backend tests** (one live test skipped in the default run) and **17 frontend unit tests**, plus Ruff, ESLint, and the production build. Separately, the opted-in backend Oracle test and the opted-in React/HTTP integration test both passed against the real database. Starlette currently emits a test-only deprecation warning for its supported `httpx` compatibility path. Backend regressions cover event-loop selection, real socket callback types, startup configuration, independent deadlines, configuration precedence, safe timing logs, authorization, sessions, metadata, identifiers, and preview bounds. Frontend unit tests use isolated fetch mocks; the live React test uses the real API and a test-only cookie transport for jsdom. Production code never uses these test adapters.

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

Live verification is separate from a successful mock test run. The authentication follow-up reproduced the original failure, verified synchronous and corrected asynchronous authentication, verified the session service, and passed a read-only Oracle metadata/preview test. The React live test clicked the existing login, table selection, table refresh, list refresh, and logout controls against the running Vite/FastAPI/Oracle stack; protected access was rejected after logout. No database objects were changed. Native-browser visual verification, mobile layout, and additional live edge cases (empty/large tables, quoted names, expiration, and concurrent object changes) remain manual checks.

To repeat the React live test, keep both servers and the tunnel running, set the same temporary `ORACLE_LIVE_TESTS`, `ORACLE_TEST_USERNAME`, and `ORACLE_TEST_PASSWORD` variables shown above in the frontend terminal, then run `npm test -- src/test/live-oracle.test.jsx`. Remove those variables afterwards. The test selects the first owned table and expects at least one table; it performs no DML or object changes and does not print live rows.

## Deployment readiness review — no deployment performed

- The dependency lock successfully downloaded binary wheels for CPython 3.12 on Linux ARM64, including `oracledb`, `cryptography`, and `pydantic-core`. This confirms package availability, not a tested VPS installation. [Oracle installation documentation](https://python-oracledb.readthedocs.io/en/stable/user_guide/installation.html) describes Thin mode and supported platforms.
- Build the frontend locally using `npm run build`; later Nginx will serve `frontend/dist` and proxy `/api` to one Uvicorn worker on `127.0.0.1:8000`, supervised by systemd. No persistent Node process is needed in production.
- The VPS has a reported 950 MiB RAM and heavy Oracle swapping. Bounded previews, low connection limits, and one worker reduce pressure; current VPS free memory, CPU, and swap under representative usage **have not been measured**. Those measurements are a deployment prerequisite, not evidence from local tests.
- The eventual backend target is `127.0.0.1:1521/FREEPDB1`; that internal connection remains unverified here. Preserve `oracle-bd2` and its data.
- A domain, valid TLS certificate, approved Nginx/systemd configuration, production HTTPS origin, secure cookies, and approved network settings are still prerequisites. No services, DNS, Azure rules, firewall, certificates, or Oracle container settings were changed.

SQL execution, object creation/modification, DDL export, other object categories, and multiple profiles belong to later batches and are not exposed as placeholder controls.
