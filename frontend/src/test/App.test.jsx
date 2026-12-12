import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App.jsx";

const session = {
  user: {
    username: "STUDENT",
    schema: "STUDENT",
    service: "FREEPDB1",
    database: "FREE",
  },
  csrf_token: "csrf-test",
  connected: true,
};
const detail = {
  table: "EMPLOYEES",
  columns: [
    {
      name: "ID",
      data_type: "NUMBER",
      nullable: false,
      position: 1,
      precision: 38,
      scale: 0,
    },
    {
      name: "NAME",
      data_type: "VARCHAR2",
      nullable: true,
      position: 2,
      char_length: 80,
      byte_length: 320,
      char_semantics: "C",
    },
  ],
  preview: {
    columns: ["ID", "NAME"],
    rows: [
      ["123456789012345678901234567890", "<img src=x onerror=alert(1)>"],
      ["2", null],
    ],
    limit: 200,
    has_more: false,
    cell_limit: 500,
    omitted_columns: 0,
  },
};
let handlers;
let fetchMock;

function response(data, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => data };
}

function deferred() {
  let resolve;
  const promise = new Promise((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

beforeEach(() => {
  handlers = {
    "/api/health": () => response({ status: "ok", oracle: "not_checked" }),
    "/api/config": () =>
      response({ database_label: "Oracle Database Free", service: "FREEPDB1" }),
    "/api/auth/me": () =>
      response(
        {
          error: { code: "session_expired", message: "Please connect again." },
        },
        401,
      ),
    "/api/auth/login": () => response(session),
    "/api/auth/logout": () => response({ logged_out: true }),
    "/api/tables": () => response({ tables: ["EMPLOYEES", "DEPARTMENTS"] }),
    "/api/tables/detail?name=EMPLOYEES": () => response(detail),
    "/api/tables/detail?name=DEPARTMENTS": () =>
      response({
        ...detail,
        table: "DEPARTMENTS",
        preview: { ...detail.preview, rows: [["99", "Engineering"]] },
      }),
  };
  fetchMock = vi.fn((path, options) => {
    const fixture =
      path === "/api/tables/browse"
        ? `/api/tables/detail?name=${JSON.parse(options.body).name}`
        : path;
    if (!handlers[fixture]) throw new Error(`Unexpected API request: ${path}`);
    return Promise.resolve(handlers[fixture](options));
  });
  vi.stubGlobal("fetch", fetchMock);
});

async function connect() {
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Oracle username"), "student");
  await user.type(screen.getByLabelText("Oracle password"), "password");
  await user.click(screen.getByRole("button", { name: "Connect to database" }));
  await screen.findByRole("button", { name: /EMPLOYEES/ });
  return user;
}

describe("workspace API integration", () => {
  it("clears the workspace when a different tab changes the Oracle session", async () => {
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables/detail?name=EMPLOYEES"] = () =>
      response(
        {
          error: {
            code: "session_changed",
            message: "The active Oracle session changed.",
          },
        },
        409,
      );
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /EMPLOYEES/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The active Oracle session changed.",
    );
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
    const call = fetchMock.mock.calls.find(
      ([path]) => path === "/api/tables/browse",
    );
    expect(call[1].headers["X-Session-Token"]).toBe("csrf-test");
    expect(call[1].headers["X-CSRF-Token"]).toBe("csrf-test");
    expect(
      screen.getByRole("button", { name: "Retry connection check" }),
    ).toBeInTheDocument();
  });
  it("connects, displays real API payloads safely, refreshes, and logs out with CSRF", async () => {
    render(<App />);
    const user = await connect();
    expect(screen.getByText("Connected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /EMPLOYEES/ }));
    expect(
      await screen.findByText("123456789012345678901234567890"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("<img src=x onerror=alert(1)>"),
    ).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText("NULL")).toBeInTheDocument();
    expect(screen.getByText("80 char")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Refresh table$/ }));
    await screen.findByText("123456789012345678901234567890");
    expect(
      fetchMock.mock.calls.filter(([path]) => path === "/api/tables/browse"),
    ).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: "Log out" }));
    expect(
      await screen.findByText("You have been logged out."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("123456789012345678901234567890"),
    ).not.toBeInTheDocument();
    const logout = fetchMock.mock.calls.find(
      ([path]) => path === "/api/auth/logout",
    );
    expect(logout[1].headers["X-CSRF-Token"]).toBe("csrf-test");
    expect(logout[1].credentials).toBe("same-origin");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("restores an authenticated session and handles an account with no tables", async () => {
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables"] = () => response({ tables: [] });
    render(<App />);
    expect(
      await screen.findByText("No tables belong to this Oracle account."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Oracle password")).not.toBeInTheDocument();
  });

  it("shows login progress and sanitized authentication errors without retaining the password", async () => {
    const pending = deferred();
    handlers["/api/auth/login"] = () => pending.promise;
    render(<App />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Oracle username"), "student");
    await user.type(screen.getByLabelText("Oracle password"), "password");
    await user.click(
      screen.getByRole("button", { name: "Connect to database" }),
    );
    expect(
      screen.getByRole("button", { name: "Connecting to Oracle…" }),
    ).toBeDisabled();
    expect(screen.getByLabelText("Oracle password")).toHaveValue("");
    await act(async () =>
      pending.resolve(
        response({ error: { message: "Oracle authentication failed." } }, 401),
      ),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Oracle authentication failed.",
    );
    expect(
      screen.getByRole("button", { name: "Connect to database" }),
    ).toBeEnabled();
  });

  it("shows empty rows, truncation, unsupported values, and the row limit indicator", async () => {
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables/detail?name=EMPLOYEES"] = () =>
      response({ ...detail, preview: { ...detail.preview, rows: [] } });
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /EMPLOYEES/ }));
    expect(
      await screen.findByText("This table has no rows"),
    ).toBeInTheDocument();
    handlers["/api/tables/detail?name=EMPLOYEES"] = () =>
      response({
        ...detail,
        preview: {
          ...detail.preview,
          has_more: true,
          rows: [
            [
              { kind: "unsupported", data_type: "BLOB" },
              { kind: "truncated", text: "long value" },
            ],
          ],
        },
      });
    await user.click(screen.getByRole("button", { name: /Refresh table$/ }));
    expect(
      await screen.findByText("[BLOB: preview unavailable]"),
    ).toBeInTheDocument();
    expect(screen.getByText(/\[truncated\]/)).toBeInTheDocument();
    expect(
      screen.getByText("Showing 200 rows. More rows are available."),
    ).toBeInTheDocument();
  });

  it("ignores late results when the user switches tables quickly", async () => {
    const old = deferred();
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables/detail?name=EMPLOYEES"] = () => old.promise;
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /EMPLOYEES/ }));
    expect(
      screen.getByText("Loading table structure and records…"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /DEPARTMENTS/ }));
    await screen.findByText("Engineering");
    await act(async () => old.resolve(response(detail)));
    expect(
      screen.getByRole("heading", { name: "DEPARTMENTS" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("123456789012345678901234567890"),
    ).not.toBeInTheDocument();
  });

  it("discards a pending preview during logout", async () => {
    const old = deferred();
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables/detail?name=EMPLOYEES"] = () => old.promise;
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /EMPLOYEES/ }));
    await user.click(screen.getByRole("button", { name: "Log out" }));
    await screen.findByLabelText("Oracle username");
    await act(async () => old.resolve(response(detail)));
    expect(
      screen.queryByText("123456789012345678901234567890"),
    ).not.toBeInTheDocument();
  });

  it("clears private content on session expiration", async () => {
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables/detail?name=EMPLOYEES"] = () =>
      response(
        {
          error: {
            code: "session_expired",
            message: "Your session has ended.",
          },
        },
        401,
      );
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /EMPLOYEES/ }));
    expect(
      await screen.findByText("Your session has ended."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Oracle password")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /DEPARTMENTS/ }),
    ).not.toBeInTheDocument();
  });

  it("handles dropped tables and refreshes the list without stale details", async () => {
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables/detail?name=EMPLOYEES"] = () =>
      response({ error: { message: "The table is unavailable." } }, 404);
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /EMPLOYEES/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The table is unavailable.",
    );
    handlers["/api/tables"] = () => response({ tables: ["DEPARTMENTS"] });
    await user.click(
      screen.getByRole("button", { name: "Refresh table list" }),
    );
    await screen.findByRole("button", { name: /DEPARTMENTS/ });
    expect(
      screen.queryByRole("heading", { name: "EMPLOYEES" }),
    ).not.toBeInTheDocument();
  });

  it("filters names and reports a table-list error honestly", async () => {
    handlers["/api/auth/me"] = () => response(session);
    render(<App />);
    const user = userEvent.setup();
    await screen.findByRole("button", { name: /EMPLOYEES/ });
    await user.type(screen.getByLabelText("Filter tables"), "missing");
    expect(
      screen.getByText("No tables match your filter."),
    ).toBeInTheDocument();
    handlers["/api/tables"] = () =>
      response({ error: { message: "Permission denied." } }, 403);
    await user.click(
      screen.getByRole("button", { name: "Refresh table list" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Permission denied.",
    );
  });

  it("provides a retry when the API is unavailable", async () => {
    handlers["/api/health"] = () => {
      throw new TypeError("Network failure");
    };
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Cannot reach the API.",
    );
    handlers["/api/health"] = () => response({ status: "ok" });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Retry connection check" }));
    expect(await screen.findByLabelText("Oracle username")).toBeInTheDocument();
  });

  it("does not claim logout succeeded when the request fails", async () => {
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/auth/logout"] = () => {
      throw new TypeError("Network failure");
    };
    render(<App />);
    await screen.findByRole("button", { name: /EMPLOYEES/ });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Log out" }));
    expect(
      await screen.findByRole("button", { name: "Retry log out" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("You have been logged out."),
    ).not.toBeInTheDocument();
  });

  it("shows the table-list loading state", async () => {
    const pending = deferred();
    handlers["/api/auth/me"] = () => response(session);
    handlers["/api/tables"] = () => pending.promise;
    render(<App />);
    const sidebar = await screen.findByRole("complementary");
    expect(within(sidebar).getByRole("status")).toHaveTextContent(
      "Loading tables…",
    );
    await act(async () => pending.resolve(response({ tables: [] })));
    await waitFor(() =>
      expect(within(sidebar).queryByRole("status")).not.toBeInTheDocument(),
    );
  });
});
