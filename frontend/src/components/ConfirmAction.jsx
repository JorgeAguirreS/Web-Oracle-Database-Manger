import { useEffect, useRef } from "react";

export default function ConfirmAction({
  title,
  children,
  onConfirm,
  onCancel,
}) {
  const panel = useRef(null);
  useEffect(() => {
    const previous = document.activeElement;
    panel.current?.querySelector("button")?.focus();
    return () => previous?.focus();
  }, []);
  function keys(event) {
    if (event.key === "Escape") onCancel();
    if (event.key !== "Tab") return;
    const buttons = panel.current.querySelectorAll("button");
    const first = buttons[0];
    const last = buttons[buttons.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
  return (
    <div className="modal-backdrop">
      <section
        ref={panel}
        className="confirm-panel"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        onKeyDown={keys}
      >
        <h2 id="confirm-title">{title}</h2>
        <div className="confirmation-content">{children}</div>
        <div className="action-row">
          <button onClick={onCancel}>Cancel</button>
          <button className="primary-button" onClick={onConfirm}>
            Confirm execution
          </button>
        </div>
      </section>
    </div>
  );
}
