import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Cell } from "./TableDetails.jsx";
import { SqlCode } from "./SqlText.jsx";
import { Loading, Notice } from "./Status.jsx";

function MetadataSection({ section }) {
  return (
    <section className="data-panel">
      <div className="panel-heading">
        <h3>{section.title}</h3>
      </div>
      {section.notice && <p className="warning-message">{section.notice}</p>}
      {section.rows.length ? (
        <div
          className="table-scroll"
          tabIndex={0}
          role="region"
          aria-label={section.title}
        >
          <table>
            <thead>
              <tr>
                {section.columns.map((label, i) => (
                  <th key={i}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {section.rows.map((row, i) => (
                <tr key={i}>
                  {row.map((value, j) => (
                    <td className="data-cell" key={j}>
                      <Cell value={value} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        !section.restricted && (
          <p className="result-message">
            No metadata rows are reported for this section.
          </p>
        )
      )}
      {section.has_more && (
        <p className="warning-message">
          Only the first 200 metadata rows are shown in this section.
        </p>
      )}
    </section>
  );
}

export default function ObjectDetails({ category, object, token, onError }) {
  const [state, setState] = useState({ loading: true });
  const [revision, setRevision] = useState(0);
  const [sourceOffset, setSourceOffset] = useState(0);
  const [sourceHistory, setSourceHistory] = useState([]);
  const [preview, setPreview] = useState(null);
  const [previewRequested, setPreviewRequested] = useState(false);
  const { name, owner } = object;
  useEffect(() => {
    const controller = new AbortController();
    api
      .objectDetail(
        category,
        { name, ...(owner ? { owner } : {}), source_offset: sourceOffset },
        token,
        controller.signal,
      )
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, loading: false });
      })
      .catch((failure) => {
        if (!controller.signal.aborted && !onError(failure))
          setState({ error: failure.message, loading: false });
      });
    return () => controller.abort();
  }, [category, name, owner, sourceOffset, revision, token, onError]);
  useEffect(() => {
    if (!previewRequested) return;
    const controller = new AbortController();
    api
      .viewPreview(
        { name, ...(owner ? { owner } : {}) },
        token,
        controller.signal,
      )
      .then((data) => {
        if (!controller.signal.aborted) setPreview({ data });
      })
      .catch((failure) => {
        if (!controller.signal.aborted && !onError(failure))
          setPreview({ error: failure.message });
      });
    return () => controller.abort();
  }, [name, owner, previewRequested, token, onError]);
  function refresh() {
    setState({ loading: true });
    setPreview(null);
    setPreviewRequested(false);
    setSourceOffset(0);
    setSourceHistory([]);
    setRevision(revision + 1);
  }
  const data = state.data;
  return (
    <section className="object-details" aria-label="Object details">
      <div className="detail-heading">
        <div>
          <p className="eyebrow">{category.toUpperCase()}</p>
          <h2>{name}</h2>
        </div>
        <button disabled={state.loading} onClick={refresh}>
          Refresh object details
        </button>
      </div>
      {state.loading && <Loading>Reading object metadata…</Loading>}
      {state.error && <Notice>{state.error}</Notice>}
      {data && (
        <>
          <dl className="object-properties">
            {Object.entries(data.properties).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>
                  <Cell value={value} />
                </dd>
              </div>
            ))}
          </dl>
          {data.notes.map((note) => (
            <p className="info-message" key={note}>
              {note}
            </p>
          ))}
          {data.definition !== undefined && (
            <section>
              <h3>View SELECT definition</h3>
              <SqlCode value={data.definition || ""} />
            </section>
          )}
          {data.sections.map((section) => (
            <MetadataSection key={section.title} section={section} />
          ))}
          {data.source && (
            <section aria-label="Stored source">
              <h3>Stored source</h3>
              <p className="subtle">
                Up to 200 lines / 65,536 characters per page. Wrapped source is
                shown as stored and cannot be decoded here.
              </p>
              {data.source.lines.length ? (
                <>
                  <p>
                    Lines {data.source.lines[0].line}–
                    {data.source.lines.at(-1).line}; types{" "}
                    {Array.from(
                      new Set(data.source.lines.map((line) => line.type)),
                    ).join(", ")}
                    .
                  </p>
                  <SqlCode
                    value={data.source.lines.map((line) => line.text).join("")}
                  />
                </>
              ) : (
                <p>No source is visible to this account.</p>
              )}
              {data.source.truncated && (
                <p>
                  The source page reached its character limit. Continue on the
                  next page.
                </p>
              )}
              <div className="action-row">
                <button
                  disabled={!sourceHistory.length}
                  onClick={() => {
                    setState({ loading: true });
                    setSourceOffset(sourceHistory.at(-1));
                    setSourceHistory(sourceHistory.slice(0, -1));
                  }}
                >
                  Previous source lines
                </button>
                <button
                  disabled={!data.source.has_more}
                  onClick={() => {
                    setState({ loading: true });
                    setSourceHistory([...sourceHistory, sourceOffset]);
                    setSourceOffset(data.source.next_offset);
                  }}
                >
                  Next source lines
                </button>
              </div>
            </section>
          )}
          {category === "views" && (
            <section>
              <button
                disabled={previewRequested}
                onClick={() => setPreviewRequested(true)}
              >
                Preview view data
              </button>
              {previewRequested && !preview && (
                <Loading>Loading bounded view records…</Loading>
              )}
              {preview?.error && <Notice>{preview.error}</Notice>}
              {preview?.data && (
                <>
                  <MetadataSection
                    section={{
                      title: "View records",
                      columns: preview.data.preview.columns,
                      rows: preview.data.preview.rows,
                    }}
                  />
                  <p className="preview-note">
                    Up to 200 rows, 64 columns and 500 characters per cell.{" "}
                    {preview.data.preview.has_more
                      ? "More rows are available."
                      : "End of preview."}{" "}
                    {preview.data.preview.omitted_columns > 0 &&
                      `${preview.data.preview.omitted_columns} columns omitted.`}
                  </p>
                </>
              )}
            </section>
          )}
        </>
      )}
    </section>
  );
}
