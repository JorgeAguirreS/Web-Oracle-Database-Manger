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
    "The request timed out.",
  );
  await vi.advanceTimersByTimeAsync(25000);
  await result;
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
