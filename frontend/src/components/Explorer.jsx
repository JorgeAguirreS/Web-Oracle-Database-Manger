import { useEffect, useState } from "react";
import { api } from "../api.js";
import TableDetails from "./TableDetails.jsx";
import DatabaseTools from "./DatabaseTools.jsx";
import ConfirmAction from "./ConfirmAction.jsx";
import ObjectExplorer from "./ObjectExplorer.jsx";
import ConnectionProfiles from "./ConnectionProfiles.jsx";
import { Brand, Loading, Notice } from "./Status.jsx";

export default function Explorer({
  session,
  onLogout,
  onSessionError,
  message,
  onSwitch,
  onUncertainSwitch,
}) {
  const [tables, setTables] = useState([]);
  const [selected, setSelected] = useState(null);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [mode, setMode] = useState("tables");
  const [pending, setPending] = useState(session.transaction_pending ?? false);
  const [busy, setBusy] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [ddlSelection, setDdlSelection] = useState("");

  useEffect(() => {
    if (pending === false && !busy) return;
    const warn = (event) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [pending, busy]);

  useEffect(() => {
    const controller = new AbortController();
    api
      .tables(session.csrf_token, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setTables(data.tables);
        setSelected((current) =>
          data.tables.includes(current) ? current : null,
        );
        setLoading(false);
      })
      .catch((failure) => {
        if (controller.signal.aborted || onSessionError(failure)) return;
        setError(failure.message);
        setLoading(false);
      });
    return () => controller.abort();
  }, [revision, onSessionError, session.csrf_token]);

  function refresh() {
    setLoading(true);
    setError("");
    setTables([]);
    setSelected(null);
    setRevision((value) => value + 1);
  }

  const filtered = tables.filter((name) =>
    name.toLowerCase().includes(filter.toLowerCase()),
  );
  return (
    <div className="workspace">
      <header className="app-header">
        <Brand compact />
        <div className="session-bar">
          <span className="connection-status">
            <span className="status-dot" />
            Connected
          </span>
          <span className="session-user">
            {session.user.username}
            <span>@ {session.user.service}</span>
          </span>
          <button
            disabled={busy}
            onClick={() =>
              pending !== false ? setConfirmLogout(true) : onLogout()
            }
          >
            Log out
          </button>
        </div>
      </header>
      <div className="workspace-body">
        <aside className="sidebar" aria-label="Table explorer">
          <div className="schema-label">
            <span className="eyebrow">CURRENT SCHEMA</span>
            <strong>{session.user.schema}</strong>
            <span className="subtle">{session.user.database}</span>
          </div>
          <div className="sidebar-heading">
            <h2>
              Tables <span className="count">{tables.length}</span>
            </h2>
            <button
              className="icon-button"
              aria-label="Refresh table list"
              title="Refresh table list"
              onClick={refresh}
              disabled={loading || busy}
            >
              ↻
            </button>
          </div>
          <label className="sr-only" htmlFor="table-filter">
            Filter tables
          </label>
          <input
            className="table-filter"
            id="table-filter"
            placeholder="Filter tables…"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            disabled={loading}
          />
          {loading && <Loading>Loading tables…</Loading>}
          {error && <Notice>{error}</Notice>}
          {!loading &&
            !error &&
            (tables.length === 0 ? (
              <p className="sidebar-message">
                No tables belong to this Oracle account.
              </p>
            ) : filtered.length === 0 ? (
              <p className="sidebar-message">No tables match your filter.</p>
            ) : (
              <nav className="table-list" aria-label="Tables">
                {filtered.map((name) => (
                  <button
                    key={name}
                    className={
                      selected === name ? "table-item selected" : "table-item"
                    }
                    aria-current={selected === name ? "page" : undefined}
                    disabled={busy}
                    onClick={() => {
                      setSelected(name);
                      setMode("tables");
                    }}
                    title={name}
                  >
                    <span className="table-symbol" aria-hidden="true">
                      ▤
                    </span>
                    <span>{name}</span>
                  </button>
                ))}
              </nav>
            ))}
          <div className="sidebar-footer">
            Your schema · Oracle account permissions
          </div>
        </aside>
        <main className="main-panel">
          <nav className="workspace-tabs" aria-label="Workspace tools">
            {[
              ["tables", "Table explorer"],
              ["sql", "SQL editor"],
              ["table", "Create table"],
              ["view", "Create view"],
              ["ddl", "DDL tools"],
              ["catalog", "Object explorer"],
              ["profiles", "Connections"],
            ].map(([key, label]) => (
              <button
                key={key}
                disabled={busy}
                aria-current={mode === key ? "page" : undefined}
                onClick={() => setMode(key)}
              >
                {label}
              </button>
            ))}
          </nav>
          {message && <Notice>{message}</Notice>}
          <DatabaseTools
            mode={mode}
            setMode={setMode}
            session={session}
            onError={onSessionError}
            onMutation={refresh}
            pending={pending}
            onTransaction={setPending}
            ddlSelection={ddlSelection}
            onBusy={setBusy}
          />
          {mode === "catalog" && (
            <ObjectExplorer
              token={session.csrf_token}
              onError={onSessionError}
            />
          )}
          {mode === "profiles" && (
            <ConnectionProfiles
              session={session}
              pending={pending}
              onBusy={setBusy}
              onError={onSessionError}
              onSwitch={onSwitch}
              onUncertain={onUncertainSwitch}
              onResolve={() => setMode("sql")}
            />
          )}
          {mode === "tables" && (
            <>
              {selected ? (
                <TableDetails
                  key={selected}
                  name={selected}
                  sessionToken={session.csrf_token}
                  onSessionError={onSessionError}
                  onDdl={() => {
                    setDdlSelection(`TABLE:${selected}`);
                    setMode("ddl");
                  }}
                />
              ) : (
                <div className="empty-state welcome">
                  <span className="empty-icon" aria-hidden="true">
                    ▤
                  </span>
                  <p className="eyebrow">TABLE EXPLORER</p>
                  <h1>Select a table to inspect</h1>
                  <p>
                    Browse the tables in your schema, inspect column
                    definitions,
                    <br className="desktop-break" /> and preview up to 200
                    records.
                  </p>
                  <span className="tag">
                    Connected as {session.user.username}
                  </span>
                </div>
              )}
            </>
          )}
        </main>
      </div>
      {confirmLogout && (
        <ConfirmAction
          title="Log out and discard pending changes?"
          onCancel={() => setConfirmLogout(false)}
          onConfirm={onLogout}
        >
          <p>
            Oracle will roll back uncommitted changes when this connection
            closes. Previously committed DDL and DML remain permanent.
          </p>
        </ConfirmAction>
      )}
    </div>
  );
}
