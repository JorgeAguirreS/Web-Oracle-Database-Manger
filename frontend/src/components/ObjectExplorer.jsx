import { useEffect, useState } from "react";
import { api } from "../api.js";
import ObjectDetails from "./ObjectDetails.jsx";
import { Loading, Notice } from "./Status.jsx";

const categories = [
  "views",
  "packages",
  "procedures",
  "functions",
  "sequences",
  "triggers",
  "indexes",
  "tablespaces",
  "users",
];

export default function ObjectExplorer({ token, onError }) {
  const [category, setCategory] = useState("views");
  const [scope, setScope] = useState("own");
  const [search, setSearch] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ loading: true });
  const [selected, setSelected] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    api
      .catalog(
        category,
        { scope, search: appliedSearch, offset },
        token,
        controller.signal,
      )
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, loading: false });
      })
      .catch((error) => {
        if (!controller.signal.aborted && !onError(error))
          setState({ error: error.message, loading: false });
      });
    return () => controller.abort();
  }, [category, scope, appliedSearch, offset, revision, token, onError]);

  function reset() {
    setSelected(null);
    setState({ loading: true });
  }
  return (
    <section
      className="tool-page object-explorer"
      aria-label="Oracle object explorer"
    >
      <h1>Object explorer</h1>
      <p className="muted">
        Inspect real dictionary metadata using your Oracle account's privileges.
      </p>
      <form
        className="catalog-filters"
        onSubmit={(event) => {
          event.preventDefault();
          reset();
          setOffset(0);
          setAppliedSearch(search);
          setRevision(revision + 1);
        }}
      >
        <label>
          Object category
          <select
            value={category}
            onChange={(event) => {
              reset();
              setCategory(event.target.value);
              setOffset(0);
              setSearch("");
              setAppliedSearch("");
            }}
          >
            {categories.map((kind) => (
              <option key={kind} value={kind}>
                {kind[0].toUpperCase() + kind.slice(1)}
              </option>
            ))}
          </select>
        </label>
        {!["users", "tablespaces"].includes(category) && (
          <label>
            Object scope
            <select
              value={scope}
              onChange={(event) => {
                reset();
                setScope(event.target.value);
                setOffset(0);
              }}
            >
              <option value="own">My schema</option>
              <option value="accessible">All accessible schemas</option>
            </select>
          </label>
        )}
        <label>
          Search object names
          <input
            value={search}
            maxLength={128}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <button type="submit">Search objects</button>
        <button
          type="button"
          disabled={state.loading}
          onClick={() => {
            reset();
            setRevision(revision + 1);
          }}
        >
          Refresh objects
        </button>
      </form>
      {state.loading && <Loading>Loading Oracle objects…</Loading>}
      {state.error && <Notice>{state.error}</Notice>}
      {state.data && (
        <>
          <p
            className={
              state.data.restricted ? "warning-message" : "info-message"
            }
          >
            {state.data.notice} Source: {state.data.source}.
          </p>
          {state.data.items.length ? (
            <div
              className="table-scroll catalog-list"
              tabIndex={0}
              role="region"
              aria-label="Oracle object list"
            >
              <table>
                <thead>
                  <tr>
                    <th>Object</th>
                    <th>Owner</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {state.data.items.map((item) => (
                    <tr key={`${item.owner}:${item.name}`}>
                      <td>
                        <button
                          className="object-link"
                          aria-current={
                            selected?.name === item.name &&
                            selected?.owner === item.owner
                              ? "true"
                              : undefined
                          }
                          onClick={() => setSelected(item)}
                        >
                          {item.name}
                        </button>
                      </td>
                      <td>{item.owner || "—"}</td>
                      <td>{item.status || "Not reported"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>No visible objects match this category and search.</p>
          )}
          <div className="action-row">
            <button
              disabled={offset === 0}
              onClick={() => {
                reset();
                setOffset(Math.max(0, offset - state.data.limit));
              }}
            >
              Previous objects
            </button>
            <span>Page {Math.floor(offset / state.data.limit) + 1}</span>
            <button
              disabled={!state.data.has_more}
              onClick={() => {
                reset();
                setOffset(offset + state.data.limit);
              }}
            >
              Next objects
            </button>
          </div>
        </>
      )}
      {selected && (
        <ObjectDetails
          key={`${category}:${selected.owner}:${selected.name}`}
          category={category}
          object={selected}
          token={token}
          onError={onError}
        />
      )}
    </section>
  );
}
