# AGENTS.md — Oracle Database Manager

## 1. Project overview

Oracle Database Manager is a university project for Database Theory II.

The objective is to develop a web-based database administration tool for Oracle Database, deployed on an Ubuntu VPS hosted in Microsoft Azure.

This is a long-term project. All implementations must be production-oriented, maintainable, and designed to support future development.

Do not create disposable prototypes or isolated demonstrations that will need to be rewritten.

## 2. Technology stack

The project uses:

- Frontend: React, Vite, JavaScript.
- Backend: Python, FastAPI.
- Database driver: python-oracledb in Thin mode.
- Database: Oracle Database Free.
- Web server: Nginx.
- ASGI server: Uvicorn.
- Hosting: Microsoft Azure VPS running Ubuntu.
- Version control: Git and GitHub.

Do not introduce additional frameworks, databases, ORMs, or infrastructure services without a clear technical reason.

## 3. Project structure

Maintain the following organization:

- `frontend/` — React application.
- `backend/` — FastAPI application, Oracle connections, metadata queries, and business logic.
- `deploy/` — Deployment configurations.
- `docs/` — Technical documentation.

Keep frontend and backend concerns separate.

Do not place SQL queries directly inside React components or API route handlers.

## 4. Database requirements

Oracle Database is the only supported database engine.

Use python-oracledb to communicate directly with Oracle.

Use native SQL and Oracle's data dictionary to retrieve metadata.

Do not use:

- SQLAlchemy or other ORMs.
- information_schema.
- Existing database administration frameworks that replace the required SQL implementation.

Support Oracle-specific behavior and document relevant limitations.

Database operations must respect the authenticated Oracle user's privileges.

## 5. Development methodology

Develop the application incrementally, completing one functional module before starting another.

A module is complete only when:

1. Its backend implementation works.
2. Its frontend implementation works.
3. Frontend and backend communicate correctly.
4. Errors and empty states are handled.
5. Relevant tests are implemented and executed.
6. Existing functionality remains operational.

Do not build multiple partially implemented modules.

Do not introduce fake functionality, placeholder buttons, mocked production data, or simulated successful connections.

Tests may use mocks where appropriate, but production functionality must use actual integrations.

## 6. Code quality

- Write readable and maintainable code.
- Use meaningful names for functions, classes, and variables.
- Keep functions focused on a single responsibility.
- Avoid unnecessary abstractions and overengineering.
- Separate UI, API, business logic, and database access.
- Reuse existing utilities where appropriate.
- Do not duplicate SQL queries or business logic.
- Use consistent formatting.
- Add comments only when they clarify non-obvious behavior.

Prioritize correctness and simplicity over complexity.

## 7. Frontend guidelines

Use a clean, professional administrative interface.

Visual preferences:

- White backgrounds.
- Blue accents.
- Consistent typography.
- Clear navigation.
- Simple and functional layouts.
- Responsive design.

Avoid excessive animations, gradients, decorative elements, and flashy dashboard designs.

Every visible button and interactive control must have a functional purpose.

Always provide meaningful loading, success, empty, and error states.

## 8. Backend and API guidelines

Use FastAPI with clearly organized routes, services, and repositories.

- Validate incoming data.
- Return consistent API responses.
- Handle database errors correctly.
- Avoid exposing internal exception details to end users.
- Keep database access separate from HTTP handling.
- Use appropriate connection and request timeouts.
- Ensure operations are compatible with the VPS's limited resources.

Never use a single global Oracle connection shared unsafely across users.

## 9. Security

- Never hardcode passwords, tokens, or private keys.
- Never commit secrets to Git.
- Use environment variables for deployment configuration.
- Protect authentication and session handling.
- Do not expose Oracle's port directly to the internet.
- Do not expose database credentials in frontend code.
- Validate and authorize database operations.
- Use parameterized SQL for values.
- Validate and safely handle dynamic SQL identifiers.
- Require authentication and appropriate authorization for administrative API endpoints.
- Use HTTPS for deployed access.

## 10. VPS deployment constraints

The application will be deployed on an existing Ubuntu VPS hosted in Azure.

Oracle Database Free already runs in Docker on this VPS.

The VPS has limited memory and may experience significant swap usage.

Therefore:

- Minimize memory consumption.
- Avoid unnecessary background services.
- Do not assume additional RAM is available.
- Prefer a single backend worker initially.
- Serve compiled frontend assets through Nginx.
- Do not run Vite's development server in production.
- Do not modify or recreate the existing Oracle container without explicit approval.
- Do not alter firewall rules, database configuration, or deployed services without explicit approval.

Deployment must preserve the existing Oracle installation and data.

## 11. Testing and verification

After implementing a module:

1. Run relevant frontend checks.
2. Run relevant backend tests.
3. Verify API behavior.
4. Check for syntax and import errors.
5. Verify that previously completed modules still work.
6. Document tests that could not be performed.

Never claim that an Oracle integration has been successfully tested unless an actual connection was established.

## 12. Working with Codex

When receiving a development task:

1. Inspect the existing repository and relevant documentation.
2. Identify the requested module and its dependencies.
3. Implement the requested functionality directly in the codebase.
4. Create or update relevant tests.
5. Run available checks and fix detected problems.
6. Update documentation when necessary.
7. Summarize the files changed, functionality implemented, tests executed, and remaining limitations.

Do not stop after producing a Markdown plan when implementation has been requested.

Do not create unnecessary documentation files.

Do not implement unrelated features.

Do not modify working modules without a justified reason.

Ask for clarification only when essential requirements are missing or when an operation could be destructive.

## 13. Final project scope

The completed application must eventually support:

- Oracle authentication and multiple connection configurations.
- Exploration of tables and views.
- Packages, stored procedures, and functions.
- Sequences, triggers, and indexes.
- Tablespaces and users.
- Visual creation of tables and views.
- DDL generation and export.
- Object modification through SQL.
- SQL query execution.
- DDL and DML script execution.
- Error handling and secure session management.

These are the final requirements, not instructions to implement everything at once.

Only implement the functionality explicitly requested in the current development task.