// Opt-in React integration against the running Vite proxy and real Oracle backend.
import { env } from "node:process";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import App from "../App.jsx";

const enabled = env.ORACLE_LIVE_TESTS === "1";

it.skipIf(!enabled)(
  "real Oracle login, explorer, refresh, and logout through the Vite proxy",
  async () => {
    const username = env.ORACLE_TEST_USERNAME;
    const password = env.ORACLE_TEST_PASSWORD;
    if (!username || !password)
      throw new Error("Authorized live-test credentials are required.");
    const origin = env.ORACLE_TEST_WEB_ORIGIN || "http://127.0.0.1:5173";
    const nativeFetch = globalThis.fetch;
    let cookie = "";
    let csrfToken;
    let tableName;
    const calls = [];

    // jsdom has no HTTP cookie transport. Emulate only same-origin cookie/Origin
    // handling here; every request and response uses the actual running API.
    vi.stubGlobal("fetch", async (path, options) => {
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
      if (path === "/api/auth/login" && response.ok) {
        const payload = await response.clone().json();
        csrfToken = payload.csrf_token;
      }
      if (path === "/api/tables" && response.ok) {
        const payload = await response.clone().json();
        tableName = payload.tables[0];
      }
      calls.push({ path, status: response.status });
      return response;
    });

    // Do not dump the DOM on failure: it contains live Oracle records.
    const until = (check) =>
      waitFor(check, {
        timeout: 180000,
        onTimeout: () =>
          new Error(
            "Live UI condition was not satisfied; inspect safe backend timings.",
          ),
      });

    try {
      render(<App />);
      await until(() =>
        expect(Boolean(screen.queryByLabelText("Oracle username"))).toBe(true),
      );
      fireEvent.change(screen.getByLabelText("Oracle username"), {
        target: { value: username },
      });
      fireEvent.change(screen.getByLabelText("Oracle password"), {
        target: { value: password },
      });
      fireEvent.click(
        screen.getByRole("button", { name: "Connect to database" }),
      );
      await until(() => expect(Boolean(tableName)).toBe(true));
      expect(Boolean(screen.queryByText("Connected"))).toBe(true);
      const tableButton = screen
        .getAllByRole("button")
        .find((button) => button.title === tableName);
      if (!tableButton)
        throw new Error("Oracle table navigation was not rendered.");
      fireEvent.click(tableButton);
      await until(() =>
        expect(
          Boolean(screen.queryByRole("heading", { name: /Data preview/ })),
        ).toBe(true),
      );
      expect(
        Boolean(screen.queryByRole("heading", { name: /Column structure/ })),
      ).toBe(true);
      const detailCount = () =>
        calls.filter(
          (call) =>
            call.path.startsWith("/api/tables/detail?") && call.status === 200,
        ).length;
      expect(detailCount()).toBe(1);
      fireEvent.click(screen.getByRole("button", { name: /Refresh table$/ }));
      await until(() => expect(detailCount()).toBe(2));
      await until(() =>
        expect(
          Boolean(screen.queryByRole("heading", { name: /Data preview/ })),
        ).toBe(true),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh table list" }),
      );
      await until(() =>
        expect(
          calls.filter(
            (call) => call.path === "/api/tables" && call.status === 200,
          ).length,
        ).toBe(2),
      );
      fireEvent.click(screen.getByRole("button", { name: "Log out" }));
      await until(() =>
        expect(Boolean(screen.queryByText("You have been logged out."))).toBe(
          true,
        ),
      );
      expect(
        calls.some(
          (call) => call.path === "/api/auth/logout" && call.status === 200,
        ),
      ).toBe(true);
      expect(cookie).toBe("");
      const protectedResponse = await nativeFetch(
        new URL("/api/tables", origin),
      );
      expect(protectedResponse.status).toBe(401);
    } finally {
      if (cookie && csrfToken) {
        await nativeFetch(new URL("/api/auth/logout", origin), {
          method: "POST",
          headers: {
            Origin: origin,
            Cookie: cookie,
            "X-CSRF-Token": csrfToken,
            "Content-Type": "application/json",
          },
          body: "{}",
        });
      }
      cookie = "";
      csrfToken = undefined;
    }
  },
  210000,
);
