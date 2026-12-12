// Real HTTP/Oracle operations, with a jsdom-only cookie transport and disposable objects.
import { env } from "node:process";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { expect, it, vi } from "vitest";
import App from "../App.jsx";

it.skipIf(env.ORACLE_LIVE_WRITE_TESTS !== "1")(
  "React Batch 2 creation, SQL, transactions, DDL, refresh and logout against Oracle",
  async () => {
    const username = env.ORACLE_TEST_USERNAME;
    const password = env.ORACLE_TEST_PASSWORD;
    if (!username || !password)
      throw new Error("Authorized live-test credentials are required.");
    const origin = env.ORACLE_TEST_WEB_ORIGIN || "http://127.0.0.1:5173";
    const prefix = `ODM_UI_${crypto.randomUUID().replaceAll("-", "").slice(0, 12).toUpperCase()}`;
    const table = `${prefix}_T`;
    const view = `${prefix}_V`;
    const nativeFetch = globalThis.fetch;
    let cookie = "";
    let csrf = "";
    let owned = false;
    let removed = false;
    const calls = [];
    let lastExecution;
    let lastCreation;
    const originalClipboard = Object.getOwnPropertyDescriptor(
      navigator,
      "clipboard",
    );
    const copy = vi.fn().mockResolvedValue();
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: copy },
    });
    const exported = [];
    const createUrl = vi.fn((blob) => {
      exported.push(blob);
      return "blob:live-ddl";
    });
    vi.stubGlobal(
      "URL",
      class extends URL {
        static createObjectURL = createUrl;
        static revokeObjectURL = vi.fn();
      },
    );
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    async function transport(path, options = {}) {
      const response = await nativeFetch(new URL(path, origin), {
        ...options,
        headers: {
          ...options.headers,
          Origin: origin,
          ...(cookie ? { Cookie: cookie } : {}),
        },
      });
      const setCookie = response.headers.get("set-cookie");
      if (setCookie)
        cookie = /Max-Age=0/i.test(setCookie) ? "" : setCookie.split(";")[0];
      if (path === "/api/auth/login" && response.ok)
        csrf = (await response.clone().json()).csrf_token;
      if (path === "/api/sql/execute" && response.ok)
        lastExecution = await response.clone().json();
      if (path === "/api/objects/create" && response.ok)
        lastCreation = await response.clone().json();
      calls.push({ path: String(path), status: response.status });
      return response;
    }
    vi.stubGlobal("fetch", transport);
    const until = (check) =>
      waitFor(check, {
        timeout: 70000,
        onTimeout: () =>
          new Error(
            "Live UI condition failed. No live DOM or credentials are included in this diagnostic.",
          ),
      });
    const count = (path) =>
      calls.filter((call) => call.path === path && call.status === 200).length;
    const click = (name) =>
      fireEvent.click(screen.getByRole("button", { name, exact: true }));
    const change = (label, value) =>
      fireEvent.change(screen.getByLabelText(label), { target: { value } });

    async function confirm() {
      await until(() =>
        expect(Boolean(screen.queryByRole("alertdialog"))).toBe(true),
      );
      fireEvent.click(
        within(screen.getByRole("alertdialog")).getByRole("button", {
          name: "Confirm execution",
        }),
      );
    }
    async function execute(sql, confirmed = true) {
      click("SQL editor");
      change("SQL statement or script", sql);
      const before = count("/api/sql/execute");
      click("Run SQL");
      if (confirmed) await confirm();
      await until(() => expect(count("/api/sql/execute") > before).toBe(true));
      if (!lastExecution.completed)
        throw new Error(
          `SQL execution rejected: ${lastExecution.results.at(-1)?.error?.code}`,
        );
      await until(() =>
        expect(
          screen.queryByRole("button", { name: "Run SQL" })?.disabled,
        ).toBe(false),
      );
      return lastExecution;
    }
    async function post(path, body) {
      return transport(path, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
          "X-Session-Token": csrf,
        },
        body: JSON.stringify(body),
      });
    }

    try {
      render(<App />);
      await until(() =>
        expect(Boolean(screen.queryByLabelText("Oracle username"))).toBe(true),
      );
      change("Oracle username", username);
      change("Oracle password", password);
      click("Connect to database");
      await until(() => expect(count("/api/tables") > 0).toBe(true));
      const inventory = await transport("/api/objects", {
        headers: { "X-Session-Token": csrf },
      });
      if (!inventory.ok)
        throw new Error(
          "The running backend does not expose Batch 2 object endpoints.",
        );
      const names = (await inventory.json()).objects.map((o) => o.name);
      if (names.includes(table) || names.includes(view))
        throw new Error("Disposable name collision; no writes made.");
      owned = true;

      click("Create table");
      change("Table name", table);
      change("Column 1 name", "id");
      change("Column 1 type", "NUMBER");
      fireEvent.click(screen.getByLabelText("Column 1 primary key"));
      click("Add column");
      change("Column 2 name", "label");
      click("Preview SQL");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("heading", { name: "SQL preview" })),
        ).toBe(true),
      );
      fireEvent.click(
        within(screen.getByRole("region", { name: "Create table" })).getByRole(
          "button",
          { name: "Create table" },
        ),
      );
      await confirm();
      await until(() => expect(Boolean(lastCreation)).toBe(true));
      if (!lastCreation.completed)
        throw new Error("Live visual table creation failed.");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("button", { name: new RegExp(table) })),
        ).toBe(true),
      );

      let data = await execute(
        `INSERT INTO "${table}" (id,label) VALUES (1,'UI value');`,
      );
      expect(data.transaction_pending).toBe(true);
      const commits = count("/api/sql/transaction");
      click("Commit");
      await confirm();
      await until(() =>
        expect(count("/api/sql/transaction") > commits).toBe(true),
      );
      await until(() =>
        expect(screen.queryByRole("button", { name: "Commit" })?.disabled).toBe(
          true,
        ),
      );
      data = await execute(`SELECT id,label FROM "${table}"`, false);
      expect(data.results[0].preview.rows).toEqual([["1", "UI value"]]);
      await execute(`UPDATE "${table}" SET label = 'discarded' WHERE id = 1;`);
      const rollbacks = count("/api/sql/transaction");
      click("Roll back");
      await confirm();
      await until(() =>
        expect(count("/api/sql/transaction") > rollbacks).toBe(true),
      );
      await until(() =>
        expect(
          screen.queryByRole("button", { name: "Run SQL" })?.disabled,
        ).toBe(false),
      );
      data = await execute(`SELECT label FROM "${table}"`, false);
      expect(data.results[0].preview.rows).toEqual([["UI value"]]);

      click("Create view");
      change("View name", view);
      change("View SELECT definition", `SELECT id,label FROM "${table}"`);
      click("Preview SQL");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("heading", { name: "SQL preview" })),
        ).toBe(true),
      );
      const creations = count("/api/objects/create");
      fireEvent.click(
        within(screen.getByRole("region", { name: "Create view" })).getByRole(
          "button",
          { name: "Create view" },
        ),
      );
      await confirm();
      await until(() =>
        expect(count("/api/objects/create") > creations).toBe(true),
      );
      if (!lastCreation.completed)
        throw new Error("Live visual view creation failed.");
      await until(() =>
        expect(
          screen.queryByRole("button", { name: "DDL tools" })?.disabled,
        ).toBe(false),
      );
      click("DDL tools");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("option", { name: `VIEW · ${view}` })),
        ).toBe(true),
      );
      change("Object", `TABLE:${table}`);
      await until(() =>
        expect(Boolean(screen.queryByLabelText("Creation DDL"))).toBe(true),
      );
      const creationDdl = screen.getByLabelText("Creation DDL").value;
      expect(creationDdl.includes("PRIMARY KEY")).toBe(true);
      click("Copy DDL");
      expect(copy).toHaveBeenCalledWith(creationDdl);
      click("Export .sql");
      expect(exported.length).toBe(1);
      const exportedText = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.readAsText(exported[0]);
      });
      expect(exportedText).toBe(creationDdl);
      change("Creation DDL", `ALTER TABLE "${table}" ADD (extra NUMBER);`);
      click("Edit in SQL editor");
      expect(screen.getByLabelText("SQL statement or script").value).toContain(
        "ALTER TABLE",
      );
      await execute(screen.getByLabelText("SQL statement or script").value);
      await until(() =>
        expect(
          Boolean(screen.queryByRole("button", { name: new RegExp(table) })),
        ).toBe(true),
      );
      fireEvent.click(screen.getByRole("button", { name: new RegExp(table) }));
      await until(() =>
        expect(screen.queryAllByText("EXTRA").length > 0).toBe(true),
      );
      const detailPath = `/api/tables/detail?name=${table}`;
      const details = count(detailPath);
      fireEvent.click(screen.getByRole("button", { name: /Refresh table$/ }));
      await until(() => expect(count(detailPath) > details).toBe(true));
      await execute(`DROP VIEW "${view}"; DROP TABLE "${table}" PURGE;`);
      removed = true;
      click("Log out");
      await until(() =>
        expect(Boolean(screen.queryByText("You have been logged out."))).toBe(
          true,
        ),
      );
      expect(cookie).toBe("");
      expect((await transport("/api/objects")).status).toBe(401);
    } finally {
      try {
        if (owned && !removed) {
          const check = await transport("/api/auth/me");
          if (check.status === 401) {
            const login = await post("/api/auth/login", { username, password });
            if (!login.ok)
              throw new Error(
                "Could not reconnect for disposable UI object cleanup.",
              );
          }
          for (const [kind, name] of [
            ["VIEW", view],
            ["TABLE", table],
          ]) {
            const cleanup = await post("/api/sql/execute", {
              sql: `DROP ${kind} "${name}"${kind === "TABLE" ? " PURGE" : ""}`,
              confirmed: true,
            });
            const data = await cleanup.json();
            if (
              !cleanup.ok ||
              (!data.completed &&
                !["ORA-00942", "ORA-04043"].includes(
                  data.results?.[0]?.error?.code,
                ))
            )
              throw new Error(`Disposable UI object cleanup failed: ${name}`);
          }
        }
        if (cookie && csrf) await post("/api/auth/logout", {});
      } finally {
        cookie = "";
        csrf = "";
        anchorClick.mockRestore();
        if (originalClipboard)
          Object.defineProperty(navigator, "clipboard", originalClipboard);
        else delete navigator.clipboard;
      }
    }
  },
  300000,
);
