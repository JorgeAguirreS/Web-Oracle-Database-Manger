export class ApiError extends Error {
  constructor(message, status = 0, code = "network_error") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let timeouts = { login_ms: 69000, request_ms: 38000 };

export async function request(
  path,
  {
    signal,
    method = "GET",
    body,
    csrfToken,
    sessionToken,
    timeoutMs = timeouts.request_ms,
  } = {},
) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal?.addEventListener("abort", abort, { once: true });
  if (signal?.aborted) controller.abort();
  const timeout = setTimeout(abort, timeoutMs);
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
        ? "The browser timed out waiting for the API. Check the backend authentication logs."
        : "Cannot reach the API. Check that the backend is running and try again.",
      0,
      controller.signal.aborted ? "request_timeout" : "network_error",
    );
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", abort);
  }
}

export const api = {
  health: (signal) => request("/health", { signal }),
  config: async (signal) => {
    const config = await request("/config", { signal });
    const configured = config.request_timeouts;
    if (
      configured &&
      [configured.login_ms, configured.request_ms].every(
        (value) => Number.isFinite(value) && value > 0 && value <= 600000,
      )
    )
      timeouts = configured;
    return config;
  },
  me: (signal) => request("/auth/me", { signal }),
  login: (credentials) =>
    request("/auth/login", {
      method: "POST",
      body: credentials,
      timeoutMs: timeouts.login_ms,
    }),
  logout: (csrfToken) => request("/auth/logout", { method: "POST", csrfToken }),
  tables: (sessionToken, signal) =>
    request("/tables", { signal, sessionToken }),
  detail: (name, sessionToken, signal) =>
    request(`/tables/detail?${new URLSearchParams({ name })}`, {
      signal,
      sessionToken,
    }),
  browse: (name, options, token, signal) =>
    request("/tables/browse", {
      method: "POST",
      body: { name, ...options },
      csrfToken: token,
      sessionToken: token,
      signal,
    }),
  prepareSql: (body, token) => mutate("/sql/prepare", body, token),
  executeSql: (body, token) => mutate("/sql/execute", body, token),
  transactionStatus: (sessionToken, signal) =>
    request("/sql/transaction", { sessionToken, signal }),
  transaction: (action, token) =>
    mutate("/sql/transaction", { action, confirmed: true }, token),
  previewObject: (body, token) => mutate("/objects/preview", body, token),
  createObject: (body, token) => mutate("/objects/create", body, token),
  objects: (sessionToken, signal) =>
    request("/objects", { sessionToken, signal }),
  ddl: (name, kind, sessionToken, signal) =>
    request(`/objects/ddl?${new URLSearchParams({ name, kind })}`, {
      sessionToken,
      signal,
    }),
  catalog: (category, options, sessionToken, signal) =>
    request(`/catalog/${category}?${new URLSearchParams(options)}`, {
      sessionToken,
      signal,
    }),
  objectDetail: (category, options, sessionToken, signal) =>
    request(`/catalog/${category}/detail?${new URLSearchParams(options)}`, {
      sessionToken,
      signal,
    }),
  viewPreview: (options, sessionToken, signal) =>
    request(`/catalog/views/preview?${new URLSearchParams(options)}`, {
      sessionToken,
      signal,
    }),
  profiles: (sessionToken, signal) =>
    request("/profiles", { sessionToken, signal }),
  saveProfile: (body, token, id) =>
    request(id ? `/profiles/${id}` : "/profiles", {
      method: id ? "PUT" : "POST",
      body,
      csrfToken: token,
      sessionToken: token,
    }),
  deleteProfile: (profile, token) =>
    request(`/profiles/${profile.id}`, {
      method: "DELETE",
      body: { revision: profile.revision, confirmed: true },
      csrfToken: token,
      sessionToken: token,
    }),
  switchConnection: (body, token) =>
    request("/auth/switch", {
      method: "POST",
      body,
      csrfToken: token,
      sessionToken: token,
      timeoutMs: timeouts.login_ms,
    }),
};

function mutate(path, body, token) {
  return request(path, {
    method: "POST",
    body,
    csrfToken: token,
    sessionToken: token,
  });
}
