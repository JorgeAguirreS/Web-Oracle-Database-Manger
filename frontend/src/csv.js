export function csvValue(value) {
  if (value === null) return "\\N";
  if (typeof value === "object") {
    if (value.kind === "truncated") return `${value.text} … [truncated]`;
    return `[${value.data_type || "value"}: preview unavailable]`;
  }
  return String(value);
}

export function csvField(value) {
  let text = csvValue(value);
  // Spreadsheet applications can execute formulas even in quoted CSV fields.
  if (/^[\u0000-\u0020]*[=+@-]/u.test(text) || /^[\t\r\n]/u.test(text))
    text = `'${text}`;
  return `"${text.replaceAll('"', '""')}"`;
}

export function resultCsv(preview) {
  return (
    "\uFEFF" +
    [preview.columns, ...preview.rows]
      .map((row) => row.map(csvField).join(","))
      .join("\r\n") +
    "\r\n"
  );
}

export function downloadCsv(preview, statement) {
  const url = URL.createObjectURL(
    new Blob([resultCsv(preview)], { type: "text/csv;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `query-${statement}.csv`;
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
