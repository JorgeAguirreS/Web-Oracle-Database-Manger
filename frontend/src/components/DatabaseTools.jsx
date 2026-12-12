import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import ConfirmAction from "./ConfirmAction.jsx";
import CreateObject from "./CreateObject.jsx";
import DdlTools from "./DdlTools.jsx";
import SqlEditor from "./SqlEditor.jsx";
import { Notice } from "./Status.jsx";

export default function DatabaseTools({
  mode,
  setMode,
  session,
  onError,
  onMutation,
  pending,
  onTransaction,
  ddlSelection,
  onBusy,
}) {
  const token = session.csrf_token;
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const alive = useRef(true);
  const statusGeneration = useRef(0);
  const [sql, setSql] = useState("SELECT USER AS CURRENT_USER FROM dual;");
  const [error, setError] = useState("");
  const [confirmation, setConfirmation] = useState(null);
  const [revision, setRevision] = useState(0);
  const activated = ["sql", "table", "view", "ddl"].includes(mode);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const transactionChanged = useCallback(
    (value) => onTransaction(value),
    [onTransaction],
  );
  useEffect(() => {
    if (!activated) return;
    const generation = statusGeneration.current;
    const controller = new AbortController();
    api
      .transactionStatus(token, controller.signal)
      .then((data) => {
        if (
          !controller.signal.aborted &&
          generation === statusGeneration.current
        )
          transactionChanged(data.transaction_pending);
      })
      .catch((failure) => {
        if (!controller.signal.aborted && !onError(failure))
          setError(failure.message);
      });
    return () => controller.abort();
  }, [activated, token, onError, transactionChanged]);
  async function run(action, fail, mutation = true) {
    if (running.current || !alive.current) return;
    statusGeneration.current += 1;
    running.current = true;
    setBusy(true);
    onBusy(true);
    try {
      await action();
      if (mutation && alive.current) {
        onMutation();
        setRevision((value) => value + 1);
      }
    } catch (failure) {
      if (alive.current) fail(failure);
    } finally {
      running.current = false;
      if (alive.current) {
        setBusy(false);
        onBusy(false);
      }
    }
  }
  function fail(failure) {
    if (failure.status === 0) onTransaction(null);
    if (!onError(failure))
      setError(
        failure.status === 0
          ? `${failure.message} The transaction outcome is unknown; check status before retrying.`
          : failure.message,
      );
  }
  async function finishTransaction() {
    const action = confirmation;
    setConfirmation(null);
    setError("");
    await run(async () => {
      const data = await api.transaction(action, token);
      onTransaction(data.transaction_pending);
    }, fail);
  }
  return (
    <div hidden={!activated}>
      <div className="transaction-bar" aria-label="Transaction controls">
        <strong>
          {pending === null
            ? "Transaction status unknown"
            : pending
              ? "Uncommitted changes"
              : "No pending transaction"}
        </strong>
        <button
          disabled={busy || !pending}
          onClick={() => setConfirmation("commit")}
        >
          Commit
        </button>
        <button
          disabled={busy || !pending}
          onClick={() => setConfirmation("rollback")}
        >
          Roll back
        </button>
        <button
          disabled={busy}
          onClick={() =>
            run(
              async () => {
                const data = await api.transactionStatus(token);
                onTransaction(data.transaction_pending);
              },
              fail,
              false,
            )
          }
        >
          Check transaction status
        </button>
      </div>
      {error && <Notice>{error}</Notice>}
      <div hidden={mode !== "sql"}>
        <SqlEditor
          token={token}
          sql={sql}
          setSql={setSql}
          busy={busy}
          run={run}
          onError={onError}
          pending={pending}
          onTransaction={onTransaction}
        />
      </div>
      {["table", "view"].includes(mode) && (
        <CreateObject
          key={mode}
          kind={mode}
          token={token}
          run={run}
          busy={busy}
          onError={onError}
          onTransaction={onTransaction}
        />
      )}
      {mode === "ddl" && (
        <DdlTools
          key={ddlSelection}
          token={token}
          selection={ddlSelection}
          onError={onError}
          revision={revision}
          onEdit={(text) => {
            setSql(text);
            setMode("sql");
          }}
        />
      )}
      {confirmation && (
        <ConfirmAction
          title={
            confirmation === "commit"
              ? "Commit pending changes?"
              : "Roll back pending changes?"
          }
          onCancel={() => setConfirmation(null)}
          onConfirm={finishTransaction}
        >
          <p>
            {confirmation === "commit"
              ? "All pending changes in this web session will become permanent."
              : "All uncommitted changes in this web session will be discarded. Previously committed DDL and DML cannot be undone."}
          </p>
        </ConfirmAction>
      )}
    </div>
  );
}
