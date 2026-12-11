import { expect, it, vi } from "vitest";
import { api, request } from "../api.js";

it("encodes arbitrary Oracle names as query values", async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) });
  vi.stubGlobal("fetch", fetch);
  await api.detail('Mixed / " & name');
  expect(
    new URL(fetch.mock.calls[0][0], "http://localhost").searchParams.get(
      "name",
    ),
  ).toBe('Mixed / " & name');
});

it("times out stalled API requests", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (path, { signal }) =>
        new Promise((resolve, reject) => {
          signal.addEventListener("abort", () =>
            reject(new DOMException("Aborted", "AbortError")),
          );
        }),
    ),
  );
  const result = expect(request("/health")).rejects.toThrow(
    "The browser timed out waiting for the API.",
  );
  await vi.advanceTimersByTimeAsync(38000);
  await result;
});

it("uses server timeout budgets so a 30-second login survives the old 25-second cutoff", async () => {
  vi.useFakeTimers();
  let finish;
  let loginSignal;
  vi.stubGlobal(
    "fetch",
    vi.fn((path, { signal }) => {
      if (path === "/api/config")
        return Promise.resolve({
          ok: true,
          json: async () => ({
            request_timeouts: { login_ms: 134000, request_ms: 68000 },
          }),
        });
      loginSignal = signal;
      return new Promise((resolve) => {
        finish = resolve;
      });
    }),
  );
  await api.config();
  const login = api.login({ username: "test", password: "test" });
  await vi.advanceTimersByTimeAsync(31000);
  expect(loginSignal.aborted).toBe(false);
  finish({ ok: true, json: async () => ({ connected: true }) });
  await expect(login).resolves.toEqual({ connected: true });
});

it("preserves intentional cancellation rather than showing a network error", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (path, { signal }) =>
        new Promise((resolve, reject) => {
          signal.addEventListener("abort", () =>
            reject(new DOMException("Aborted", "AbortError")),
          );
        }),
    ),
  );
  const controller = new AbortController();
  const result = expect(
    request("/tables", { signal: controller.signal }),
  ).rejects.toMatchObject({ name: "AbortError" });
  controller.abort();
  await result;
});
