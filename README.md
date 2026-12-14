# Oracle Database Manager Web

A React/Vite and FastAPI workspace for inspecting and administering Oracle Database through native SQL. Batch 1 provides real authentication, isolated sessions, and a table explorer. Batch 2 adds SQL scripts and transactions, visual table/view creation, and dictionary-based DDL generation, editing and export. Batch 3 adds the remaining object categories, private profiles for operator-approved destinations, SQL highlighting, query CSV export, and visual column reordering. Production code has no sample-data fallback.

**Status:** The application is deployed at **https://20.114.41.39** with a trusted Let's Encrypt IP certificate and verified automatic-renewal configuration. The operator successfully ran public HTTPS Oracle login, read-only browsing/SELECT, secure-cookie and logout verification. Batch 4 final acceptance remains in progress: native-browser checks, authenticated workload measurements and remaining UI/profile/export checks are tracked in [the public deployment report](deploy/PUBLIC_DEPLOYMENT.md) and [the project plan](docs/PROJECT_PLAN.md).

The pre-Batch-4 functional pass on `possible-batch-3-upgrades` adds conservative PL/SQL/index DDL exports, protected server-side record paging/filtering, and usability fixes for SQL overlays, dialogs, wide results and export feedback. CSV notices clear when query results change. No dependency or infrastructure changes are required.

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

1. Select an approved connection and enter the Oracle username and password. Connect verifies the authenticated session through `SYS_CONTEXT`, then issues an HttpOnly cookie.
2. Select a table from your schema. Filter names locally, refresh the list, or refresh the selected table's structure and records.
3. Inspect position, type, nullability, character/byte length, precision, and scale. The full column structure comes from `USER_TAB_COLUMNS`.
4. Browse 50, 100 or 200 rows per page. Oracle applies a deterministic order and bound `OFFSET`/`FETCH NEXT`; at most 201 rows are fetched to detect a following page. Choose a sort column or add record filters, then click **Apply browsing**. **Reset browsing** clears filters/order and returns to the first page.
5. Log out to invalidate the cookie session and close its Oracle connection.

Numbers are returned as text using decimal fetching, avoiding JavaScript precision loss. Dates and timestamps use explicit ISO-style formats; timestamp fractions retain nine digits, and local time zone timestamps use UTC. NULL has a separate display. RAW values use hexadecimal text. Character values and CLOB/NCLOB prefixes are bounded in SQL; previews display at most **500 characters per cell** and mark truncation. To bound memory, previews include the **first 64 columns**, with an explicit omitted-column notice; structure still lists all columns. Unsupported types (including LONG, BLOB/BFILE, native JSON, VECTOR, and user-defined objects) are labeled `preview unavailable`, including when their underlying value might be NULL. Their contents are never materialized or replaced with invented values.

Record filters support up to three conditions combined with AND: literal text contains/prefix/equality/comparisons, exact NUMBER/FLOAT comparisons, DATE/plain TIMESTAMP comparisons, and NULL checks on supported columns. Text uses uppercase matching by default; **Match case** preserves the column's normal Oracle comparison rules. `%`, `_` and the escape character are treated literally. Numeric input uses a decimal point and up to 38 significant digits. Dates use `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS`; plain timestamps accept up to six fractional digits. Date equality means the exact time, not a whole day: use an inclusive lower and exclusive upper bound for a day range. Time-zone timestamps, LOBs, binary floats, JSON and other specialized types are not filter/sort controls; use explicit bounded SQL for them.

Values travel in an authenticated JSON POST to `/api/tables/browse`, with Origin and both session/CSRF tokens, so filters do not appear in URLs/access logs. Identifiers come from verified dictionary metadata, operators are allowlisted and all values are bound. Heap pages use ROWID as a unique tie-breaker; index-organized tables use their verified primary key. External tables and tables without a usable ordering key retain the initial bounded preview with a clear paging limitation. The offset is capped at **10,000**; narrow the filters beyond it. No COUNT query or retained server cursor is needed. Pages are separate Oracle statements, not a consistent snapshot across requests: concurrent writes or row movement can shift records. Refresh returns to the first page with the applied filters. View previews and the legacy GET detail endpoint retain their original bounded unordered behavior.

The explorer does not execute user-supplied SQL or perform DML/DDL. It uses your Oracle privileges, without SYSDBA or proxy authentication. A dropped or changed table produces an explicit refresh error. Dictionary views are used, not undocumented SYS base tables; instructor acceptance of the term “system tables” remains a clarification.

## SQL editor, creation forms, and DDL

Use the workspace tabs after login:

- **SQL editor:** enter SELECT, INSERT/UPDATE/DELETE/MERGE, authorized DDL, or PL/SQL. The optional JSON object supplies named scalar binds, for example `{"id": 1}` for `:id`. Unused binds are ignored for individual statements in a script. SQL and results stay in React memory; neither is saved in browser storage or application logs.
- **Run SQL:** the server first validates the entire script. Non-query scripts require confirmation of the exact submitted text before any statement runs. Queries can invoke database functions with side effects; Oracle privileges remain the authority. SQL*Plus commands, client substitution variables, SELECT FOR UPDATE, inline WITH PL/SQL declarations, and output binds are not supported. Use separate PL/SQL blocks for procedural scripts.
- **Scripts:** separate SQL with semicolons; terminate PL/SQL blocks with `/` on its own line. The scanner preserves comments, quoted identifiers, escaped strings, and Oracle `q`/`nq` quoting. Maximum 20 statements and 64 KiB UTF-8 SQL. Scripts stop at the first error and report each attempted statement's starting line, duration, row count or records, and sanitized Oracle code. The complete script shares `QUERY_TIMEOUT_SECONDS`; it is not a separate allowance for every statement.
- **Transactions:** autocommit is off. Use confirmed **Commit** / **Roll back**, or COMMIT, ROLLBACK, SAVEPOINT and ROLLBACK TO in a confirmed script. The status comes from the actual connection. A failed statement does not automatically undo earlier successful statements. Logout, expiration, timeout, and shutdown close the connection and discard uncommitted changes. A browser reload restores the same transaction if its session remains valid. A lost HTTP response has an unknown execution outcome: check database state before retrying.
- **DDL:** Oracle commits earlier pending work before syntactically valid DDL, including DDL that subsequently fails; successful DDL is permanent. Neither a later ROLLBACK nor logout reverses those commits. The forms and confirmation dialog show this warning. See [Oracle COMMIT semantics](https://docs.oracle.com/en/database/oracle/oracle-database/19/sqlrf/COMMIT.html).
- **Create table / Create view:** define names and columns or a single SELECT definition, preview server-generated SQL, then confirm. Tables support Oracle scalar/LOB types, validated sizes, NUMBER precision/scale, timestamp fractional precision, nullability, and composite primary keys. **Move up / Move down** preserves each column's complete definition and changes generated SQL and Oracle column order. Simple names become uppercase and are safely quoted. Existing objects are not replaced by the forms. Successful operations refresh the table list; views appear in **DDL tools** and **Object explorer**.
- **DDL tools / View DDL:** select an owned table, view, procedure, function, package specification/body or index; inspect its logical definition, edit it, copy it, or export a `.sql` file. **Edit in SQL editor** transfers the edited text to the execution workflow. For modifications, enter ALTER or CREATE OR REPLACE SQL and review it before execution. Source exports deliberately use CREATE OR REPLACE, which can replace existing code; table/view/index exports use CREATE. Exporting or editing text alone never changes Oracle. Stale definitions disappear while refreshing, empty exports are disabled, and the editor transfer checks UTF-8 byte size.

SELECT results are limited by an Oracle-side wrapper to 201 rows fetched / 200 displayed, with at most 64 selected columns, 500 displayed characters per cell, and an approximately one-million-character result budget shared by the script. Long cells are marked. Numbers retain decimal precision. SQL-editor timestamps use the driver's Python datetime precision (microseconds); use `TO_CHAR(..., 'YYYY-MM-DD"T"HH24:MI:SS.FF9')` when all nine fractional digits are needed. BLOB/BFILE contents are not read; LONG, native JSON, VECTOR and object result types must first be converted to bounded scalar expressions in SQL. Result errors leave an otherwise healthy session usable.

Editors use a small Oracle-aware syntax highlighter, including comments, quoted identifiers, strings, `q`/`nq` literals, binds and numbers. It leaves SQL unchanged and renders text safely; it is not a SQL parser or validator. **Export statement N CSV** downloads only that statement's displayed, bounded result. CSV uses UTF-8, quoted fields and CRLF records; NULL is `\N`, and truncated/unsupported values remain explicitly marked. Formula-like cells receive a leading apostrophe for spreadsheet safety. No additional Oracle query or unbounded export is performed. Spreadsheet import settings still determine numeric/date interpretation.

SQL overlays synchronize scroll position and content viewport on text changes/resizing and use the same font metrics as the textarea. Result cells wrap long values inside horizontally scrollable tables; headings and controls wrap on narrow screens. Confirmation dialogs block background interaction/scrolling, trap focus, support Escape and return focus to their opener. File exports report a requested download or a browser API failure, rather than claiming that a file was saved to disk.

## Remaining Oracle objects

Open **Object explorer**, select a category, and choose **My schema** or **All accessible schemas** where applicable. Search is submitted explicitly; lists page through 100 objects. Select an object for details and refresh after changes made through SQL. All metadata comes from documented dictionary views using the current Oracle connection.

| Category | Details |
|---|---|
| Views | Columns, SELECT definition, read-only/editioning properties, dependencies, separately requested bounded record preview |
| Packages | Specification/body status, subprograms, arguments/return types, AUTHID, stored source, compilation diagnostics, dependencies |
| Procedures/functions | Arguments/return types, AUTHID and routine properties, source, compilation diagnostics, dependencies |
| Sequences | Increment, bounds, cache, cycle/order flags and dictionary LAST_NUMBER; inspection never calls NEXTVAL |
| Triggers | Event/timing, target table, enabled status, WHEN condition, source, compilation diagnostics and dependencies |
| Indexes | Type, uniqueness, target, status/statistics, ordered columns and function expressions; no rebuild or statistics collection |
| Tablespaces | Visible storage properties, your quota/allocated segments and separately permission-controlled usage metrics |
| Users | Visible account identity/details and permitted role/system grants; password columns and hashes are never queried |

Schema objects use `ALL_*` views with ownership filters. Users and tablespaces try the appropriate `DBA_*` views, falling back to `ALL_USERS`, `USER_USERS` or `USER_TABLESPACES` only on Oracle permission/view-access errors. Restricted sections are labeled; an unavailable metric is not reported as zero. Other users' grants are not inferred. No elevated account is used and no user/tablespace is created by browsing.

Detail sections show at most 200 rows, with a truncation notice. Stored source has next/previous pages of at most 200 lines and 65,536 characters, preserving whole lines; wrapped source stays wrapped. View definitions over the 64 KiB dictionary length limit are not fetched. View previews retain the table explorer's 200-row, 64-column and 500-character limits; views wider than 200 metadata columns report an explicit limitation. Statistics may be stale, and sequence LAST_NUMBER can be a cache boundary rather than the next or current value. Metadata inspection does not invoke stored programs; explicitly requesting view records executes its SELECT, whose functions use Oracle's normal semantics and privileges.

## Approved destinations and private profiles

The operator configures destinations server-side. Without `ORACLE_DESTINATIONS`, the existing `ORACLE_HOST`, `ORACLE_PORT`, `ORACLE_SERVICE` and `DATABASE_LABEL` settings provide one destination with ID `default`, preserving existing local authentication. To enable multiple targets, set a JSON array in `backend/.env`, for example:

```dotenv
ORACLE_DESTINATIONS=[{"id":"local","label":"Local tunnel","host":"127.0.0.1","port":11521,"service":"FREEPDB1"},{"id":"second","label":"Second approved tunnel","host":"127.0.0.1","port":11522,"service":"FREEPDB1"}]
```

The second entry is only an example: its approved endpoint must exist before use. Each destination requires a unique ID, label, literal IPv4/IPv6 address, port and service. `localhost` normalizes to `127.0.0.1`; other DNS names, URL/DSN input, wildcard and multicast addresses are rejected to avoid DNS rebinding and ambiguous targets. There are at most 20 configured targets. Clients send only an approved ID; host/port/service updates are unavailable through the API. Restart the backend and reload the browser after operator configuration changes.

After login, **Connections** creates, edits and deletes private bookmarks containing a label and destination reference. Profiles belong to the verified Oracle account at its origin endpoint; the same username at a different endpoint is a separate owner. Switch back to the origin to see its profiles. Usernames and passwords are not profile fields. Records persist atomically in `backend/data/connection-profiles.json` (ignored by Git), or `PROFILE_STORE_PATH`; ownership and endpoint fingerprints are hashes, not credentials. Protect the directory with the backend service account's filesystem permissions. New files use owner-only permissions on POSIX; Windows uses the directory ACL. Invalid stores fail startup rather than being overwritten. Limits are 20 profiles per owner and 500 total. One backend process must own the file.

Profile edits/deletion use revisions to reject stale tabs, and deletion requires confirmation. Changing an allowlisted endpoint invalidates bookmarks pointing to its old fingerprint until explicitly reviewed. Existing connections retain their original destination/profile snapshot. Switching requires fresh credentials and explicit confirmation; the server rejects a stale profile revision or any pending transaction. Commit or roll back first. Failed authentication preserves the old connection; success closes it, rotates both session tokens and clears React's old buffers/results. Other sessions remain independent. A switch briefly needs two connections and therefore one free slot under `MAX_SESSIONS`. If the HTTP outcome is unknown, use **Retry connection check** before retrying. Passwords remain only in transient authentication memory and are cleared from the submitted form.

### DDL generation scope and academic decision

`DBMS_METADATA.GET_DDL` would provide broader Oracle-specific reconstruction, but its academic approval is unconfirmed. This implementation uses direct SQL against documented dictionary views: table/view/constraint views, `USER_SOURCE`, `USER_OBJECTS`, `USER_INDEXES`, and owner-filtered `ALL_IND_COLUMNS` / `ALL_TAB_COLS`. No metadata package or undocumented SYS base table is used. The instructor's separate interpretation of “system tables” remains open.

Supported table/view exports remain logical creation definitions of ordinary permanent heap tables and ordinary relational views. Table exports preserve supported column types and lengths, character semantics, numeric precision/scale, defaults, nullability, primary/unique/check/foreign-key constraints, referential delete rules and constraint state. Oracle-generated hidden implementation columns are excluded. View exports preserve SELECT text, column aliases, BEQUEATH and supported view restrictions. Tests recreate exported definitions against Oracle.

Additional supported definitions are deliberately narrow:

- **Procedures, functions, package specifications and package bodies:** ordered stored source, verified schema-qualified name and editionability. Text is preserved rather than regenerated from argument metadata. Source is limited in Oracle to 256 KiB and 10,000 lines, with complete UTF-8 size validation before returning it. Only valid local user-maintained objects are accepted. Wrapped code, external-language declarations, conditional compilation and incomplete/oversized source return `unsupported_ddl`. Package specification/body are separate exports; recreate the specification first. Grants, compiler settings and runtime state are not exported. Oracle documents the source text/line fields in [USER_SOURCE/ALL_SOURCE](https://docs.oracle.com/en/database/oracle/oracle-database/26/refrn/ALL_SOURCE.html).
- **Independent ordinary B-tree indexes:** verified target table, ordered ascending real columns, uniqueness and visibility. Constraint-backed/generated, function-based, descending, partitioned, bitmap, reverse, unusable, domain, hidden/virtual-column and other specialized indexes are rejected. Physical storage, compression, logging, parallelism and statistics are intentionally outside this logical export. Owner filtering uses `ALL_IND_COLUMNS`, because [USER_IND_COLUMNS omits its owner columns](https://docs.oracle.com/en/database/oracle/oracle-database/26/refrn/USER_IND_COLUMNS.html).

Sequence recreation was evaluated but is unsupported: dictionary LAST_NUMBER cannot reliably reconstruct the original start value or a live cached sequence's exact next value. Trigger recreation needs reliable handling of enabled/cross-edition and specialized trigger attributes beyond stored text, so it remains unsupported in this pass. Users, tablespaces and other object families also have no DDL generator; their metadata explorer continues to work. The API responds explicitly with `unsupported_ddl` for these unsupported categories rather than returning an approximation.

This is **not a backup tool**: data, physical storage, grants and triggers are excluded; independent indexes are separate exports, not embedded in a table export. Partitioned, temporary, index-organized, clustered, nested, external, object and materialized table DDL, user-defined/hidden/virtual/identity columns, DEFAULT ON NULL, editioning/object views, oversized definitions and unsupported types still return an explicit limitation. Definition text is limited to 256 KiB; the SQL editor accepts scripts up to 64 KiB. Referenced objects must already exist when recreating foreign keys and stored programs.

## Configuration and security

Configuration is loaded from `backend/.env`; actual environment variables take precedence. Restart the backend after changing configuration, then reload the browser. Public `/api/config` exposes approved destination IDs/labels/services and derived browser request budgets, not hosts, ports, or credentials. Private saved profiles require an authenticated, session-bound request.

| Setting | Default | Purpose |
|---|---|---|
| `ORACLE_HOST`, `ORACLE_PORT`, `ORACLE_SERVICE` | `127.0.0.1`, `11521`, `FREEPDB1` | Legacy destination when no JSON allowlist is configured |
| `DATABASE_LABEL` | `Oracle Database Free` | Login display label |
| `ORACLE_DESTINATIONS` | Unset | Optional JSON array of operator-approved targets, replacing the legacy destination |
| `PROFILE_STORE_PATH` | Absolute `backend/data/connection-profiles.json` | Private non-secret bookmark store; one worker, protected filesystem directory |
| `APP_ENV` | `development` | Production mode requires HTTPS settings |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Exact origins allowed for state-changing requests; no trailing slash |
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

Each web session owns one Oracle connection and an async lock. Oracle passwords are used only for connection establishment and are not retained by the session store. The application does not write them to disk, URLs, logs, or browser storage. Cookies contain only a random session ID, use `HttpOnly` and `SameSite=Strict`, and use the `__Host-` prefix when secure. State-changing requests require an exact allowed Origin and JSON. Logout requires session-bound CSRF; SQL/object mutations, profile POST/PUT/DELETE and connection switching require both `X-CSRF-Token` and `X-Session-Token`. Protected data requests also bind to the current session with `X-Session-Token`. Tokens are held in React memory. Protected responses are not cached. Late responses cannot populate a different selection/session, and a late logout for an already replaced session cannot erase its replacement cookie.

Oracle cursors are closed after operations. Connections close on logout, expiration, fatal database failures, timeouts, and application shutdown. Query results are discarded if logout or expiry occurred while a request was running. Invalid credentials, insufficient privileges, unavailable tables, network errors, and timeouts have distinct sanitized responses. Logs contain only error codes/types, never raw Oracle messages or SQL. Login request bodies remain limited to 8 KiB; SQL/object JSON bodies are limited to 512 KiB with tighter validated SQL, bind and definition limits.

**Single worker only:** sessions and rate limits are in process memory. Multiple workers or replicas would not share sessions. Backend restart requires reconnecting. Keep `--no-proxy-headers` locally; do not trust arbitrary `X-Forwarded-For`. With the current production approach, the per-client limiter would see Nginx as one client unless trusted proxy handling is explicitly configured in Batch 4. The global limiter still applies.

## Diagnose authentication timeouts

The reproduced root cause on Windows / Python 3.11.3 / python-oracledb 26.2.0 was `ProactorEventLoop` delivering a `bytearray` to the Oracle Thin protocol, which expects `bytes`. Its receive callback raised `TypeError: Expected bytes, got bytearray`, leaving connection establishment waiting until timeout. Synchronous authentication succeeded with the same target and credentials. Selecting `SelectorEventLoop` before server startup fixed the real async and HTTP login. This matches the [upstream Windows asyncio issue](https://github.com/oracle/python-oracledb/issues/557). `app.runtime.create_event_loop` applies the compatibility selection only to Windows Python below 3.12; other runtimes keep their default loop.

The connection and session initialization have independent deadlines. Browser budgets come from `/api/config` and include connection, query/lock waits, cleanup, and a small HTTP margin; a fixed 25-second browser timer must not cut off a configured 30-second backend operation. The response distinguishes `connect_timeout`, `initialization_timeout`, and a browser-side `request_timeout`.

To compare the working synchronous driver with the asynchronous driver and application login, run from `backend`:

```powershell
.\.venv\Scripts\python.exe -m app.diagnose_auth
```

Enter credentials only at its hidden prompts. All three probes use the first approved destination, including when `ORACLE_DESTINATIONS` replaces the legacy settings. The command runs each comparison in a fresh process, changes only that connection's time zone, reads session identity, and closes it. It prints stage timings and error codes, never credentials, Oracle identity values, SQL, or tokens. It stops on the first failed probe to avoid repeating invalid credentials. A process watchdog also detects a blocked event loop. Share the complete printed diagnostic output, not credentials or packet traces.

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
| `GET /api/config` | Public | Approved destination labels/IDs/services and browser timeout budgets |
| `POST /api/auth/login` | Allowed Origin + JSON | Real Oracle credentials, identity verification, session cookie |
| `GET /api/auth/me` | Session | Ping Oracle; return verified identity and CSRF token |
| `POST /api/auth/logout` | Allowed Origin + JSON + CSRF for active session | Invalidate session and release connection |
| `GET /api/tables` | Session | Tables from `USER_TABLES` |
| `GET /api/tables/detail?name=...` | Session | Column metadata and bounded data preview |
| `POST /api/tables/browse` | Session + Origin + JSON + both tokens | Typed filters, stable sort and bounded paging; read-only operation |
| `POST /api/sql/prepare` | Session + Origin + JSON + both tokens | Lex and classify the complete script without Oracle execution |
| `POST /api/sql/execute` | Same; confirmation for non-query scripts | Execute sequentially on the session connection, bounded SELECT results |
| `GET /api/sql/transaction` | Session + session binding | Actual transaction status |
| `POST /api/sql/transaction` | Session + Origin + JSON + both tokens + confirmation | Commit or roll back |
| `POST /api/objects/preview` | Session + Origin + JSON + both tokens | Validate visual definition and generate SQL without executing it |
| `POST /api/objects/create` | Same + confirmation | Generate and execute CREATE TABLE / VIEW |
| `GET /api/objects` | Session + session binding | Owned table/view/PLSQL/index categories available for DDL selection |
| `GET /api/objects/ddl?name=...&kind=TABLE` | Session + session binding | Logical DDL; also `VIEW`, `PROCEDURE`, `FUNCTION`, `PACKAGE`, `PACKAGE BODY`, `INDEX`; unsupported definitions return 422 |
| `GET /api/catalog/{category}?scope=own&search=...&offset=0` | Session + session binding | Permission-filtered object list, 100 per page |
| `GET /api/catalog/{category}/detail?name=...&owner=...&source_offset=0` | Session + session binding | Real metadata, source and permission notices |
| `GET /api/catalog/views/preview?name=...&owner=...` | Session + session binding | Bounded view records |
| `GET /api/profiles` | Session + session binding | This account's private profiles and approved targets |
| `POST /api/profiles` | Session + Origin + JSON + both tokens | Save label/destination reference only |
| `PUT /api/profiles/{id}` | Same + current revision | Edit owned profile, reject stale updates |
| `DELETE /api/profiles/{id}` | Same + current revision + confirmation | Delete owned profile without affecting active sessions |
| `POST /api/auth/switch` | Same + fresh credentials + confirmation | Approved destination or owned profile/current revision; reject pending transaction, rotate session on success |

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

The final pre-Batch-4 checks on **2026-12-12** passed **220 backend regression tests** and **44 frontend unit/DOM tests**, plus Ruff lint/format checks, ESLint and the production build. Default runs skipped **4 backend** and **3 frontend** opt-in live tests; those skips are not counted as passes. Separately, `python -m pytest -q -m live --tb=short` passed **4 tests, 220 deselected** in 180.08 seconds, and the three React live files passed **3 tests** in 92.53 seconds. Starlette emits one existing test-only `httpx` compatibility deprecation warning.

Regressions cover Batches 1–3 and the functional pass, including the Windows authentication fix, transactions, dictionary permissions, bounded source/results, destination allowlisting, profile ownership/revisions, cancelled switches, cookie races, DDL support/rejection, typed filters, pagination, dialogs, highlighting, stale DDL/CSV feedback and reordered definitions. Live verification exercised direct authentication and the actual API/session/Oracle stack, PL/SQL/index export-and-recreation, 205-row paging, literal and typed filters, index-organized tables and rejection of unsupported index definitions. The React test additionally exercised page-size/sort changes, next-page navigation and filtering through the running Vite/API proxy. Live React tests use actual HTTP with a test-only jsdom cookie transport; production code never uses these adapters.

The final read-only cleanup audit found **zero disposable test objects and zero saved test profiles**. A scan of tracked/new files found no supplied test password. Existing Oracle data and infrastructure were preserved.

Batch 3 live verification inspected all nine new categories, created and cleaned up only unique disposable schema objects, and verified transaction-blocked switching, fresh authentication, token rotation, profile isolation and switching back. Two different loopback ports reached the **same Oracle database**, using a temporary test-only relay; no second independent database was available. React verification covered actual reordered table creation and dictionary column order, highlighted SQL, CSV Blob contents/formula protection, view definition/records/refresh, profile create/edit/delete/switch, cleared old SQL/results and logout. Native-browser rendering, keyboard/scroll alignment, responsive layout and actual clipboard/download primitives remain manual checks. Privileged DBA-success paths and cross-database switching require additional authorized environments; no elevated credentials or grants were used.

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

### Repeat write-enabled live tests

The write tests require a separate opt-in and an account allowed to create/drop its own tables, views, sequences, indexes, procedures, functions, packages and triggers. They preflight unique `ODM_B2_<random>_*`, `ODM_B3_<random>_*`, `ODM_FP_<random>_*`, `ODM_UI_<random>_*` and `ODM_UI3_<random>_*` names and clean up in `finally`. Existing objects/data are not changed. The functional-pass test exercises 205-row pagination, literal text/decimal/timestamp/NULL/range filters, index-organized table browsing, PL/SQL and ordinary index export/recreation, and unsupported-index rejection. Batch 3 also uses a temporary loopback relay to the configured primary target and an isolated temporary profile store; the React test removes its uniquely named saved profile from the running application's store. No users, tablespaces, grants, VPS settings or container configuration are changed. Tests run sequentially to keep Oracle resource use low. Browser clipboard/download primitives are stubbed in jsdom and exported Blob contents are checked.

Keep the tunnel and both local servers running. From `backend`, enter authorized test credentials at prompts:

```powershell
$env:ORACLE_LIVE_WRITE_TESTS = '1'
$env:ORACLE_TEST_USERNAME = Read-Host 'Oracle test username'
$oracleWriteSecret = Read-Host 'Oracle test password' -AsSecureString
$env:ORACLE_TEST_PASSWORD = [System.Net.NetworkCredential]::new('', $oracleWriteSecret).Password
try {
    .\.venv\Scripts\python.exe -m pytest -q tests/test_live_batch2.py tests/test_live_batch3.py tests/test_live_improvements.py
    npm --prefix ..\frontend test -- src/test/live-batch2.test.jsx src/test/live-batch3.test.jsx --no-file-parallelism
} finally {
    Remove-Item Env:ORACLE_TEST_PASSWORD, Env:ORACLE_TEST_USERNAME, Env:ORACLE_LIVE_WRITE_TESTS
    $oracleWriteSecret.Dispose()
}
```

If a connection failure prevents cleanup, the test reports the exact disposable name that needs inspection. Never use a broad wildcard DROP against the schema. Do not commit test credentials or enable write tests implicitly in CI.

## Earlier deployment readiness review

- The dependency lock successfully downloaded binary wheels for CPython 3.12 on Linux ARM64, including `oracledb`, `cryptography`, and `pydantic-core`. This confirms package availability, not a tested VPS installation. [Oracle installation documentation](https://python-oracledb.readthedocs.io/en/stable/user_guide/installation.html) describes Thin mode and supported platforms.
- Build the frontend locally using `npm run build`; later Nginx will serve `frontend/dist` and proxy `/api` to one Uvicorn worker on `127.0.0.1:8000`, supervised by systemd. No persistent Node process is needed in production.
- The VPS has a reported 950 MiB RAM and heavy Oracle swapping. Bounded previews, low connection limits, and one worker reduce pressure; current VPS free memory, CPU, and swap under representative usage **have not been measured**. Those measurements are a deployment prerequisite, not evidence from local tests.
- The eventual backend target is `127.0.0.1:1521/FREEPDB1`; that internal connection remains unverified here. Preserve `oracle-bd2` and its data.
- A domain, valid TLS certificate, approved Nginx/systemd configuration, production HTTPS origin, secure cookies, and approved network settings are still prerequisites. No services, DNS, Azure rules, firewall, certificates, or Oracle container settings were changed.

The earlier pre-Batch-4 work has been merged into `Main`, and the Batch 4 deployment checkpoint has been saved in the same repository. On 2026-12-13, local verification passed **221 backend tests, 4 opt-in skips**, **44 frontend tests, 3 opt-in skips**, Ruff, ESLint and the production build. Public TLS, redirects and API protections passed external checks; certificate renewal simulation and its Nginx reload hook succeeded, followed by successful scheduled renewal checks. The operator reported successful authenticated read-only production verification. See [the deployment report](deploy/PUBLIC_DEPLOYMENT.md) for remaining acceptance work and current resource measurements. Earlier live-test results above are not production verification.
