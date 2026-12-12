import { useState } from "react";
import { api } from "../api.js";
import { Brand, Notice } from "./Status.jsx";

export default function Login({ config, onLogin, message }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [destinationId, setDestinationId] = useState(
    config.destinations?.[0]?.id || "",
  );
  const destination = config.destinations?.find(
    (item) => item.id === destinationId,
  );

  async function connect(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const username = form.elements.username.value.trim();
    const password = form.elements.password.value;
    if (!username || !password) {
      setError("Enter your Oracle username and password.");
      return;
    }
    setPending(true);
    setError("");
    form.elements.password.value = "";
    try {
      onLogin(
        await api.login({
          username,
          password,
          ...(destinationId ? { destination_id: destinationId } : {}),
        }),
      );
    } catch (failure) {
      setError(failure.message);
      setPending(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-wrap">
        <Brand />
        <section className="login-panel" aria-labelledby="login-title">
          <p className="eyebrow">ORACLE CONNECTION</p>
          <h1 id="login-title">Connect to your database</h1>
          <p className="muted">
            Use your Oracle account to inspect objects and run authorized SQL.
          </p>
          <div className="destination">
            <span className="destination-icon" aria-hidden="true">
              ◎
            </span>
            <div>
              <strong>{destination?.label || config.database_label}</strong>
              <span>
                Service <code>{destination?.service || config.service}</code>
              </span>
            </div>
            <span className="tag">Configured</span>
          </div>
          {message && (
            <div className="info-message" role="status">
              {message}
            </div>
          )}
          {error && <Notice>{error}</Notice>}
          <form onSubmit={connect} aria-busy={pending}>
            {config.destinations?.length > 0 && (
              <>
                <label htmlFor="login-destination">Approved connection</label>
                <select
                  id="login-destination"
                  value={destinationId}
                  disabled={pending}
                  onChange={(event) => setDestinationId(event.target.value)}
                >
                  {config.destinations.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label} · {item.service}
                    </option>
                  ))}
                </select>
              </>
            )}
            <label htmlFor="username">Oracle username</label>
            <input
              id="username"
              name="username"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck="false"
              required
              maxLength={130}
              disabled={pending}
            />
            <label htmlFor="password">Oracle password</label>
            <input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={1024}
              disabled={pending}
            />
            <button
              className="primary connect-button"
              type="submit"
              disabled={pending}
            >
              {pending ? "Connecting to Oracle…" : "Connect to database"}
            </button>
          </form>
          <p className="form-note">
            Access follows your Oracle account permissions. Saved profiles never
            store passwords.
          </p>
        </section>
        <p className="login-footer">
          Oracle Database Manager Web <span>Secure Oracle workspace</span>
        </p>
      </div>
    </main>
  );
}
