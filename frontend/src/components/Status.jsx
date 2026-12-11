export function Notice({ children }) {
  return (
    <div className="notice" role="alert">
      {children}
    </div>
  );
}

export function Loading({ children = "Loading…" }) {
  return (
    <div className="loading" role="status">
      <span className="spinner" aria-hidden="true" />
      {children}
    </div>
  );
}

export function Brand({ compact = false }) {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden="true">
        DB
      </span>
      <div>
        <strong>Oracle Database Manager</strong>
        {!compact && <span className="brand-subtitle">Database workspace</span>}
      </div>
    </div>
  );
}
