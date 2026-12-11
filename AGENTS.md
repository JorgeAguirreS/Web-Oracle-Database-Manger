# AGENTS.md — Oracle Database Manager Web

## 1. Purpose and source of truth

This repository contains **Oracle Database Manager Web**, a university Database Theory II project: a web application for inspecting and administering Oracle Database through direct SQL.

Read `docs/PROJECT_PLAN.md` before implementing features. It defines the full scope, ten technical phases, four implementation batches, acceptance criteria, and current status. This file defines **how to work**; the project plan defines **what to build**. The current user task determines **which batch or functionality to implement now**.

- Work in this single, long-lived repository. Do not produce throwaway prototypes or rebuild completed features unnecessarily.
- When asked to implement, write and modify actual code. Do not stop after producing a plan, design document, or scaffold.
- Preserve working functionality and keep changes scoped to the requested batch.
- Do not silently skip requirements or claim unverified functionality is complete.
- If instructions conflict, explain the conflict and follow the latest explicit user request while preserving security and data integrity.

## 2. Language

- Use **English throughout the application UI**, including navigation, buttons, form labels, loading states, validation messages, errors, and notifications.
- Write source code identifiers, comments, tests, commit messages, README files, and technical documentation in English.
- The student may present or defend the project orally in Spanish; this does not change the application language.

## 3. Required technology stack

| Layer | Required technology |
| --- | --- |
| Frontend | React, Vite, JavaScript, CSS |
| Backend | Python 3.11+, FastAPI, Uvicorn |
| Oracle driver | `python-oracledb` in Thin mode |
| Database | Existing Oracle Database Free |
| Web server | Nginx serving built assets and proxying `/api` |
| Deployment | Existing Ubuntu 24.04 ARM64 VPS on Microsoft Azure |
| Database hosting | Existing Docker container `oracle-bd2` |
| Development | VS Code, Git, GitHub |
| Verification | Backend tests (pytest), frontend tests/checks, lint, production build |

- Use **native Oracle SQL** and the Oracle data dictionary for metadata.
- Do **not** introduce SQLAlchemy, other ORMs, `information_schema`, or ready-made database administration frameworks.
- Avoid Redis, extra databases, heavy UI libraries, background workers, or additional services unless demonstrably necessary and approved.
- Do not switch to Django, another frontend framework, TypeScript, or a new deployment platform without explicit instruction.
- Prefer a small, understandable dependency set and commit dependency lockfiles where appropriate.

## 4. Repository organization

Use the established structure, creating subfolders only when needed:

```text
Oracle-Database-Manager-Web/
├── AGENTS.md
├── README.md
├── .gitignore
├── frontend/       # React/Vite frontend, styles, tests
├── backend/        # FastAPI routes, services, Oracle access, tests
├── deploy/         # Nginx, systemd, deployment instructions
└── docs/
    └── PROJECT_PLAN.md
```

- React components must not contain SQL, Oracle connection code, or server secrets.
- FastAPI route handlers should validate HTTP input and delegate business/database operations; do not embed substantial SQL in routes.
- Isolate Oracle connectivity, dictionary queries, domain logic, and HTTP presentation.
- Keep files and functions cohesive; avoid needless layers, dependency-injection frameworks, or plugin architectures.
- Follow existing naming, formatting, and patterns unless there is a concrete reason to improve them.

## 5. Development methodology: four batches

Implement the batches in `docs/PROJECT_PLAN.md`. Each batch combines several technical phases:

1. **Batch 1 — Phases 1, 2, 3:** React/FastAPI foundation, real Oracle authentication and secure web sessions, complete table explorer.
2. **Batch 2 — Phases 5, 6, 7:** SQL editor, visual creation of tables/views, DDL generation/export and modification.
3. **Batch 3 — Phases 8, 9:** Remaining Oracle object types and multiple approved connection profiles.
4. **Batch 4 — Phases 4, 10:** Secure Azure deployment, integration/regression testing, and final documentation.

- A prompt may request multiple phases. Implement the requested batch **end-to-end**, not one isolated mock screen at a time.
- Do not implement later batches unless explicitly requested.
- After Batch 1, perform a lightweight **deployment-readiness review** of ARM64 compatibility, memory, Nginx/systemd approach, and HTTPS prerequisites. This is not authorization for public deployment.
- Prefer complete vertical features: frontend + API + Oracle access + error handling + tests.
- Visible controls must work. No placeholder buttons, fake success banners, or fabricated database rows in production.
- Do not spend the task on excessive documentation or broad refactoring.
- Batch sizes are targets, **not guaranteed to fit a single Codex execution or five hours**. If scope cannot be finished, leave a coherent runnable checkpoint, report exactly what remains, and propose a focused continuation.

## 6. Oracle connectivity and data integrity

Known environment:

- Oracle runs on the VPS in Docker container `oracle-bd2`.
- Oracle service/PDB: `FREEPDB1`.
- VPS Oracle endpoint: `127.0.0.1:1521` (not publicly exposed).
- Local Windows development typically connects through an SSH forward at `127.0.0.1:11521` to the VPS's `127.0.0.1:1521`.
- Configure the target **server-side**, using environment variables. Never hardcode passwords, SSH keys, or public IP addresses in source code.

Database rules:

- Authenticate against the real Oracle database using `python-oracledb` and verify session identity before displaying success.
- The initial release connects only to configured, approved database destinations; do not let unauthenticated visitors supply arbitrary hosts or ports.
- Use `USER_*` and other appropriate dictionary views to read metadata, subject to the authenticated user's privileges.
- The instructor's interpretation of **“system tables”** remains a documented clarification: dictionary views are not Oracle's internal base dictionary tables. Do not access undocumented `SYS` base tables to bypass this question.
- Use bind variables for SQL **values**. For dynamic table/column/schema **identifiers**, validate provenance and safely quote identifiers; they cannot be used as ordinary bind parameters.
- Never assume every Oracle user can inspect `DBA_*` views or administer tablespaces and users. Handle permission errors honestly.
- Prevent accidental destructive operations; require explicit confirmation for destructive administrative actions and use dedicated test objects for integration tests.
- Account for Oracle's DDL implicit commits; do not promise rollback behavior that Oracle does not provide.
- Restrict preview queries at the database layer: show at most 200 rows and fetch at most 201 only to determine whether additional rows exist.

## 7. Authentication, session security, and API safety

This application administers a database and must not be exposed as an unprotected public SQL console.

- Keep Oracle passwords out of URLs, client storage, logs, API responses, and source files. Do not commit `.env` files or private keys.
- Implement secure server-side web sessions. Store only an **opaque session ID** in an HttpOnly cookie; use `Secure` under production HTTPS, appropriate `SameSite`, expiration, and CSRF defense for cookie-authenticated state-changing endpoints.
- Authorize every protected API request on the server. Do not rely on the frontend hiding buttons as access control.
- Never use a single mutable Oracle connection shared across unrelated users. Isolate connections by session and serialize access to an individual connection where necessary.
- Release Oracle connections/cursors on logout, expiration, failures, and shutdown. Document any in-memory session limitations of a single-worker deployment.
- Apply appropriate timeouts, bounded query results, input validation, and basic login abuse protections.
- Do not expose stack traces, credentials, SQL containing secrets, or internal server details to end users. Retain sanitized diagnostics for developers.
- Use the authenticated Oracle user's permissions; do not silently escalate to `SYS`, `SYSTEM`, or `PDBADMIN`.
- Never expose Oracle's port or Uvicorn's internal port publicly. Use Nginx and HTTPS for production access.

## 8. Frontend and UX standards

Build a **functional, professional administrative interface**, not a promotional landing page.

- White/light surfaces, restrained blue accents, clean typography, consistent spacing, and accessible contrast.
- Simple, responsive layout with usable tables and horizontal scrolling for wide results.
- Every data view must handle loading, empty, success, and error states clearly.
- Prefer practical controls over decorative animations, gradients, large cards, or filler copy.
- Keep user-facing text entirely in English.
- Ensure buttons and navigation correspond only to implemented behavior. Disable unavailable operations rather than implying they work.
- Treat Oracle data as untrusted display content; render it safely, without injecting HTML or executable code.

## 9. VPS deployment and resource limits

The existing VPS is Ubuntu 24.04 on ARM64 (`aarch64`), with roughly **950 MiB RAM**, **2 GiB swap**, and limited disk space. Oracle has previously reported heavy swapping.

- Preserve the existing Oracle container and its data. **Never restart, recreate, remove, prune, or reconfigure it without explicit approval.**
- Build React assets on Windows or another build machine, not on the RAM-constrained VPS.
- In production, serve compiled static assets with Nginx; do not run Vite or a persistent Node.js server.
- Start FastAPI/Uvicorn with one worker and measure memory, CPU, and swap under representative use before increasing concurrency.
- Keep FastAPI bound to localhost behind Nginx. Keep Oracle bound to localhost.
- Do not change Azure network security rules, UFW, public DNS, TLS certificates, system services, or live deployments without explicit approval.
- Use HTTPS for externally accessible deployment. If a domain or certificate prerequisite is missing, report it instead of inventing a successful secure deployment.
- Provide documented startup, restart, log inspection, and safe redeployment procedures when the deployment batch is requested.

## 10. Verification and definition of done

For each implementation task:

1. Inspect the relevant repository files and project-plan acceptance criteria.
2. Implement the requested backend, frontend, and integration behavior.
3. Add or update focused tests, including important failure and authorization cases.
4. Run available Python checks/tests and frontend lint/tests/production build.
5. Fix failures caused by the changes and check for regressions.
6. Update `README.md`, `.env.example`, and `docs/PROJECT_PLAN.md` only where needed to reflect real commands, configuration, and progress.
7. Report tests that were not run and why.

Always distinguish these states:

- **Implemented:** code exists.
- **Locally tested:** relevant local tests/checks passed.
- **Live Oracle verified:** a real connection/operation against Oracle succeeded.
- **Deployed verified:** the production deployment was tested from an external browser.

A mock-based unit test does **not** prove live Oracle connectivity. An API route returning a sample response does **not** prove a feature works. Do not mark skipped tests as passed.

## 11. Codex task execution and reporting

When asked to implement a batch:

- Read `AGENTS.md`, `docs/PROJECT_PLAN.md`, and the current task prompt first.
- Inspect the existing code before editing and preserve the intended architecture.
- Implement actual functionality directly in the repo; do not return only a plan or Markdown notes.
- Work through a manageable sequence of code changes and tests. Avoid uncontrolled rewrites.
- Do not assume access to the VPS, SSH keys, Oracle credentials, GitHub remote, or approval for destructive actions unless explicitly provided.
- Prefer completing the highest-priority functionality in the requested scope if execution limits interrupt the batch.
- Leave the repo runnable where feasible; clearly identify blocked integrations and next steps.
- Do not create commits, push branches, change production infrastructure, or expose services unless the user explicitly requests the action.

End each task with a concise report containing:

1. **Implemented:** functionality and important files changed.
2. **Verified:** commands/tests actually run, with results.
3. **Not verified:** live Oracle or deployment checks still pending.
4. **Run instructions:** exact local commands and required non-secret environment settings.
5. **Remaining work:** incomplete acceptance criteria and blockers.

## 12. Scope of the final project

The completed project must eventually support authenticated Oracle connections and multiple authorized connection profiles; browsing tables, views, packages, procedures, functions, sequences, triggers, indexes, tablespaces, and users; creating tables and views visually; generating/exporting DDL; modifying objects through SQL; executing SELECT and DDL/DML scripts; appropriate privilege enforcement; and secure VPS deployment.

**This section is a long-term scope statement, not permission to implement all features in the current batch.** Follow `docs/PROJECT_PLAN.md` and the user's current task.
