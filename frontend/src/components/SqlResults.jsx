import { Cell } from "./TableDetails.jsx";
import { downloadCsv } from "../csv.js";
import { useState } from "react";

export default function SqlResults({ result }) {
  const [exportStatus, setExportStatus] = useState(null);
  if (!result) return null;
  return (
    <section aria-label="SQL execution results" className="sql-results">
      <h2>{result.completed ? "Execution completed" : "Execution stopped"}</h2>
      {exportStatus?.result === result && (
        <p role={exportStatus.error ? "alert" : "status"}>
          {exportStatus.message}
        </p>
      )}
      <p>
        {result.results.length} of {result.statement_count} statements executed.
        {result.transaction_pending
          ? " A transaction is pending. Commit or roll back explicitly."
          : " No transaction is pending."}
      </p>
      {!result.completed && (
        <p className="warning-message">
          Earlier successful statements remain in effect. DDL may have committed
          earlier changes.
        </p>
      )}
      {result.results.map((item) => (
        <article key={item.index} className="data-panel">
          <div className="panel-heading">
            <h3>
              Statement {item.index} · Line {item.line} ·{" "}
              {item.kind.toUpperCase()}
            </h3>
            <span>{item.elapsed_ms} ms</span>
            {item.preview && (
              <button
                onClick={() => {
                  try {
                    downloadCsv(item.preview, item.index);
                    setExportStatus({
                      result,
                      message: `Statement ${item.index} CSV download requested. Only displayed rows are included.`,
                    });
                  } catch {
                    setExportStatus({
                      result,
                      error: true,
                      message:
                        "CSV download is unavailable. Try again or copy the displayed records.",
                    });
                  }
                }}
              >
                Export statement {item.index} CSV
              </button>
            )}
          </div>
          {item.error && (
            <p className="error-message" role="alert">
              {item.error.code}: {item.error.message}
              {item.error.offset > 0 &&
                ` (Oracle character offset ${item.error.offset}; query offsets include the result-limit wrapper.)`}
            </p>
          )}
          {item.warning && <p className="warning-message">{item.warning}</p>}
          {item.success && !item.preview && (
            <p className="result-message">
              {item.row_count === null
                ? "Statement completed."
                : `${item.row_count} rows affected.`}
            </p>
          )}
          {item.preview && (
            <>
              <div
                className="table-scroll"
                tabIndex={0}
                role="region"
                aria-label={`Statement ${item.index} records`}
              >
                <table>
                  <thead>
                    <tr>
                      {item.preview.columns.map((name, i) => (
                        <th key={i} scope="col">
                          {name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {item.preview.rows.map((row, i) => (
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
              <p className="preview-note">
                {item.preview.rows.length} rows displayed
                {item.preview.has_more ? "; more rows are available" : ""}. Up
                to {item.preview.limit} rows and {item.preview.cell_limit}{" "}
                characters per cell.
                {item.preview.budget_exhausted &&
                  " The script's result-size budget was reached."}
                {
                  " CSV exports only these displayed rows. NULL is \\N; truncated values are marked. Formula-like cells receive a leading apostrophe for spreadsheet safety."
                }
              </p>
            </>
          )}
        </article>
      ))}
    </section>
  );
}
