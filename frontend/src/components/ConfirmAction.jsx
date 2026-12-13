import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";

export default function ConfirmAction({
  title,
  children,
  onConfirm,
  onCancel,
}) {
  const panel = useRef(null);
  const titleId = useId();
  useEffect(() => {
    const previous = document.activeElement;
    const scroll = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const siblings = Array.from(document.body.children).filter(
      (node) => !node.contains(panel.current),
    );
    const inert = siblings.map((node) => node.inert);
    siblings.forEach((node) => {
      node.inert = true;
    });
    panel.current?.querySelector("button")?.focus();
    return () => {
      siblings.forEach((node, index) => {
        node.inert = inert[index];
      });
      document.body.style.overflow = scroll;
      if (previous?.isConnected) previous.focus();
    };
  }, []);
  function keys(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onCancel();
    }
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
  return createPortal(
    <div className="modal-backdrop">
      <section
        ref={panel}
        className="confirm-panel"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={keys}
      >
        <h2 id={titleId}>{title}</h2>
        <div className="confirmation-content">{children}</div>
        <div className="action-row">
          <button onClick={onCancel}>Cancel</button>
          <button className="primary-button" onClick={onConfirm}>
            Confirm execution
          </button>
        </div>
      </section>
    </div>,
    document.body,
  );
}
