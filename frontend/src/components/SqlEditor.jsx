import { useState } from "react";
import { api } from "../api.js";
import ConfirmAction from "./ConfirmAction.jsx";
import SqlResults from "./SqlResults.jsx";
import { Loading, Notice } from "./Status.jsx";

export default function SqlEditor({
  token,
  sql,
  setSql,
  busy,
  run,
  onError,
  pending,
  onTransaction,
}) {
  const [bindText, setBindText] = useState("{}");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [confirmation, setConfirmation] = useState(null);

  async function execute(body) {
    setResult(null);
    await run(async () => {
      const response = await api.executeSql(body, token);
      setResult(response);
      onTransaction(response.transaction_pending);
    }, fail);
  }
  function fail(failure) {
    if (failure.status === 0) onTransaction(null);
    if (!onError(failure))
      setError(
        failure.status === 0
          ? `${failure.message} Execution outcome is unknown. Check transaction status and database state before retrying.`
          : failure.message,
      );
  }
  async function review() {
    setError("");
    let binds;
    try {
      binds = JSON.parse(bindText);
      if (!binds || Array.isArray(binds) || typeof binds !== "object")
        throw new Error();
    } catch {
      setError('Bind values must be a JSON object, for example {"id": 1}.');
      return;
    }
    const body = { sql, binds };
    let plan;
    await run(
      async () => {
        plan = await api.prepareSql(body, token);
      },
      fail,
      false,
    );
    if (!plan) return;
    if (plan.requires_confirmation) setConfirmation({ body, plan });
    else await execute(body);
  }
  return (
    <section className="tool-page" aria-label="SQL editor">
      <h1>SQL editor</h1>
      <p className="muted">
        Run as your authenticated Oracle account. Autocommit is off. SQL and
        results stay in this workspace's memory.
      </p>
      <label htmlFor="sql-source">SQL statement or script</label>
      <textarea
        id="sql-source"
        className="code-editor"
        value={sql}
        maxLength={65536}
        onChange={(e) => {
          setSql(e.target.value);
          setConfirmation(null);
        }}
        spellCheck="false"
        disabled={busy || !!confirmation}
      />
      <details>
        <summary>Bind values and script syntax</summary>
        <label htmlFor="sql-binds">Bind values (JSON)</label>
        <textarea
          id="sql-binds"
          className="code-editor compact"
          value={bindText}
          onChange={(e) => setBindText(e.target.value)}
          disabled={busy || !!confirmation}
        />
        <p>
          Use named placeholders such as :id. Separate SQL statements with
          semicolons. End PL/SQL blocks with / on its own line. Up to 20
          statements and 64 KiB per script. SQL*Plus commands and SELECT FOR
          UPDATE are not supported. SELECT functions can have side effects.
        </p>
      </details>
      <p className="warning-message">
        DDL commits earlier pending changes, even when it fails. DDL cannot be
        rolled back. Scripts stop at the first error and share one operation
        timeout.
      </p>
      <div className="action-row">
        <button
          className="primary-button"
          disabled={busy || !sql.trim() || !!confirmation}
          onClick={review}
        >
          Run SQL
        </button>
        <span role="status">
          {pending === null
            ? "Transaction status unknown"
            : pending
              ? "Transaction pending"
              : "No pending transaction"}
        </span>
      </div>
      {busy && <Loading>Running database operation…</Loading>}
      {error && <Notice>{error}</Notice>}
      <SqlResults result={result} />
      {confirmation && (
        <ConfirmAction
          title="Confirm SQL changes"
          onCancel={() => setConfirmation(null)}
          onConfirm={() => {
            const body = confirmation.body;
            setConfirmation(null);
            execute({ ...body, confirmed: true });
          }}
        >
          <p>
            This script can change or delete data and objects using your Oracle
            permissions.
          </p>
          <p>{confirmation.plan.warning}</p>
          <ol>
            {confirmation.plan.statements.map((s) => (
              <li key={s.index}>
                Statement {s.index}: {s.kind.toUpperCase()}, line {s.line}
              </li>
            ))}
          </ol>
          <pre>{confirmation.body.sql}</pre>
        </ConfirmAction>
      )}
    </section>
  );
}
