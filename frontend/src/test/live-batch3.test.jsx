// Real React -> Vite -> FastAPI -> Oracle, with only jsdom browser primitives adapted.
import { env } from "node:process";
import {
  configure,
  fireEvent,
  getConfig,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { expect, it, vi } from "vitest";
import App from "../App.jsx";

it.skipIf(env.ORACLE_LIVE_WRITE_TESTS !== "1")(
  "React Batch 3 metadata, profiles, highlighting, CSV and reordered columns against Oracle",
  async () => {
    const username = env.ORACLE_TEST_USERNAME;
    const password = env.ORACLE_TEST_PASSWORD;
    if (!username || !password)
      throw new Error("Authorized live-test credentials are required.");
    const origin = env.ORACLE_TEST_WEB_ORIGIN || "http://127.0.0.1:5173";
    const prefix = `ODM_UI3_${crypto.randomUUID().replaceAll("-", "").slice(0, 12).toUpperCase()}`;
    const table = `${prefix}_T`;
    const view = `${prefix}_V`;
    const nativeFetch = globalThis.fetch;
    const previousError = getConfig().getElementError;
    configure({
      getElementError: () =>
        new Error(
          "Live UI element unavailable; DOM omitted to protect credentials and database values.",
        ),
    });
    let cookie = "";
    let csrf = "";
    let owned = false;
    let removed = false;
    let profile;
    let lastExecution;
    let lastCreation;
    const calls = [];
    const exported = [];
    vi.stubGlobal(
      "URL",
      class extends URL {
        static createObjectURL(blob) {
          exported.push(blob);
          return "blob:live-csv";
        }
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
      if (["/api/auth/login", "/api/auth/switch"].includes(path) && response.ok)
        csrf = (await response.clone().json()).csrf_token;
      if (path === "/api/sql/execute" && response.ok)
        lastExecution = await response.clone().json();
      if (path === "/api/objects/create" && response.ok)
        lastCreation = await response.clone().json();
      if (
        String(path).startsWith("/api/profiles") &&
        ["POST", "PUT"].includes(options.method) &&
        response.ok
      )
        profile = await response.clone().json();
      calls.push({ path: String(path), status: response.status });
      return response;
    }
    vi.stubGlobal("fetch", transport);
    const until = (check) =>
      waitFor(check, {
        timeout: 70000,
        onTimeout: () =>
          new Error(
            "Live UI condition failed. No credentials, live DOM or rows are included.",
          ),
      });
    const count = (path) =>
      calls.filter((c) => c.path === path && c.status === 200).length;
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
    async function execute(sql, confirmation = true) {
      click("SQL editor");
      change("SQL statement or script", sql);
      const before = count("/api/sql/execute");
      click("Run SQL");
      if (confirmation) await confirm();
      await until(() => expect(count("/api/sql/execute") > before).toBe(true));
      if (!lastExecution.completed)
        throw new Error(
          `Live SQL failed: ${lastExecution.results.at(-1)?.error?.code}`,
        );
      await until(() =>
        expect(
          screen.queryByRole("button", { name: "Run SQL" })?.disabled,
        ).toBe(false),
      );
      return lastExecution;
    }
    const request = (path, body, method = "POST") =>
      transport(path, {
        method,
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
          "X-Session-Token": csrf,
        },
        body: JSON.stringify(body),
      });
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
      if (!inventory.ok) throw new Error("Object preflight unavailable.");
      const names = (await inventory.json()).objects.map((o) => o.name);
      if (names.includes(table) || names.includes(view))
        throw new Error("Disposable object collision; no writes made.");
      owned = true;

      click("Create table");
      change("Table name", table);
      change("Column 1 name", "id");
      change("Column 1 type", "NUMBER");
      fireEvent.click(screen.getByLabelText("Column 1 primary key"));
      click("Add column");
      change("Column 2 name", "label");
      click("Move column 2 up");
      expect(screen.getByLabelText("Column 1 name").value).toBe("label");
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
        throw new Error("Reordered visual creation failed.");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("button", { name: new RegExp(table) })),
        ).toBe(true),
      );
      const metadata = await transport(`/api/tables/detail?name=${table}`, {
        headers: { "X-Session-Token": csrf },
      });
      if (!metadata.ok) throw new Error("Table metadata unavailable.");
      expect((await metadata.json()).columns.map((c) => c.name)).toEqual([
        "LABEL",
        "ID",
      ]);
      await execute(
        `INSERT INTO "${table}" (id,label) VALUES (1,'=1+1'); COMMIT;`,
      );
      await execute(`SELECT label,id FROM "${table}"`, false);
      expect(
        Boolean(document.querySelector(".highlight-editor .sql-keyword")),
      ).toBe(true);
      click("Export statement 1 CSV");
      expect(exported.length).toBe(1);
      const csv = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.readAsText(exported[0]);
      });
      expect(csv.includes('"\'=1+1","1"')).toBe(true);
      await execute(
        `INSERT INTO "${table}" (id,label) SELECT LEVEL+1,'paged' FROM dual CONNECT BY LEVEL<=204; COMMIT;`,
      );
      await until(() =>
        expect(
          Boolean(screen.queryByRole("button", { name: new RegExp(table) })),
        ).toBe(true),
      );
      fireEvent.click(screen.getByRole("button", { name: new RegExp(table) }));
      await until(() =>
        expect(Boolean(screen.queryByText("Page 1"))).toBe(true),
      );
      change("Rows per page", "50");
      change("Sort records by", "ID");
      click("Apply browsing");
      await until(() =>
        expect(Boolean(screen.queryByText("Page 1"))).toBe(true),
      );
      click("Next records");
      await until(() =>
        expect(Boolean(screen.queryByText("Page 2"))).toBe(true),
      );
      const records = screen.getByRole("region", { name: "Table records" });
      expect(records.querySelector("tbody tr td:last-child").textContent).toBe(
        "51",
      );
      click("Add record filter");
      change("Filter 1 column", "LABEL");
      change("Filter 1 comparison", "contains");
      change("Filter 1 value", "=1+1");
      click("Apply browsing");
      await until(() =>
        expect(Boolean(screen.queryByText("Page 1"))).toBe(true),
      );
      expect(
        screen
          .getByRole("region", { name: "Table records" })
          .querySelectorAll("tbody tr").length,
      ).toBe(1);
      expect(
        screen.getByRole("button", { name: "Next records" }).disabled,
      ).toBe(true);
      await execute(`DELETE FROM "${table}" WHERE id>1; COMMIT;`);
      await execute(
        `CREATE VIEW "${view}" AS SELECT label,id FROM "${table}";`,
      );
      click("Object explorer");
      change("Search object names", view);
      click("Search objects");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("button", { name: view, exact: true })),
        ).toBe(true),
      );
      click(view);
      await until(() =>
        expect(
          Boolean(
            screen.queryByRole("heading", { name: "View SELECT definition" }),
          ),
        ).toBe(true),
      );
      click("Preview view data");
      await until(() =>
        expect(
          Boolean(screen.queryByRole("region", { name: "View records" })),
        ).toBe(true),
      );
      expect(
        screen
          .getByRole("region", { name: "View records" })
          .textContent.includes("=1+1"),
      ).toBe(true);
      click("Refresh object details");
      await until(() =>
        expect(
          screen.queryByRole("button", { name: "Refresh object details" })
            ?.disabled,
        ).toBe(false),
      );

      click("Connections");
      await until(() =>
        expect(Boolean(screen.queryByLabelText("Profile label"))).toBe(true),
      );
      change("Profile label", prefix);
      click("Save profile");
      await until(() => expect(Boolean(profile)).toBe(true));
      await until(() =>
        expect(
          Boolean(
            screen.queryByRole("button", { name: `Edit profile ${prefix}` }),
          ),
        ).toBe(true),
      );
      click(`Edit profile ${prefix}`);
      change("Profile label", `${prefix} reviewed`);
      click("Save profile");
      await until(() => expect(profile.revision).toBe(2));
      await until(() =>
        expect(
          Boolean(screen.queryByRole("option", { name: `${prefix} reviewed` })),
        ).toBe(true),
      );
      change("Connection target", `profile:${profile.id}`);
      change("New connection password", password);
      fireEvent.click(screen.getByLabelText(/I confirm replacing/));
      const previousToken = csrf;
      click("Authenticate and switch");
      await until(() => expect(count("/api/auth/switch")).toBe(1));
      await until(() =>
        expect(
          Boolean(
            screen.queryByText(
              "Connection switched. The previous workspace was cleared.",
            ),
          ),
        ).toBe(true),
      );
      expect(csrf !== previousToken).toBe(true);
      click("SQL editor");
      expect(
        screen.getByLabelText("SQL statement or script").value.includes(prefix),
      ).toBe(false);
      expect(
        screen.queryByRole("button", { name: "Export statement 1 CSV" }),
      ).toBeNull();
      click("Connections");
      await until(() =>
        expect(
          Boolean(
            screen.queryByRole("button", {
              name: `Delete profile ${prefix} reviewed`,
            }),
          ),
        ).toBe(true),
      );
      click(`Delete profile ${prefix} reviewed`);
      await confirm();
      await until(() =>
        expect(
          Boolean(
            screen.queryByText(
              "Profile deleted. Active connections are unchanged.",
            ),
          ),
        ).toBe(true),
      );
      profile = null;
      await execute(`DROP VIEW "${view}"; DROP TABLE "${table}" PURGE;`);
      removed = true;
      click("Log out");
      await until(() =>
        expect(Boolean(screen.queryByText("You have been logged out."))).toBe(
          true,
        ),
      );
      expect(cookie).toBe("");
      expect((await transport("/api/profiles")).status).toBe(401);
    } finally {
      try {
        if ((owned && !removed) || profile) {
          if ((await transport("/api/auth/me")).status === 401) {
            if (!(await request("/api/auth/login", { username, password })).ok)
              throw new Error("Reconnect for disposable test cleanup failed.");
          }
          if (profile) {
            const deleted = await request(
              `/api/profiles/${profile.id}`,
              { revision: profile.revision, confirmed: true },
              "DELETE",
            );
            if (!deleted.ok && deleted.status !== 404)
              throw new Error("Disposable profile cleanup failed.");
          }
          if (owned && !removed)
            for (const [kind, name] of [
              ["VIEW", view],
              ["TABLE", table],
            ]) {
              const response = await request("/api/sql/execute", {
                sql: `DROP ${kind} "${name}"${kind === "TABLE" ? " PURGE" : ""}`,
                confirmed: true,
              });
              const result = await response.json();
              if (
                !response.ok ||
                (!result.completed &&
                  !["ORA-00942", "ORA-04043"].includes(
                    result.results?.[0]?.error?.code,
                  ))
              )
                throw new Error(`Disposable UI cleanup failed: ${name}`);
            }
        }
        if (cookie && csrf) await request("/api/auth/logout", {});
      } finally {
        cookie = "";
        csrf = "";
        anchorClick.mockRestore();
        configure({ getElementError: previousError });
      }
    }
  },
  300000,
);
