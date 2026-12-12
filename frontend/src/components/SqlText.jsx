import { useMemo, useRef } from "react";
import { highlightSql } from "../sqlHighlight.js";

export function SqlTokens({ value }) {
  const tokens = useMemo(() => highlightSql(value), [value]);
  return tokens.map((token, index) => (
    <span className={`sql-${token.kind}`} key={index}>
      {token.text}
    </span>
  ));
}

export function SqlCode({ value }) {
  return (
    <pre className="sql-source">
      <code>
        <SqlTokens value={value} />
      </code>
    </pre>
  );
}

export default function SqlText({
  id,
  value,
  onChange,
  disabled,
  required,
  maxLength = 65536,
}) {
  const highlighted = useRef(null);
  return (
    <div className="highlight-editor">
      <pre ref={highlighted} aria-hidden="true">
        <SqlTokens value={value} />
        {"\n"}
      </pre>
      <textarea
        id={id}
        className="code-editor highlighted-input"
        value={value}
        onChange={onChange}
        disabled={disabled}
        required={required}
        maxLength={maxLength}
        spellCheck="false"
        wrap="off"
        autoCapitalize="none"
        autoComplete="off"
        onScroll={(event) => {
          highlighted.current.scrollTop = event.currentTarget.scrollTop;
          highlighted.current.scrollLeft = event.currentTarget.scrollLeft;
        }}
      />
    </div>
  );
}
