import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading, Notice } from "./Status.jsx";
import SqlText from "./SqlText.jsx";

export default function DdlTools({
  token,
  selection,
  onEdit,
  onError,
  revision,
}) {
  const [objects, setObjects] = useState([]);
  const [chosen, setChosen] = useState(selection || "");
  const [ddl, setDdl] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const requestKey = JSON.stringify([chosen, token, revision, refresh]);
  const currentDdl = ddl?.requestKey === requestKey ? ddl : null;
  const textBytes = new TextEncoder().encode(text).length;
  useEffect(() => {
    const controller = new AbortController();
    api
      .objects(token, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setObjects(data.objects);
          setLoading(false);
        }
      })
      .catch((failure) => {
        if (!controller.signal.aborted && !onError(failure)) {
          setError(failure.message);
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [token, onError, revision, refresh]);
  useEffect(() => {
    if (!chosen) return;
    const controller = new AbortController();
    const [kind, ...rest] = chosen.split(":");
    api
      .ddl(rest.join(":"), kind, token, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setDdl({ ...data, requestKey });
          setText(data.sql);
        }
      })
      .catch((failure) => {
        if (!controller.signal.aborted && !onError(failure))
          setError(failure.message);
      });
    return () => controller.abort();
  }, [chosen, token, onError, revision, refresh, requestKey]);
  function reset(value) {
    setChosen(value);
    setDdl(null);
    setText("");
    setError("");
    setNotice("");
  }
  async function copy() {
    setError("");
    setNotice("");
    try {
      await navigator.clipboard.writeText(text);
      setNotice("DDL copied.");
    } catch {
      setError(
        "Clipboard access is unavailable. Select the DDL text to copy it manually.",
      );
    }
  }
  function download() {
    setError("");
    setNotice("");
    let url;
    let link;
    try {
      url = URL.createObjectURL(
        new Blob([text], { type: "text/plain;charset=utf-8" }),
      );
      link = document.createElement("a");
      link.href = url;
      link.download = `${currentDdl.kind.toLowerCase().replaceAll(" ", "-")}-${currentDdl.name.replace(/[^a-z0-9_-]/gi, "_")}.sql`;
      document.body.appendChild(link);
      link.click();
      setNotice("SQL file download requested. Check your browser's downloads.");
    } catch {
      setError(
        "The SQL file could not be downloaded. Copy the text or try again.",
      );
    } finally {
      link?.remove();
      if (url) setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  }
  return (
    <section className="tool-page" aria-label="DDL tools">
      <h1>Object DDL</h1>
      <p className="muted">
        Generate logical creation SQL for tables, views, stored PL/SQL and
        ordinary independent indexes. Unsupported definitions are reported
        explicitly. Edit or export the text, or open it in the SQL editor for
        execution.
      </p>
      <div className="action-row">
        <label htmlFor="ddl-object">Object</label>
        <select
          id="ddl-object"
          value={chosen}
          disabled={loading}
          onChange={(e) => reset(e.target.value)}
        >
          <option value="">Select an object</option>
          {objects.map((o) => (
            <option key={`${o.kind}:${o.name}`} value={`${o.kind}:${o.name}`}>
              {o.kind} · {o.name}
            </option>
          ))}
        </select>
        <button
          disabled={loading}
          onClick={() => {
            reset(chosen);
            setLoading(true);
            setRefresh(refresh + 1);
          }}
        >
          Refresh objects and DDL
        </button>
      </div>
      {loading && <Loading>Loading objects…</Loading>}
      {!loading && objects.length === 0 && !error && (
        <p>No supported object categories belong to this account.</p>
      )}
      {error && <Notice>{error}</Notice>}
      {chosen && !currentDdl && !error && (
        <Loading>Loading object DDL…</Loading>
      )}
      {currentDdl && (
        <>
          <p className="subtle">
            Source: {currentDdl.source}. Editing this text does not change
            Oracle until you execute it.
          </p>
          <label htmlFor="generated-ddl">Creation DDL</label>
          <SqlText
            id="generated-ddl"
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={262144}
          />
          <div className="action-row">
            <button disabled={!text.trim()} onClick={copy}>
              Copy DDL
            </button>
            <button disabled={!text.trim()} onClick={download}>
              Export .sql
            </button>
            <button
              disabled={!text.trim() || textBytes > 65536}
              onClick={() => onEdit(text)}
            >
              Edit in SQL editor
            </button>
          </div>
          {textBytes > 65536 && (
            <p>
              Export this definition and split it into scripts of at most 64 KiB
              before execution.
            </p>
          )}
          <ul className="ddl-notes">
            {currentDdl.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </>
      )}
      {notice && <p role="status">{notice}</p>}
    </section>
  );
}
