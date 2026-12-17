import { useEffect, useRef, useState } from "react";
import type { Origin, SourceRef } from "../api/types";
import { api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import { CloseIcon } from "./Icons";
import { FreshnessBadge, Skeleton, safeUrl } from "./ui";

export function SourcesSheet({ open, focus, extra, extraOrigin, onClose }: { open: boolean; focus?: SourceRef; extra: SourceRef[]; extraOrigin: Origin; onClose: () => void }) {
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

  // Each source keeps the origin of the response it came with, so a saved or sample one never reads as live.
  const listOrigin: Origin = list && list !== "error" ? list.origin : "sample";
  const all: { s: SourceRef; origin: Origin }[] = [];
  const seen = new Set<string>();
  const push = (s: SourceRef, origin: Origin) => {
    if (seen.has(s.id)) return;
    seen.add(s.id);
    all.push({ s, origin: s.id === "sample" ? "sample" : origin });
  };
  (list && list !== "error" ? list.data : []).forEach((s) => push(s, listOrigin));
  extra.forEach((s) => push(s, extraOrigin));
  if (focus) push(focus, extraOrigin);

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
          {all.map(({ s, origin }) => (
            <li key={s.id} id={`src-${s.id}`} style={focus?.id === s.id ? { background: "var(--lamp-soft)", padding: "10px 8px", borderRadius: 8 } : undefined}>
              <div className="row" style={{ gap: 8 }}>
                <FreshnessBadge freshness={s.freshness} origin={origin} source={null} />
                {s.asOf && <span className="small muted">{dateLabel(s.asOf, lang)}</span>}
              </div>
              <span>{s.label}</span>
              {safeUrl(s.url) && (
                <a className="small" href={safeUrl(s.url)!} target="_blank" rel="noopener noreferrer">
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
