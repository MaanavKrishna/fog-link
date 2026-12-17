import { useEffect, useId, useRef } from "react";
import { useI18n } from "../i18n/i18n";
import { CloseIcon } from "./Icons";

/**
 * The one elevated surface: a bottom sheet on phones, a side sheet on wide screens. Built on the native modal
 * dialog, so focus is trapped, Escape closes it, and the page behind is inert.
 */
export function Sheet({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const head = useRef<HTMLHeadingElement>(null);
  const { t } = useI18n();
  const id = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      // Start reading at the title rather than ringing the close button.
      head.current?.focus();
    }
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      className="sheet"
      aria-labelledby={`${id}-t`}
      onClose={onClose}
      onClick={(e) => {
        // A tap on the backdrop (the dialog element itself, outside its content) closes the sheet.
        if (e.target === ref.current) onClose();
      }}
    >
      <div className="sheet-head">
        <h2 id={`${id}-t`} ref={head} tabIndex={-1} style={{ outline: "none" }}>
          {title}
        </h2>
        <button type="button" className="quiet" onClick={onClose} aria-label={t("close")}>
          <CloseIcon />
        </button>
      </div>
      <div className="sheet-body">{open ? children : null}</div>
    </dialog>
  );
}
