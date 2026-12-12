# Oracle Database Manager Web — Project Plan

## 1. Project overview

**Oracle Database Manager Web** is a web-based administration tool for Oracle Database, developed for a university Database Theory II project. The application will let authenticated users inspect and manage Oracle objects, run SQL, generate and modify DDL, and configure permitted database connections.

The application **must be web-based and deployed on the existing Azure VPS**. All application UI text, source identifiers, comments, tests, technical documentation, and development prompts should be in **English**. The presentation to the instructor may be delivered in Spanish.

Work in **one repository**, delivering complete, tested vertical slices. Do not create a throwaway prototype, mock an Oracle integration in production, or add nonfunctional buttons.

### Official project coverage

- Authenticate valid Oracle users and support multiple saved connection configurations.
- List and inspect tables, views, packages, stored procedures, functions, sequences, triggers, indexes, tablespaces, and users, subject to permissions.
- Visually create at least tables and views.
- Generate/export object creation DDL based on metadata and allow SQL-based modification.
- Run SELECT queries and DDL/DML scripts.
- Query Oracle metadata through direct SQL against its data dictionary; do not use `information_schema`, ORMs, or ready-made database administration frameworks.
- Document Oracle-specific limitations and permission requirements.

**Academic clarification to track:** Confirm whether the instructor accepts Oracle's official dictionary views (such as `USER_*`, `ALL_*`, and privilege-controlled `DBA_*`) under the requirement to use “system tables.” These are views, not the internal base dictionary tables. Do not query undocumented `SYS` base tables as a shortcut.

## 2. Technology stack

| Layer | Technology | Purpose |
|---|---|---|
| Frontend | React, Vite, JavaScript, CSS | Browser interface |
| Backend | Python 3.11+, FastAPI, Uvicorn | HTTP API and application logic |
| Oracle driver | `python-oracledb` (Thin mode) | Direct Oracle connections and SQL |
| Database | Existing Oracle Database Free | Data and metadata |
| Web serving | Nginx | Serve compiled frontend and reverse-proxy `/api` |
| Infrastructure | Azure VPS, Ubuntu 24.04, ARM64/aarch64 | Deployment host |
| Database hosting | Existing Docker container `oracle-bd2` | Oracle instance |
| Development | VS Code, Git, GitHub | Local development and version control |
| Testing | pytest, frontend tests, lint/build checks | Verification |

Avoid SQLAlchemy, other ORMs, `information_schema`, extra databases, Redis, and background services unless a documented requirement makes them necessary.

## 3. Existing infrastructure and constraints

The existing server was inspected before development:

- Azure Ubuntu VPS: ARM64 (`aarch64`), approximately **950 MiB RAM**, **2 GiB swap**, and approximately **15 GB free disk** at the last check.
- Oracle runs in Docker as `oracle-bd2`, published only to **`127.0.0.1:1521`** on the VPS.
- Oracle service/PDB: **`FREEPDB1`**.
- The VPS has previously reported heavy swapping; resource usage must be checked during deployment and under representative load.

**Development environment:** Windows. For tests against the VPS, the backend connects through an SSH local forward, typically `127.0.0.1:11521` -> VPS `127.0.0.1:1521`.

**Production environment:** FastAPI and Oracle run on the same VPS; FastAPI connects to Oracle through `127.0.0.1:1521`. Nginx serves locally built React static assets. Uvicorn starts with **one worker**. No persistent Node/Vite process is needed in production.

**Non-destructive deployment rules:**

- Do not remove, recreate, restart, or reconfigure the Oracle container without explicit approval.
- Do not publish Oracle's port or the raw Uvicorn port on the Internet.
- Do not put credentials, private SSH keys, or production secrets in the repository.
- Build frontend assets on Windows or another development/build environment rather than compiling them on the memory-constrained VPS.
- Confirm available memory and swap activity after each deployed component is added.
- Do not deploy an unauthenticated administrative API publicly.

## 4. Architecture and repository

### Request flow

```text
Browser (React)
       | HTTPS
       v
Nginx (static assets + /api reverse proxy)
       |
       v
FastAPI + Uvicorn (one worker initially)
       |
       | python-oracledb; native SQL
       v
Oracle Database Free (127.0.0.1:1521 on VPS)
```

In local development, Vite serves the React app, proxies `/api` to local FastAPI, and FastAPI uses the configured local SSH tunnel to access Oracle.

### Repository structure

```text
Oracle-Database-Manager-Web/
├── AGENTS.md
├── README.md
├── .gitignore
├── frontend/                 # React/Vite code and tests
├── backend/                  # FastAPI, Oracle access, sessions, tests
├── deploy/                   # Nginx, systemd, deployment configuration
└── docs/
    └── PROJECT_PLAN.md
```

Codex may create logical subdirectories as needed. Keep SQL out of React and the HTTP route handlers. Separate API routes, business rules, and Oracle access. No premature plugin systems or excessive abstractions.

## 5. Security and resource requirements

- The browser must never connect directly to Oracle.
- Database targets for the first release are configured **server-side**. Do not let unauthenticated users specify arbitrary remote hosts or ports (SSRF risk).
- Authenticate to Oracle using `python-oracledb`; show success only after real authentication and a session identity check.
- Store only an **opaque session ID** in an HttpOnly cookie. Use `Secure` in HTTPS production, a suitable `SameSite` policy, expiration, and CSRF defense for cookie-authenticated state-changing requests.
- Do not put Oracle passwords in browser storage, URLs, API responses, logs, or files. Avoid logging SQL containing sensitive information. The first version may keep an active, isolated Oracle session in server memory; document single-worker limits and close sessions on logout, expiry, and shutdown.
- Do not share one mutable Oracle connection across unrelated users or concurrent requests. Use per-session isolation and serialize operations on a connection when needed.
- Apply basic login abuse protections and generic external error messages while retaining useful server-side diagnostics.
- Always enforce authorization server-side, use bind variables for SQL values, and safely quote or validate Oracle identifiers derived from verified metadata. For arbitrary SQL execution, use the actual authenticated Oracle user's privileges and require deliberate access to that feature.
- Limit result sets, request time, and memory usage. Report permission errors distinctly from empty data.
- Provide loading, empty, success, and error states in **English** for all visible features.

## 6. Implementation phases and acceptance criteria

### Phase 1 — Web foundation

**Deliver:** a runnable React + Vite frontend and FastAPI backend, organized repository, configuration, a real `/api/health` response, Vite `/api` proxy, API client, basic error handling, local commands, and basic tests.

**Done when:** frontend starts, backend starts, the browser successfully calls `/api/health`, frontend builds, backend tests pass, and the README explains how to run both. No Oracle administrative feature is faked.

### Phase 2 — Oracle authentication and web sessions

**Deliver:** an English-language login page for Oracle username/password; backend-configured Oracle host/port/service; authentication using `python-oracledb`; identity verification; secure browser sessions, logout, expiration, protected endpoints, network/authentication errors, and clean resource release.

**Done when:** authorized Oracle credentials work against real Oracle; invalid credentials fail; `/api/auth/me` reports the correct session identity; protected endpoints reject anonymous requests; logout invalidates the web session and closes its Oracle connection. If Azure is unreachable from Codex's environment, the live test must be clearly marked pending, not passed.

### Phase 3 — Table explorer

**Deliver:** a table list from `USER_TABLES`, column metadata from `USER_TAB_COLUMNS`, selection and refresh, a preview capped at **200 displayed rows** with server-side fetch of at most **201** to detect more, clear empty/error states, safe identifiers, and sensible Oracle type presentation.

**Done when:** tables and columns match Oracle; table data is real; the limit is enforced before returning data to the browser; unsupported Oracle types are handled explicitly; all visible controls work; invalid/stale session results cannot leak across users.

### Phase 4 — VPS deployment

**Deliver:** a reproducible deployment to the existing VPS with prebuilt React assets, Nginx, one Uvicorn worker supervised by systemd, internal-only backend/database access, HTTPS, authentication protection, logging, restart/redeploy procedure, and memory measurements.

**Done when:** the web app can be opened securely from an external browser, authenticate to real Oracle, and perform its implemented features without exposing ports 1521 or 8000; performance and resource usage are recorded. Any DNS/certificate prerequisite must be reported rather than invented.

### Phase 5 — SQL editor

**Deliver:** a protected SQL editor for SELECT queries and authorized DML/DDL scripts; displayed results and row counts; useful Oracle errors; result limits; explicit COMMIT/ROLLBACK handling; clear warnings/confirmation for destructive actions.

**Done when:** SELECT, representative INSERT/UPDATE/DELETE, CREATE/ALTER/DROP, scripts, and failure/rollback cases work against a dedicated test schema; the editor does not bypass Oracle permissions.

### Phase 6 — Visual creation of tables and views

**Deliver:** functional forms to define a table's name, columns, Oracle types, sizes, nullable flags, and a primary key; create views from named SELECT definitions; show the SQL to be executed; validate; execute with authorized user permissions; refresh the explorer.

**Done when:** a new table and view can be created from the browser, their DDL is correct, they appear in Oracle, and invalid inputs yield clear feedback. Oracle DDL implicit-commit semantics are handled/explained accurately.

### Phase 7 — DDL generation and SQL-based modification

**Deliver:** inspect/generate creation DDL from actual object metadata, copy/export it, and permit authorized SQL-based object modification. Evaluate whether `DBMS_METADATA.GET_DDL` is academically acceptable; implement an approved approach rather than assuming all objects can be reconstructed using the same method.

**Done when:** generated DDL accurately corresponds to supported objects, export works, and authorized alterations are reflected in metadata with verified tests.

### Phase 8 — Remaining object types

**Deliver:** browsable metadata and details for views, packages, stored procedures, functions, sequences, triggers, indexes, tablespaces, and users. Respect differences between `USER_*`, `ALL_*`, and privileged `DBA_*` views; document objects not visible to the current account.

**Done when:** every required category has a usable list/detail view or an explicit, justified Oracle-specific limitation, with real queries and tested permission handling. No empty placeholder navigation.

### Phase 9 — Multiple connection profiles

**Deliver:** create/edit/delete non-secret connection profiles for approved Oracle destinations, select a profile, switch safely, and separate users' sessions/results. Do not store Oracle passwords in plaintext. Protect destination changes against SSRF and unauthorized host access.

**Done when:** more than one permitted connection target can be configured and used, sessions are isolated, and profile management has tests. Some deployment policy changes may be required before accepting additional database targets.

### Phase 10 — Final validation and defense

**Deliver:** regressions and integration tests; permissions/error/security tests; resource testing on the VPS; deployment/backup/recovery instructions; documentation of Oracle differences; a demo walkthrough; final acceptance checklist.

**Done when:** the deployed application meets the assigned rubric and revised web/VPS requirement, critical tests have evidence, incomplete items are clearly reported, and the demo uses real Oracle data.

## 7. Four implementation batches

The phases remain the detailed source of truth, but work is issued as **four substantial Codex tasks**. These are target groupings, **not guarantees** that every batch fits one execution or less than five hours. Each batch must leave the repository in a coherent state and report any unfinished scope.

| Batch | Phases | Main outcome |
|---|---|---|
| **Batch 1** | **1 + 2 + 3** | Local web app with real Oracle authentication, secure sessions, and complete table explorer |
| **Batch 2** | **5 + 6 + 7** | SQL editor, visual create table/view, DDL generation and modification |
| **Batch 3** | **8 + 9** | Remaining object explorer and multiple approved connection profiles |
| **Batch 4** | **4 + 10** | Secure production deployment on Azure and final verification |

**Early deployment risk check:** Immediately after Batch 1, run a short deployment readiness review (not a public launch): confirm Nginx/systemd approach, available memory, ARM64 dependencies, internal Oracle connectivity, and HTTPS prerequisites. Fix architectural blockers before Batch 2. A private staging smoke test is acceptable if it does not expose unprotected administration endpoints.

**Batch discipline:** Codex should implement code and tests, not stop at a plan. Prioritize end-to-end functionality; do not move to the next batch while a critical feature of the current batch is broken. If the batch proves too large, deliver a runnable checkpoint, a precise list of remaining tasks, and a targeted follow-up implementation request.

## 8. Rubric mapping

| Evaluated area | Points | Primary phases |
|---|---:|---|
| Connections and authentication | 10 | 2, 9 |
| Object administration / browsing | 30 | 3, 8 |
| Visual creation, DDL, and modification | 40 | 6, 7 |
| SQL query and script execution | 15 | 5 |
| Technical restrictions and documentation | 5 | All; especially 10 |
| **Total** | **100** | |

The **web interface and deployment on the VPS** are additional updated delivery requirements.

## 9. Verification and reporting rules

For each implemented batch:

1. Identify the actual code changed.
2. Run available lint, unit tests, API tests, and frontend build checks.
3. Run integration tests against Oracle only where access and credentials are authorized and actually available.
4. Distinguish **implemented**, **locally tested**, **live Oracle verified**, and **deployed verified**. Never label skipped checks as passed.
5. Keep a working command path in `README.md` and record environment variables in `.env.example` **without real secrets**.
6. Ensure there are no inert visible controls or fake production records.
7. Summarize remaining blockers with exact next steps.

## 10. Current project status

**Verified preparation:** Windows has Python 3.11.3, Node.js 24.11.0, npm 11.6.1, and Git 2.43.0; the VPS and existing Oracle container have been inspected.

**Repository:** Existing Git repository retained. The original `docs/PROYECT_PLAN.md` filename was corrected to `docs/PROJECT_PLAN.md` to match `AGENTS.md`. No commits, pushes, or remote changes were made.

**Batch 1 implementation:** React/Vite application and FastAPI API; real asynchronous python-oracledb Thin authentication with verified session identity; isolated server-side connections, secure cookie options, Origin/CSRF protection, login limits, expiration and cleanup; table lists and full column metadata from Oracle dictionary views; safe, read-only previews with a SQL limit of 201 fetched / 200 displayed rows. Loading, errors, empty states, refresh, logout, and stale-result protection are implemented. For bounded memory, previews display the first 64 columns and at most 500 characters per cell with explicit notices; all column metadata remains available. Specialized unsupported values are labeled, not fabricated.

**Locally tested:** Backend pytest suite and Ruff checks; frontend Vitest tests, ESLint, and production build passed. Running FastAPI and Vite were checked over HTTP, including the real `/api` proxy and truthful health response. Tests exercise authorization, session races/cleanup, safe SQL, preview limits, and frontend behavior. Exact commands are in `README.md`.

**Batch 1 live Oracle verified:** Real synchronous and corrected asynchronous authentication, session identity, application session registration, dictionary metadata, and bounded preview succeeded using explicitly authorized credentials. The read-only backend test and React DOM integration test passed again during Batch 2. The React test covers login, table selection, metadata/records, table refresh, list refresh, logout, and rejection of anonymous access afterwards. These read-only checks do not modify objects. Wider live type/edge-case coverage remains pending.

**Authentication timeout fix preserved:** Reproduced `TypeError: Expected bytes, got bytearray` in the Oracle async receive callback on Windows Python 3.11.3 with `ProactorEventLoop`. The callback failure caused connection establishment to stall until its deadline. The shared runtime factory selects `SelectorEventLoop` for Windows Python below 3.12, before Uvicorn starts; `python -m app` remains the supported local startup. Incorrect legacy startup fails with an actionable error. Browser budgets, independent initialization deadlines, configuration precedence and safe diagnostic timings remain intact. Batch 2 reuses the same isolated connection and session lock. Regression and live authentication checks passed.

**Batch 2 implemented — Phases 5, 6, 7:** The protected React SQL editor executes Oracle SELECT, DML, DDL and PL/SQL scripts with named scalar binds, statement results/counts/timings, sanitized errors, server-enforced limits, whole-script preflight confirmation, and explicit COMMIT/ROLLBACK/savepoint handling. Visual table/view forms validate definitions, preview SQL, confirm DDL consequences, execute with the logged-in account, and refresh listings. DDL tools generate logical creation SQL from actual metadata, allow editing/copy/export, and transfer modifications to the SQL editor. No additional framework, ORM, service, connection profile or future object explorer was introduced.

**Phase 7 scope/academic decision:** `DBMS_METADATA.GET_DDL` was evaluated but its instructor approval is unconfirmed, so the implementation uses direct SQL against documented dictionary views. Supported ordinary heap-table definitions include columns, supported types, defaults, nullability and primary/unique/check/foreign-key constraints and their state. Ordinary view definitions include aliases, SELECT text, BEQUEATH and read-only/check-option restrictions. Physical storage, data, grants, triggers and independent indexes are explicitly excluded. Specialized tables/columns/views (including IOT, partitioning, identity and virtual columns) fail with an explicit unsupported-feature response; they are not silently approximated. Full scope and limits are documented in `README.md`. The instructor's dictionary-view interpretation remains open; acceptance of advanced-object export requirements cannot be claimed.

**Batch 2 locally tested:** 132 backend unit/API tests and 26 frontend unit/DOM tests passed, plus Ruff lint/format checks, ESLint and the production build. Two live tests in each suite are opt-in and skipped in normal runs; skipped checks are not counted as passed. The backend's existing Starlette/httpx test-only deprecation warning remains.

**Batch 2 live Oracle verified:** The separately opted-in backend test passed through the actual authentication/API/session/Oracle stack. It created only unique disposable objects, verified INSERT/UPDATE/DELETE, explicit commit and rollback through a second connection, savepoints, PL/SQL, script failure stopping, bounded results, accurate numeric values, CLOB truncation, CREATE/ALTER/DROP, visual table/view definitions, metadata refresh, exported DDL recreation, foreign-key/check constraints, view restrictions, permission rejection, DDL implicit commits on failure, logout rollback and cleanup. The React live test also passed through the running Vite/FastAPI stack for visual creation, SQL/DML, transactions, DDL copy/export/edit, ALTER reflected in the explorer, refresh and logout. Existing database objects/data were preserved. Only this run's preflight-checked disposable objects were created/changed/dropped, and cleanup was verified. No VPS/container configuration changed.

**Browser verification limits:** Live React tests use jsdom with real HTTP and a test-only cookie transport. Copy/download browser primitives are stubbed and exported Blob contents are checked. Native-browser visual review, responsive desktop/mobile behavior, and actual browser clipboard/download behavior remain manual checks. No native-browser verification is claimed.

**Deployment readiness:** Binary wheels for all pinned runtime packages downloaded successfully for CPython 3.12 / Linux ARM64. The Nginx static-assets + localhost single-worker Uvicorn/systemd approach is documented. Current VPS memory/swap/load, internal connectivity, domain, and TLS prerequisites remain unverified. No infrastructure was changed.

**Deployed verified:** Not deployed. Batches 3–4 remain unimplemented and outside this task.

**Remaining acceptance work:** Perform native-browser visual/clipboard/download checks and confirm that the documented logical DDL scope meets the instructor's rubric. Broader Oracle type/specialized-object coverage and deployment/resource measurements remain unverified. The supported Batch 2 workflows are implemented and live-tested; this does not claim universal Oracle DDL reconstruction, final academic acceptance, or production deployment.
