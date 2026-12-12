import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading, Notice } from "./Status.jsx";
import BrowseControls from "./BrowseControls.jsx";

const defaultBrowsing = () => ({
  offset: 0,
  limit: 200,
  filters: [],
  sort_column: null,
  direction: "ASC",
});

export function Cell({ value }) {
  if (value === null) return <span className="null-value">NULL</span>;
  if (typeof value === "object") {
    if (value.kind === "truncated")
      return (
        <span>
          {value.text}
          <span className="cell-note"> … [truncated]</span>
        </span>
      );
    return (
      <span className="cell-note">
        [{value.data_type}: preview unavailable]
      </span>
    );
  }
  return value;
}

function lengthLabel(column) {
  if (["CHAR", "NCHAR", "VARCHAR2", "NVARCHAR2"].includes(column.data_type)) {
    return column.char_semantics === "C"
      ? `${column.char_length} char`
      : `${column.byte_length} bytes`;
  }
  return column.data_type === "RAW" ? `${column.byte_length} bytes` : "—";
}

export default function TableDetails({
  name,
  sessionToken,
  onSessionError,
  onDdl,
}) {
  const [state, setState] = useState({ loading: true });
  const [revision, setRevision] = useState(0);
  const [options, setOptions] = useState(defaultBrowsing);
  const [draft, setDraft] = useState(defaultBrowsing);

  useEffect(() => {
    const controller = new AbortController();
    api
      .browse(name, options, sessionToken, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, loading: false });
      })
      .catch((error) => {
        if (!controller.signal.aborted && !onSessionError(error))
          setState((previous) => ({
            columns: previous.columns,
            error: error.message,
            loading: false,
          }));
      });
    return () => controller.abort();
  }, [name, sessionToken, revision, options, onSessionError]);

  function refresh() {
    setState((previous) => ({
      loading: true,
      columns: previous.data?.columns || previous.columns,
    }));
    setOptions((previous) => ({ ...previous, offset: 0 }));
    setRevision((value) => value + 1);
  }

  const { data, loading, error } = state;
  const columns = data?.columns || state.columns;
  function apply(next) {
    setState({ loading: true, columns });
    setOptions(next);
  }
  return (
    <>
      <div className="detail-heading">
        <div>
          <p className="eyebrow">
            TABLE EXPLORER <span>/</span> TABLE
          </p>
          <h1>{name}</h1>
          <p className="muted">Structure and data from your Oracle schema.</p>
        </div>
        <div className="action-row">
          {onDdl && <button onClick={onDdl}>View DDL</button>}
          <button onClick={refresh} disabled={loading}>
            ↻ <span>Refresh table</span>
          </button>
        </div>
      </div>
      {loading && <Loading>Loading table structure and records…</Loading>}
      {error && <Notice>{error}</Notice>}
      {columns && (
        <BrowseControls
          columns={columns}
          draft={draft}
          setDraft={setDraft}
          disabled={loading}
          supported={data?.preview.paging_supported !== false}
          onApply={() => apply({ ...draft, offset: 0 })}
          onReset={() => {
            const reset = defaultBrowsing();
            setDraft(reset);
            apply(reset);
          }}
        />
      )}
      {data && (
        <>
          <section className="data-panel" aria-labelledby="structure-title">
            <div className="panel-heading">
              <h2 id="structure-title">
                Column structure{" "}
                <span className="count">{data.columns.length}</span>
              </h2>
              <span className="subtle">Oracle metadata</span>
            </div>
            <div
              className="table-scroll structure-scroll"
              tabIndex={0}
              role="region"
              aria-label="Column structure"
            >
              <table>
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">Column name</th>
                    <th scope="col">Data type</th>
                    <th scope="col">Length</th>
                    <th scope="col">Precision</th>
                    <th scope="col">Scale</th>
                    <th scope="col">Nullable</th>
                  </tr>
                </thead>
                <tbody>
                  {data.columns.map((column) => (
                    <tr key={column.name}>
                      <td className="row-number">{column.position}</td>
                      <th scope="row" className="code">
                        {column.name}
                      </th>
                      <td className="code type-name">
                        {column.type_owner ? `${column.type_owner}.` : ""}
                        {column.data_type}
                      </td>
                      <td>{lengthLabel(column)}</td>
                      <td>{column.precision ?? "—"}</td>
                      <td>{column.scale ?? "—"}</td>
                      <td>
                        <span
                          className={column.nullable ? "nullable" : "required"}
                        >
                          {column.nullable ? "Yes" : "No"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="data-panel" aria-labelledby="preview-title">
            <div className="panel-heading">
              <h2 id="preview-title">
                Data preview{" "}
                <span className="count">{data.preview.rows.length}</span>
              </h2>
              <span className="tag">Read only</span>
            </div>
            {data.preview.rows.length ? (
              <div
                className="table-scroll preview-scroll"
                tabIndex={0}
                role="region"
                aria-label="Table records"
              >
                <table>
                  <thead>
                    <tr>
                      <th scope="col" className="row-number">
                        #
                      </th>
                      {data.preview.columns.map((column) => (
                        <th scope="col" className="code" key={column}>
                          {column}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.preview.rows.map((row, index) => (
                      <tr key={index}>
                        <td className="row-number">
                          {(data.preview.offset || 0) + index + 1}
                        </td>
                        {row.map((value, columnIndex) => (
                          <td
                            className="data-cell"
                            key={data.preview.columns[columnIndex]}
                          >
                            <Cell value={value} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty-state small">
                <h3>
                  {options.filters.length || options.offset
                    ? "No rows match this page"
                    : "This table has no rows"}
                </h3>
                <p>
                  Column structure is available above. Refresh to check for new
                  records, or reset your filters and page.
                </p>
              </div>
            )}
            <div className="preview-footer">
              <span>
                {data.preview.has_more
                  ? `Showing ${data.preview.limit} rows. More rows are available.`
                  : `${data.preview.rows.length} ${data.preview.rows.length === 1 ? "row" : "rows"} returned.`}
              </span>
              <span>
                {data.preview.ordering || "Bounded preview"} · Up to{" "}
                {data.preview.limit} rows
              </span>
            </div>
            {data.preview.paging_supported !== false && (
              <div className="page-controls action-row">
                <button
                  disabled={options.offset === 0}
                  onClick={() =>
                    apply({
                      ...options,
                      offset: Math.max(0, options.offset - options.limit),
                    })
                  }
                >
                  Previous records
                </button>
                <span>
                  Page {Math.floor(options.offset / options.limit) + 1}
                </span>
                <button
                  disabled={
                    !data.preview.has_more ||
                    options.offset + options.limit >
                      (data.preview.max_offset ?? 10000)
                  }
                  onClick={() =>
                    apply({
                      ...options,
                      offset: options.offset + options.limit,
                    })
                  }
                >
                  Next records
                </button>
                {data.preview.has_more &&
                  options.offset + options.limit >
                    (data.preview.max_offset ?? 10000) && (
                    <span>
                      Browsing limit reached. Narrow the filters to continue.
                    </span>
                  )}
              </div>
            )}
            <p className="preview-note">
              Long values are limited to{" "}
              {data.preview.cell_limit.toLocaleString()} characters and marked
              when truncated. Specialized types are labeled when preview is
              unavailable. Local time zone timestamps use UTC.
            </p>
            {data.preview.omitted_columns > 0 && (
              <p className="info-message">
                {data.preview.omitted_columns} columns are omitted from the
                preview to limit memory use. The full structure is shown above.
              </p>
            )}
          </section>
        </>
      )}
    </>
  );
}
