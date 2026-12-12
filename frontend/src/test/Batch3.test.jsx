import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import App from "../App.jsx";
import { csvField, resultCsv } from "../csv.js";
import { highlightSql } from "../sqlHighlight.js";

const destinations = [
  { id: "primary", label: "Primary", service: "PDB1" },
  { id: "secondary", label: "Secondary", service: "PDB2" },
];
const session = {
  user: {
    username: "STUDENT",
    schema: "STUDENT",
    service: "PDB1",
    database: "FREE",
  },
  destination: destinations[0],
  csrf_token: "old-csrf",
  transaction_pending: false,
};
const profile = {
  id: "1".repeat(32),
  label: "Saved target",
  destination_id: "secondary",
  available: true,
  revision: 1,
};
const response = (data, status = 200) => ({
  ok: status < 400,
  status,
  json: async () => data,
});
let handlers;
let fetchMock;

beforeEach(() => {
  handlers = {
    "/api/health": () => response({ status: "ok" }),
    "/api/config": () =>
      response({ database_label: "Primary", service: "PDB1", destinations }),
    "/api/auth/me": () => response(session),
    "/api/auth/logout": () => response({ logged_out: true }),
    "/api/tables": () => response({ tables: ["EXAMPLE"] }),
    "/api/sql/transaction": () => response({ transaction_pending: false }),
    "/api/profiles": (options) =>
      response(
        options.method === "POST"
          ? profile
          : { profiles: [profile], destinations },
      ),
    [`/api/profiles/${profile.id}`]: (options) =>
      response(
        options.method === "DELETE"
          ? { deleted: true }
          : { ...profile, revision: 2 },
      ),
    "/api/auth/switch": () =>
      response({
        ...session,
        user: {
          ...session.user,
          username: "SECOND_USER",
          schema: "SECOND_USER",
          service: "PDB2",
        },
        destination: destinations[1],
        csrf_token: "new-csrf",
      }),
    "/api/catalog/views": () =>
      response({
        items: [{ name: "V_SAMPLE", owner: "STUDENT", status: "VALID" }],
        limit: 100,
        offset: 0,
        has_more: false,
        source: "ALL_OBJECTS",
        notice: "Owned schema objects.",
      }),
    "/api/catalog/views/detail": () =>
      response({
        name: "V_SAMPLE",
        category: "views",
        properties: { Name: "V_SAMPLE", Status: "VALID" },
        notes: [],
        sections: [],
        definition: "SELECT '<img src=x>' AS label FROM dual",
      }),
    "/api/catalog/views/preview": () =>
      response({
        preview: {
          columns: ["LABEL"],
          rows: [["<img src=x>"]],
          has_more: false,
          omitted_columns: 0,
        },
      }),
    "/api/catalog/users": () =>
      response({
        items: [{ name: "USER_A", owner: "USER_A", status: null }],
        limit: 100,
        offset: 0,
        has_more: false,
        source: "ALL_USERS",
        restricted: true,
        notice: "Only basic user identities are visible.",
      }),
    "/api/objects/preview": () =>
      response({
        sql: 'CREATE TABLE "T" ("A" NUMBER, "B" VARCHAR2(30));',
        warning: "DDL commits pending work.",
      }),
  };
  fetchMock = vi.fn((path, options) => {
    const name = new URL(path, "http://test").pathname;
    if (!handlers[name]) throw new Error(`Unexpected test API path ${name}`);
    return Promise.resolve(
      handlers[name](options, new URL(path, "http://test").searchParams),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
});

async function open(name) {
  render(<App />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name, exact: true }));
  return user;
}

it("colors Oracle quoting, comments and binds without changing or interpreting SQL", () => {
  const sql =
    "SELECT nq'[x;--<script>]' AS \"Mixed\", :id, 1.2e-4 FROM dual; -- note\n/* comment */";
  const tokens = highlightSql(sql);
  expect(tokens.map((t) => t.text).join("")).toBe(sql);
  expect(
    tokens.some((t) => t.kind === "string" && t.text.includes("<script>")),
  ).toBe(true);
  expect(tokens.some((t) => t.kind === "bind" && t.text === ":id")).toBe(true);
  expect(
    tokens.some((t) => t.kind === "comment" && t.text.includes("note")),
  ).toBe(true);
});

it("keeps the highlighted editor accessible and SQL text inert", async () => {
  await open("SQL editor");
  const sql = "SELECT '<img src=x onerror=alert(1)>' FROM dual";
  fireEvent.change(screen.getByLabelText("SQL statement or script"), {
    target: { value: sql },
  });
  expect(screen.getByLabelText("SQL statement or script")).toHaveValue(sql);
  expect(
    document.querySelector(".highlight-editor .sql-keyword"),
  ).toHaveTextContent("SELECT");
  expect(document.querySelector("img")).toBeNull();
});

it("exports bounded result cells as quoted CSV with formula protection and explicit truncation", () => {
  const csv = resultCsv({
    columns: ["NAME", "VALUE"],
    rows: [
      ["one, two", 'say "hello"\nnext'],
      [null, { kind: "truncated", text: "prefix" }],
      ["=HYPERLINK(1)", "  +2"],
      ["@SUM(1)", "-3"],
    ],
  });
  expect(csv.startsWith('\uFEFF"NAME","VALUE"\r\n')).toBe(true);
  expect(csv).toContain('"one, two","say ""hello""\nnext"');
  expect(csv).toContain('"\\N","prefix … [truncated]"');
  expect(csv).toContain('"\'=HYPERLINK(1)"');
  expect(csvField("\t=1")).toBe('"\'\t=1"');
  expect(csvField("plain")).toBe('"plain"');
});

it("reorders columns with their definitions and invalidates an older SQL preview", async () => {
  const user = await open("Create table");
  await user.type(screen.getByLabelText("Table name"), "t");
  await user.type(screen.getByLabelText("Column 1 name"), "a");
  await user.selectOptions(screen.getByLabelText("Column 1 type"), "NUMBER");
  await user.click(screen.getByLabelText("Column 1 primary key"));
  await user.click(screen.getByRole("button", { name: "Add column" }));
  await user.type(screen.getByLabelText("Column 2 name"), "b");
  await user.click(screen.getByRole("button", { name: "Preview SQL" }));
  await screen.findByRole("heading", { name: "SQL preview" });
  await user.click(screen.getByRole("button", { name: "Move column 2 up" }));
  expect(
    screen.queryByRole("heading", { name: "SQL preview" }),
  ).not.toBeInTheDocument();
  expect(screen.getByLabelText("Column 1 name")).toHaveValue("b");
  expect(screen.getByLabelText("Column 2 primary key")).toBeChecked();
  expect(
    screen.getByRole("button", { name: "Move column 1 up" }),
  ).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Preview SQL" }));
  await screen.findByRole("heading", { name: "SQL preview" });
  const request = fetchMock.mock.calls
    .filter(([path]) => path === "/api/objects/preview")
    .at(-1);
  expect(JSON.parse(request[1].body).columns.map((c) => c.name)).toEqual([
    "b",
    "a",
  ]);
});

it("loads actual object sections and bounded view data, then shows permission-limited users", async () => {
  const user = await open("Object explorer");
  await user.click(await screen.findByRole("button", { name: "V_SAMPLE" }));
  expect(
    await screen.findByRole("heading", { name: "View SELECT definition" }),
  ).toBeInTheDocument();
  expect(document.querySelector("img")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Preview view data" }));
  expect(
    await screen.findByRole("region", { name: "View records" }),
  ).toHaveTextContent("<img src=x>");
  await user.selectOptions(screen.getByLabelText("Object category"), "users");
  expect(
    await screen.findByText(/Only basic user identities/),
  ).toHaveTextContent("ALL_USERS");
  expect(
    screen.queryByRole("region", { name: "Object details" }),
  ).not.toBeInTheDocument();
  expect(screen.getByText("Not reported")).toBeInTheDocument();
  const request = fetchMock.mock.calls.find(([path]) =>
    path.startsWith("/api/catalog/views/detail?"),
  );
  expect(request[1].headers["X-Session-Token"]).toBe("old-csrf");
});

it("creates, edits, and confirms deletion of private profiles with session and CSRF binding", async () => {
  const user = await open("Connections");
  await screen.findByRole("cell", { name: "Saved target" });
  await user.type(screen.getByLabelText("Profile label"), "New bookmark");
  await user.selectOptions(
    screen.getByLabelText("Approved destination"),
    "secondary",
  );
  await user.click(screen.getByRole("button", { name: "Save profile" }));
  await screen.findByText("Profile saved.");
  const creation = fetchMock.mock.calls.find(
    ([path, options]) => path === "/api/profiles" && options.method === "POST",
  );
  expect(JSON.parse(creation[1].body)).toEqual({
    label: "New bookmark",
    destination_id: "secondary",
  });
  expect(creation[1].headers["X-CSRF-Token"]).toBe("old-csrf");
  await user.click(
    await screen.findByRole("button", { name: "Edit profile Saved target" }),
  );
  await user.click(screen.getByRole("button", { name: "Save profile" }));
  await waitFor(() =>
    expect(
      fetchMock.mock.calls.some(([, options]) => options.method === "PUT"),
    ).toBe(true),
  );
  await user.click(
    await screen.findByRole("button", { name: "Delete profile Saved target" }),
  );
  expect(
    fetchMock.mock.calls.some(([, options]) => options.method === "DELETE"),
  ).toBe(false);
  await user.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Confirm execution",
    }),
  );
  await screen.findByText("Profile deleted. Active connections are unchanged.");
});

it("keeps the active workspace after failed switch authentication and clears the submitted password", async () => {
  handlers["/api/auth/switch"] = () =>
    response(
      {
        error: {
          code: "authentication_failed",
          message: "Oracle authentication failed.",
        },
      },
      401,
    );
  const user = await open("Connections");
  await screen.findByLabelText("New connection password");
  await user.type(
    screen.getByLabelText("New connection password"),
    "test-secret",
  );
  await user.click(screen.getByLabelText(/I confirm replacing/));
  await user.click(
    screen.getByRole("button", { name: "Authenticate and switch" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "previous connection is still active",
  );
  expect(screen.getByText("Connected")).toBeInTheDocument();
  expect(screen.getByLabelText("New connection password")).toHaveValue("");
});

it("rotates the workspace after a switch and removes old SQL buffers", async () => {
  const user = await open("SQL editor");
  fireEvent.change(screen.getByLabelText("SQL statement or script"), {
    target: { value: "old private SQL" },
  });
  await user.click(screen.getByRole("button", { name: "Connections" }));
  await screen.findByLabelText("New connection password");
  await user.selectOptions(
    screen.getByLabelText("Connection target"),
    `profile:${profile.id}`,
  );
  await user.type(
    screen.getByLabelText("New connection password"),
    "test-secret",
  );
  await user.click(screen.getByLabelText(/I confirm replacing/));
  await user.click(
    screen.getByRole("button", { name: "Authenticate and switch" }),
  );
  await screen.findByText(
    "Connection switched. The previous workspace was cleared.",
  );
  expect(screen.getAllByText("SECOND_USER").length).toBeGreaterThan(0);
  await user.click(screen.getByRole("button", { name: "SQL editor" }));
  expect(screen.getByLabelText("SQL statement or script")).not.toHaveValue(
    "old private SQL",
  );
  const newRequest = fetchMock.mock.calls
    .filter(([path]) => path === "/api/tables")
    .at(-1);
  expect(newRequest[1].headers["X-Session-Token"]).toBe("new-csrf");
  const switching = fetchMock.mock.calls.find(
    ([path]) => path === "/api/auth/switch",
  );
  expect(JSON.parse(switching[1].body).profile_revision).toBe(1);
});

it("prevents switching with unresolved transactions", async () => {
  handlers["/api/auth/me"] = () =>
    response({ ...session, transaction_pending: true });
  await open("Connections");
  expect(
    await screen.findByRole("button", { name: "Authenticate and switch" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Open transaction controls" }),
  ).toBeEnabled();
});

it("selects only operator-approved destinations at login", async () => {
  handlers["/api/auth/me"] = () =>
    response({ error: { code: "session_expired", message: "Connect" } }, 401);
  handlers["/api/auth/login"] = () => response(session);
  render(<App />);
  const user = userEvent.setup();
  await user.selectOptions(
    await screen.findByLabelText("Approved connection"),
    "secondary",
  );
  await user.type(screen.getByLabelText("Oracle username"), "student");
  await user.type(screen.getByLabelText("Oracle password"), "test-secret");
  await user.click(screen.getByRole("button", { name: "Connect to database" }));
  await screen.findByText("Connected");
  const login = fetchMock.mock.calls.find(
    ([path]) => path === "/api/auth/login",
  );
  expect(JSON.parse(login[1].body).destination_id).toBe("secondary");
  expect(JSON.parse(login[1].body)).not.toHaveProperty("host");
  expect(localStorage.length).toBe(0);
});
