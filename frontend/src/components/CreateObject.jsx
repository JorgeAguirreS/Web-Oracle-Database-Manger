import { useState } from "react";
import { api } from "../api.js";
import ConfirmAction from "./ConfirmAction.jsx";
import SqlResults from "./SqlResults.jsx";
import SqlText from "./SqlText.jsx";
import { Notice } from "./Status.jsx";

const types = [
  "VARCHAR2",
  "NVARCHAR2",
  "CHAR",
  "NCHAR",
  "NUMBER",
  "DATE",
  "TIMESTAMP",
  "TIMESTAMP WITH TIME ZONE",
  "RAW",
  "CLOB",
  "NCLOB",
  "BLOB",
  "BINARY_FLOAT",
  "BINARY_DOUBLE",
];
const newColumn = () => ({
  name: "",
  data_type: "VARCHAR2",
  size: 100,
  precision: null,
  scale: null,
  fractional_seconds: 6,
  nullable: true,
  primary_key: false,
});

export default function CreateObject({
  kind,
  token,
  run,
  busy,
  onError,
  onTransaction,
}) {
  const [name, setName] = useState("");
  const [columns, setColumns] = useState([newColumn()]);
  const [selectSql, setSelectSql] = useState("");
  const [preview, setPreview] = useState(null);
  const [confirmation, setConfirmation] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const definition =
    kind === "table"
      ? { kind, name, columns }
      : { kind, name, select_sql: selectSql };
  function editColumn(index, key, value) {
    setPreview(null);
    setResult(null);
    setColumns(
      columns.map((c, i) => (i !== index ? c : { ...c, [key]: value })),
    );
  }
  function moveColumn(index, direction) {
    const target = index + direction;
    if (target < 0 || target >= columns.length) return;
    setColumns((current) => {
      const reordered = [...current];
      const [moved] = reordered.splice(index, 1);
      reordered.splice(target, 0, moved);
      return reordered;
    });
    setPreview(null);
    setResult(null);
  }
  function fail(failure) {
    if (failure.status === 0) onTransaction(null);
    if (!onError(failure))
      setError(
        failure.status === 0
          ? `${failure.message} Check the object list before retrying; creation may have completed.`
          : failure.message,
      );
  }
  async function generate(event) {
    event.preventDefault();
    setError("");
    setResult(null);
    setPreview(null);
    await run(
      async () => {
        const data = await api.previewObject(definition, token);
        setPreview({ ...data, definition });
      },
      fail,
      false,
    );
  }
  async function create() {
    const snapshot = confirmation;
    setConfirmation(null);
    setError("");
    setResult(null);
    await run(async () => {
      const data = await api.createObject(
        { ...snapshot.definition, confirmed: true },
        token,
      );
      setResult(data);
      onTransaction(data.transaction_pending);
      if (data.completed) setPreview(null);
    }, fail);
  }
  return (
    <section className="tool-page" aria-label={`Create ${kind}`}>
      <h1>Create {kind}</h1>
      <p className="muted">
        Define the object, preview its SQL, then confirm creation. Existing
        objects are never replaced by this form.
      </p>
      <form onSubmit={generate}>
        <fieldset disabled={busy || !!confirmation}>
          <label htmlFor="object-name">
            {kind === "table" ? "Table" : "View"} name
          </label>
          <input
            id="object-name"
            value={name}
            maxLength={128}
            required
            onChange={(e) => {
              setName(e.target.value);
              setPreview(null);
            }}
          />
          <p className="subtle">
            Simple Oracle names are normalized to uppercase. Use the SQL editor
            for quoted names.
          </p>
          {kind === "table" ? (
            <>
              <div className="column-builder">
                {columns.map((column, index) => (
                  <section
                    className="column-definition"
                    key={index}
                    aria-label={`Column ${index + 1}`}
                  >
                    <h3>Column {index + 1}</h3>
                    <div className="column-order">
                      <button
                        type="button"
                        aria-label={`Move column ${index + 1} up`}
                        disabled={index === 0}
                        onClick={() => moveColumn(index, -1)}
                      >
                        Move up
                      </button>
                      <button
                        type="button"
                        aria-label={`Move column ${index + 1} down`}
                        disabled={index === columns.length - 1}
                        onClick={() => moveColumn(index, 1)}
                      >
                        Move down
                      </button>
                    </div>
                    <div className="column-fields">
                      <label>
                        Name
                        <input
                          aria-label={`Column ${index + 1} name`}
                          value={column.name}
                          required
                          maxLength={128}
                          onChange={(e) =>
                            editColumn(index, "name", e.target.value)
                          }
                        />
                      </label>
                      <label>
                        Oracle type
                        <select
                          aria-label={`Column ${index + 1} type`}
                          value={column.data_type}
                          onChange={(e) =>
                            editColumn(index, "data_type", e.target.value)
                          }
                        >
                          {types.map((type) => (
                            <option key={type}>{type}</option>
                          ))}
                        </select>
                      </label>
                      {[
                        "VARCHAR2",
                        "NVARCHAR2",
                        "CHAR",
                        "NCHAR",
                        "RAW",
                      ].includes(column.data_type) && (
                        <label>
                          Size
                          <input
                            aria-label={`Column ${index + 1} size`}
                            type="number"
                            required
                            min="1"
                            max="4000"
                            value={column.size ?? ""}
                            onChange={(e) =>
                              editColumn(
                                index,
                                "size",
                                e.target.value ? Number(e.target.value) : null,
                              )
                            }
                          />
                        </label>
                      )}
                      {column.data_type === "NUMBER" && (
                        <>
                          <label>
                            Precision
                            <input
                              aria-label={`Column ${index + 1} precision`}
                              type="number"
                              min="1"
                              max="38"
                              value={column.precision ?? ""}
                              onChange={(e) =>
                                editColumn(
                                  index,
                                  "precision",
                                  e.target.value
                                    ? Number(e.target.value)
                                    : null,
                                )
                              }
                            />
                          </label>
                          <label>
                            Scale
                            <input
                              aria-label={`Column ${index + 1} scale`}
                              type="number"
                              min="-84"
                              max="127"
                              value={column.scale ?? ""}
                              onChange={(e) =>
                                editColumn(
                                  index,
                                  "scale",
                                  e.target.value
                                    ? Number(e.target.value)
                                    : null,
                                )
                              }
                            />
                          </label>
                        </>
                      )}
                      {column.data_type.startsWith("TIMESTAMP") && (
                        <label>
                          Fractional seconds
                          <input
                            aria-label={`Column ${index + 1} fractional seconds`}
                            type="number"
                            min="0"
                            max="9"
                            value={column.fractional_seconds}
                            onChange={(e) =>
                              editColumn(
                                index,
                                "fractional_seconds",
                                Number(e.target.value),
                              )
                            }
                          />
                        </label>
                      )}
                      <label className="check-label">
                        <input
                          type="checkbox"
                          checked={column.nullable && !column.primary_key}
                          disabled={column.primary_key}
                          onChange={(e) =>
                            editColumn(index, "nullable", e.target.checked)
                          }
                        />
                        Nullable
                      </label>
                      <label className="check-label">
                        <input
                          aria-label={`Column ${index + 1} primary key`}
                          type="checkbox"
                          checked={column.primary_key}
                          onChange={(e) =>
                            editColumn(index, "primary_key", e.target.checked)
                          }
                        />
                        Primary key
                      </label>
                      <button
                        type="button"
                        aria-label={`Remove column ${index + 1}`}
                        disabled={columns.length === 1}
                        onClick={() => {
                          setColumns(columns.filter((_, i) => i !== index));
                          setPreview(null);
                        }}
                      >
                        Remove
                      </button>
                    </div>
                  </section>
                ))}
              </div>
              <button
                type="button"
                disabled={columns.length >= 64}
                onClick={() => {
                  setColumns([...columns, newColumn()]);
                  setPreview(null);
                }}
              >
                Add column
              </button>
              <p className="subtle">
                Select multiple primary-key columns to create a composite key.
                VARCHAR2 and CHAR sizes use bytes; national character types use
                characters.
              </p>
            </>
          ) : (
            <>
              <label htmlFor="view-select">View SELECT definition</label>
              <SqlText
                id="view-select"
                value={selectSql}
                required
                maxLength={65000}
                onChange={(e) => {
                  setSelectSql(e.target.value);
                  setPreview(null);
                }}
              />
            </>
          )}
          <button className="primary-button" type="submit">
            Preview SQL
          </button>
        </fieldset>
      </form>
      {error && <Notice>{error}</Notice>}
      {preview && (
        <section className="ddl-preview">
          <h2>SQL preview</h2>
          <pre>{preview.sql}</pre>
          <p className="warning-message">{preview.warning}</p>
          <button disabled={busy} onClick={() => setConfirmation(preview)}>
            Create {kind}
          </button>
        </section>
      )}
      <SqlResults result={result} />
      {confirmation && (
        <ConfirmAction
          title={`Confirm create ${kind}`}
          onCancel={() => setConfirmation(null)}
          onConfirm={create}
        >
          <p>{confirmation.warning}</p>
          <pre>{confirmation.sql}</pre>
        </ConfirmAction>
      )}
    </section>
  );
}
