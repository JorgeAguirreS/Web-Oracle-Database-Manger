import { useState } from "react";
import { api } from "../api.js";
import { Brand, Notice } from "./Status.jsx";

export default function Login({ config, onLogin, message }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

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
      onLogin(await api.login({ username, password }));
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
            Use your Oracle account to explore tables and records.
          </p>
          <div className="destination">
            <span className="destination-icon" aria-hidden="true">
              ◎
            </span>
            <div>
              <strong>{config.database_label}</strong>
              <span>
                Service <code>{config.service}</code>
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
            Access follows your Oracle account permissions. This workspace
            provides read-only table inspection.
          </p>
        </section>
        <p className="login-footer">
          Oracle Database Manager Web <span>Read-only Oracle workspace</span>
        </p>
      </div>
    </main>
  );
}
