const operators = [
  ["eq", "Equals"],
  ["ne", "Does not equal"],
  ["contains", "Contains"],
  ["starts_with", "Starts with"],
  ["lt", "Less than"],
  ["lte", "At most"],
  ["gt", "Greater than"],
  ["gte", "At least"],
  ["is_null", "Is NULL"],
  ["is_not_null", "Is not NULL"],
];

export default function BrowseControls({
  columns,
  draft,
  setDraft,
  onApply,
  onReset,
  disabled,
  supported,
}) {
  const available = columns.filter((c) => c.filter_type);
  function updateFilter(index, patch) {
    setDraft({
      ...draft,
      filters: draft.filters.map((f, i) =>
        i === index ? { ...f, ...patch } : f,
      ),
    });
  }
  return (
    <form
      className="browse-controls"
      onSubmit={(event) => {
        event.preventDefault();
        onApply();
      }}
    >
      <fieldset disabled={disabled || !supported}>
        <legend>Browse table records</legend>
        <div className="catalog-filters">
          <label>
            Rows per page
            <select
              value={draft.limit}
              onChange={(e) =>
                setDraft({ ...draft, limit: Number(e.target.value) })
              }
            >
              {[50, 100, 200].map((limit) => (
                <option key={limit} value={limit}>
                  {limit}
                </option>
              ))}
            </select>
          </label>
          <label>
            Sort records by
            <select
              value={draft.sort_column || ""}
              onChange={(e) =>
                setDraft({ ...draft, sort_column: e.target.value || null })
              }
            >
              <option value="">Stable row order</option>
              {available.map((col) => (
                <option key={col.name} value={col.name}>
                  {col.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Sort direction
            <select
              disabled={!draft.sort_column}
              value={draft.direction}
              onChange={(e) =>
                setDraft({ ...draft, direction: e.target.value })
              }
            >
              <option value="ASC">Ascending</option>
              <option value="DESC">Descending</option>
            </select>
          </label>
        </div>
        {draft.filters.map((filter, index) => {
          const column = available.find((c) => c.name === filter.column);
          const isNull = ["is_null", "is_not_null"].includes(filter.operator);
          return (
            <div className="record-filter" key={index}>
              <label>
                Filter {index + 1} column
                <select
                  value={filter.column}
                  onChange={(e) =>
                    updateFilter(index, {
                      column: e.target.value,
                      operator: "eq",
                      value: "",
                    })
                  }
                >
                  {available.map((col) => (
                    <option key={col.name} value={col.name}>
                      {col.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Filter {index + 1} comparison
                <select
                  value={filter.operator}
                  onChange={(e) =>
                    updateFilter(index, { operator: e.target.value })
                  }
                >
                  {operators
                    .filter(
                      ([op]) =>
                        column?.filter_type === "text" ||
                        !["contains", "starts_with"].includes(op),
                    )
                    .map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                Filter {index + 1} value
                <input
                  value={filter.value || ""}
                  disabled={isNull}
                  required={!isNull}
                  maxLength={500}
                  placeholder={
                    column?.filter_type === "datetime"
                      ? "YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS"
                      : "Literal value"
                  }
                  onChange={(e) =>
                    updateFilter(index, { value: e.target.value })
                  }
                />
              </label>
              {column?.filter_type === "text" && !isNull && (
                <label className="check-label">
                  <input
                    type="checkbox"
                    checked={filter.case_sensitive}
                    onChange={(e) =>
                      updateFilter(index, { case_sensitive: e.target.checked })
                    }
                  />
                  Match case for filter {index + 1}
                </label>
              )}
              <button
                type="button"
                aria-label={`Remove filter ${index + 1}`}
                onClick={() =>
                  setDraft({
                    ...draft,
                    filters: draft.filters.filter((_, i) => i !== index),
                  })
                }
              >
                Remove
              </button>
            </div>
          );
        })}
        <div className="action-row">
          <button
            type="button"
            disabled={draft.filters.length >= 3 || !available.length}
            onClick={() =>
              setDraft({
                ...draft,
                filters: [
                  ...draft.filters,
                  {
                    column: available[0].name,
                    operator: "eq",
                    value: "",
                    case_sensitive: false,
                  },
                ],
              })
            }
          >
            Add record filter
          </button>
          <button type="submit">Apply browsing</button>
          <button type="button" onClick={onReset}>
            Reset browsing
          </button>
        </div>
      </fieldset>
      <p className="subtle">
        Up to three filters, combined with AND. Text wildcards are treated
        literally. Pages are not a snapshot; concurrent changes can shift
        records.
      </p>
      {!supported && (
        <p className="warning-message">
          This table supports the initial preview only. Use the SQL editor for
          custom queries.
        </p>
      )}
    </form>
  );
}
