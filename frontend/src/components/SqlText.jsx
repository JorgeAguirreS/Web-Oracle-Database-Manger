import { useLayoutEffect, useMemo, useRef } from "react";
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
  const editor = useRef(null);
  function synchronize() {
    const input = editor.current;
    const pre = highlighted.current;
    if (!input || !pre) return;
    // Match the textarea's content viewport, excluding native scrollbar space.
    pre.style.width = `${input.clientWidth + 2}px`;
    pre.style.height = `${input.clientHeight + 2}px`;
    pre.scrollTop = input.scrollTop;
    pre.scrollLeft = input.scrollLeft;
  }
  useLayoutEffect(() => {
    synchronize();
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(synchronize);
    if (editor.current) observer?.observe(editor.current);
    return () => observer?.disconnect();
  }, [value]);
  return (
    <div className="highlight-editor">
      <pre ref={highlighted} aria-hidden="true">
        <SqlTokens value={value} />
        {"\n"}
      </pre>
      <textarea
        ref={editor}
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
        onScroll={synchronize}
      />
    </div>
  );
}
