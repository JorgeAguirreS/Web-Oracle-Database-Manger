import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import App from "../App.jsx";

const session = {
  user: {
    username: "STUDENT",
    schema: "STUDENT",
    service: "FREEPDB1",
    database: "FREE",
  },
  csrf_token: "batch2-csrf",
};
const response = (data, status = 200) => ({
  ok: status < 400,
  status,
  json: async () => data,
});
const completed = (pending = false) => ({
  completed: true,
  results: [
    {
      index: 1,
      line: 1,
      kind: "dml",
      success: true,
      row_count: 2,
      elapsed_ms: 12,
    },
  ],
  statement_count: 1,
  transaction_pending: pending,
});
let handlers;
let fetchMock;

beforeEach(() => {
  handlers = {
    "/api/health": () => response({ status: "ok" }),
    "/api/config": () => response({ service: "FREEPDB1" }),
    "/api/auth/me": () => response(session),
    "/api/auth/logout": () => response({ logged_out: true }),
    "/api/tables": () => response({ tables: ["EXAMPLE"] }),
    "/api/sql/transaction": (options) =>
      response(
        options.method === "POST"
          ? {
              transaction_pending: false,
              action: JSON.parse(options.body).action,
            }
          : { transaction_pending: false },
      ),
    "/api/sql/prepare": () =>
      response({
        requires_confirmation: true,
        statements: [{ index: 1, kind: "dml", line: 1 }],
        warning: "DDL commits earlier pending changes.",
      }),
    "/api/sql/execute": () => response(completed(true)),
    "/api/objects/preview": () =>
      response({
        sql: 'CREATE TABLE "NEW_TABLE" ("ID" NUMBER NOT NULL, PRIMARY KEY ("ID"));',
        warning: "DDL commits earlier pending changes.",
      }),
    "/api/objects/create": () => response(completed()),
    "/api/objects": () =>
      response({
        objects: [
          { kind: "TABLE", name: "EXAMPLE" },
          { kind: "VIEW", name: "MY_VIEW" },
        ],
      }),
    "/api/objects/ddl?name=EXAMPLE&kind=TABLE": () =>
      response({
        name: "EXAMPLE",
        kind: "TABLE",
        sql: 'CREATE TABLE "EXAMPLE" ("ID" NUMBER);',
        source: "Oracle dictionary views",
        notes: ["Logical creation DDL."],
      }),
  };
  fetchMock = vi.fn((path, options) => {
    if (!handlers[path]) throw new Error(`Unexpected test API request ${path}`);
    return Promise.resolve(handlers[path](options));
  });
  vi.stubGlobal("fetch", fetchMock);
});

async function open(label) {
  render(<App />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: label }));
  return user;
}

it("reviews mutations, sends both session protections, displays results, and rolls back explicitly", async () => {
  const user = await open("SQL editor");
  fireEvent.change(screen.getByLabelText("SQL statement or script"), {
    target: { value: "DELETE FROM EXAMPLE" },
  });
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  const dialog = await screen.findByRole("alertdialog");
  expect(
    fetchMock.mock.calls.some(([path]) => path === "/api/sql/execute"),
  ).toBe(false);
  expect(dialog).toHaveTextContent("DELETE FROM EXAMPLE");
  await user.click(
    within(dialog).getByRole("button", { name: "Confirm execution" }),
  );
  expect(await screen.findByText("2 rows affected.")).toBeInTheDocument();
  const execution = fetchMock.mock.calls.find(
    ([path]) => path === "/api/sql/execute",
  );
  expect(JSON.parse(execution[1].body).confirmed).toBe(true);
  expect(execution[1].headers["X-CSRF-Token"]).toBe("batch2-csrf");
  expect(execution[1].headers["X-Session-Token"]).toBe("batch2-csrf");
  await user.click(screen.getByRole("button", { name: "Roll back" }));
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Confirm execution",
    }),
  );
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Commit" })).toBeDisabled(),
  );
  expect(
    fetchMock.mock.calls.some(
      ([path, options]) =>
        path === "/api/sql/transaction" && options.body?.includes('"rollback"'),
    ),
  ).toBe(true);
});

it("canceling confirmation executes nothing and changed SQL needs a new review", async () => {
  const user = await open("SQL editor");
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Cancel",
    }),
  );
  expect(
    fetchMock.mock.calls.some(([path]) => path === "/api/sql/execute"),
  ).toBe(false);
  fireEvent.change(screen.getByLabelText("SQL statement or script"), {
    target: { value: "DROP TABLE EXAMPLE" },
  });
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  expect(await screen.findByRole("alertdialog")).toHaveTextContent(
    "DROP TABLE EXAMPLE",
  );
});

it("validates bind JSON and displays statement errors without discarding earlier results", async () => {
  handlers["/api/sql/execute"] = () =>
    response({
      ...completed(true),
      completed: false,
      statement_count: 3,
      results: [
        completed().results[0],
        {
          index: 2,
          line: 2,
          kind: "dml",
          elapsed_ms: 1,
          error: {
            code: "ORA-00001",
            message: "A unique value already exists.",
            offset: 0,
          },
        },
      ],
    });
  const user = await open("SQL editor");
  await user.click(screen.getByText("Bind values and script syntax"));
  fireEvent.change(screen.getByLabelText("Bind values (JSON)"), {
    target: { value: "broken" },
  });
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("JSON object");
  expect(
    fetchMock.mock.calls.some(([path]) => path === "/api/sql/prepare"),
  ).toBe(false);
  fireEvent.change(screen.getByLabelText("Bind values (JSON)"), {
    target: { value: "{}" },
  });
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Confirm execution",
    }),
  );
  expect(await screen.findByText("Execution stopped")).toBeInTheDocument();
  expect(screen.getByText("2 rows affected.")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("ORA-00001");
});

it("creates a table only from the current validated preview and refreshes its explorer", async () => {
  const user = await open("Create table");
  await user.type(screen.getByLabelText("Table name"), "new_table");
  await user.type(screen.getByLabelText("Column 1 name"), "id");
  await user.selectOptions(screen.getByLabelText("Column 1 type"), "NUMBER");
  await user.click(screen.getByLabelText("Column 1 primary key"));
  await user.click(screen.getByRole("button", { name: "Preview SQL" }));
  await screen.findByRole("heading", { name: "SQL preview" });
  fireEvent.change(screen.getByLabelText("Table name"), {
    target: { value: "edited_table" },
  });
  expect(
    screen.queryByRole("heading", { name: "SQL preview" }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Preview SQL" }));
  const form = screen.getByRole("region", { name: "Create table" });
  await user.click(
    await within(form).findByRole("button", { name: "Create table" }),
  );
  expect(
    fetchMock.mock.calls.some(([path]) => path === "/api/objects/create"),
  ).toBe(false);
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Confirm execution",
    }),
  );
  await screen.findByText("Execution completed");
  const create = fetchMock.mock.calls.find(
    ([path]) => path === "/api/objects/create",
  );
  expect(JSON.parse(create[1].body)).toMatchObject({
    name: "edited_table",
    confirmed: true,
    columns: [{ name: "id", data_type: "NUMBER", primary_key: true }],
  });
  await waitFor(() =>
    expect(
      fetchMock.mock.calls.filter(([path]) => path === "/api/tables").length,
    ).toBe(2),
  );
});

it("sends a visual view SELECT definition to the server for preview", async () => {
  const user = await open("Create view");
  await user.type(screen.getByLabelText("View name"), "my_view");
  fireEvent.change(screen.getByLabelText("View SELECT definition"), {
    target: { value: "SELECT id FROM EXAMPLE" },
  });
  await user.click(screen.getByRole("button", { name: "Preview SQL" }));
  await screen.findByRole("heading", { name: "SQL preview" });
  const call = fetchMock.mock.calls.find(
    ([path]) => path === "/api/objects/preview",
  );
  expect(JSON.parse(call[1].body)).toEqual({
    kind: "view",
    name: "my_view",
    select_sql: "SELECT id FROM EXAMPLE",
  });
});

it("edits, copies, exports real DDL and moves the edited text to the SQL editor", async () => {
  const user = await open("DDL tools");
  await screen.findByRole("option", { name: "TABLE · EXAMPLE" });
  await user.selectOptions(screen.getByLabelText("Object"), "TABLE:EXAMPLE");
  const field = await screen.findByLabelText("Creation DDL");
  expect(field.value).toContain('CREATE TABLE "EXAMPLE"');
  const edited = 'ALTER TABLE "EXAMPLE" ADD ("LABEL" VARCHAR2(20));';
  fireEvent.change(field, { target: { value: edited } });
  const copy = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
  await user.click(screen.getByRole("button", { name: "Copy DDL" }));
  expect(copy).toHaveBeenCalledWith(edited);
  const createUrl = vi.fn(() => "blob:test");
  const revoke = vi.fn();
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = createUrl;
      static revokeObjectURL = revoke;
    },
  );
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});
  await user.click(screen.getByRole("button", { name: "Export .sql" }));
  expect(createUrl).toHaveBeenCalled();
  expect(click).toHaveBeenCalledOnce();
  expect(createUrl.mock.calls[0][0]).toBeInstanceOf(Blob);
  await user.click(screen.getByRole("button", { name: "Edit in SQL editor" }));
  expect(screen.getByLabelText("SQL statement or script")).toHaveValue(edited);
  click.mockRestore();
  copy.mockRestore();
});

it("confirms logout when an uncommitted transaction was restored", async () => {
  handlers["/api/auth/me"] = () =>
    response({ ...session, transaction_pending: true });
  render(<App />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Log out" }));
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog).toHaveTextContent("roll back uncommitted changes");
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(
    fetchMock.mock.calls.some(([path]) => path === "/api/auth/logout"),
  ).toBe(false);
});

it("ignores an older transaction status response after a write completes", async () => {
  let resolveStatus;
  handlers["/api/sql/transaction"] = () =>
    new Promise((resolve) => {
      resolveStatus = resolve;
    });
  const user = await open("SQL editor");
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Confirm execution",
    }),
  );
  await screen.findByText("2 rows affected.");
  expect(screen.getByRole("button", { name: "Commit" })).toBeEnabled();
  await act(async () =>
    resolveStatus(response({ transaction_pending: false })),
  );
  expect(screen.getByRole("button", { name: "Commit" })).toBeEnabled();
});

it("does not retry a lost mutation response and reports an unknown outcome", async () => {
  handlers["/api/sql/execute"] = () => {
    throw new Error("Network interrupted");
  };
  const user = await open("SQL editor");
  await user.click(screen.getByRole("button", { name: "Run SQL" }));
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Confirm execution",
    }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Execution outcome is unknown",
  );
  expect(screen.getByRole("button", { name: "Commit" })).toBeDisabled();
  expect(
    fetchMock.mock.calls.filter(([path]) => path === "/api/sql/execute"),
  ).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Log out" }));
  expect(await screen.findByRole("alertdialog")).toHaveTextContent(
    "uncommitted changes",
  );
});
