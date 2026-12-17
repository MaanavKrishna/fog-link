import { useEffect, useRef, useState } from "react";
import type { Origin, SourceRef } from "../api/types";
import { api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import { CloseIcon } from "./Icons";
import { FreshnessBadge, Skeleton } from "./ui";

export function SourcesSheet({ open, focus, extra, onClose }: { open: boolean; focus?: SourceRef; extra: SourceRef[]; onClose: () => void }) {
  const { t, lang } = useI18n();
  const ref = useRef<HTMLDialogElement>(null);
  const [list, setList] = useState<{ data: SourceRef[]; origin: Origin } | null | "error">(null);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    api
      .sources()
      .then((r) => setList(r))
      .catch(() => setList("error"));
  }, [open]);

  useEffect(() => {
    if (!open || !focus) return;
    const el = document.getElementById(`src-${focus.id}`);
    el?.scrollIntoView({ block: "center" });
  }, [open, focus, list]);

  const all: SourceRef[] = [];
  const seen = new Set<string>();
  for (const s of [...(list && list !== "error" ? list.data : []), ...extra, ...(focus ? [focus] : [])]) {
    if (seen.has(s.id)) continue;
    seen.add(s.id);
    all.push(s);
  }
  const origin = list && list !== "error" ? list.origin : "api";

  return (
    <dialog ref={ref} className="sheet" aria-labelledby="src-h" onClose={onClose} onClick={(e) => e.target === ref.current && onClose()}>
      <div className="sheet-inner">
        <div className="sheet-head">
          <h2 id="src-h">{t("sourcesTitle")}</h2>
          <button type="button" className="chip-btn" onClick={onClose} aria-label={t("close")}>
            <CloseIcon />
          </button>
        </div>
        <p className="small muted">{t("sourcesBody")}</p>
        {list === null && <Skeleton h={120} />}
        <ul className="src-list">
          {all.map((s) => (
            <li key={s.id} id={`src-${s.id}`} style={focus?.id === s.id ? { background: "var(--lamp-soft)", padding: "10px 8px", borderRadius: 8 } : undefined}>
              <div className="row" style={{ gap: 8 }}>
                <FreshnessBadge freshness={s.freshness} origin={s.id === "sample" ? "sample" : origin} source={null} />
                {s.asOf && <span className="small muted">{dateLabel(s.asOf, lang)}</span>}
              </div>
              <span>{s.label}</span>
              {s.url && (
                <a className="small" href={s.url} target="_blank" rel="noreferrer">
                  {s.url.replace(/^https?:\/\//, "").replace(/\/$/, "")}
                </a>
              )}
            </li>
          ))}
        </ul>
        <p className="small">
          <strong>{t("disclaimer")}</strong>
        </p>
      </div>
    </dialog>
  );
}
