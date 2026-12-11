export class ApiError extends Error {
  constructor(message, status = 0, code = "network_error") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function request(
  path,
  { signal, method = "GET", body, csrfToken, sessionToken } = {},
) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal?.addEventListener("abort", abort, { once: true });
  if (signal?.aborted) controller.abort();
  const timeout = setTimeout(abort, 25000);
  try {
    const response = await fetch(`/api${path}`, {
      method,
      signal: controller.signal,
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(method !== "GET" ? { "Content-Type": "application/json" } : {}),
        ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
        ...(sessionToken ? { "X-Session-Token": sessionToken } : {}),
      },
      ...(method !== "GET" ? { body: JSON.stringify(body ?? {}) } : {}),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(
        payload?.error?.message || "The server could not complete the request.",
        response.status,
        payload?.error?.code,
      );
    }
    if (!payload)
      throw new ApiError("The server returned an invalid response.");
    return payload;
  } catch (error) {
    if (signal?.aborted)
      throw new DOMException("Request cancelled.", "AbortError");
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted
        ? "The request timed out. Please try again."
        : "Cannot reach the API. Check that the backend is running and try again.",
    );
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", abort);
  }
}

export const api = {
  health: (signal) => request("/health", { signal }),
  config: (signal) => request("/config", { signal }),
  me: (signal) => request("/auth/me", { signal }),
  login: (credentials) =>
    request("/auth/login", { method: "POST", body: credentials }),
  logout: (csrfToken) => request("/auth/logout", { method: "POST", csrfToken }),
  tables: (sessionToken, signal) =>
    request("/tables", { signal, sessionToken }),
  detail: (name, sessionToken, signal) =>
    request(`/tables/detail?${new URLSearchParams({ name })}`, {
      signal,
      sessionToken,
    }),
};
