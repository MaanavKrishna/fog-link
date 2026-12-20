// A time range drawn as a band: solid Ink around the likely time, feathering to nothing toward the earliest and
// latest, which are printed sharp at the ends. The likely time is marked under the band. A point range is just the
// time. The accessible name is the range in words.
import type { Lang, TimeRange } from "../v2/types";
import { clockText } from "../v2/ui";
import { pageT } from "../i18n/page";
import { v3bStrings } from "../i18n/pages/v3b";

export function RangeBand({ r, lang, label }: { r: TimeRange; lang: Lang; label?: string }) {
  const tb = pageT(v3bStrings, lang);
  const e = Date.parse(r.earliest);
  const l = Date.parse(r.latest);
  const k = Date.parse(r.likely);
  const likely = clockText(r.likely, lang);
  if (!(l > e)) {
    return (
      <span className="rb rb-point">
        {label && <span className="rb-label">{label}</span>}
        <span className="rb-one time">{likely}</span>
      </span>
    );
  }
  const early = clockText(r.earliest, lang);
  const late = clockText(r.latest, lang);
  const pos = Math.max(0, Math.min(100, ((k - e) / (l - e)) * 100));
  const words = tb("rbRange", { e: early, l: late, k: likely });
  return (
    <span className="rb" role="img" aria-label={label ? `${label}: ${words}` : words}>
      {label && (
        <span className="rb-label" aria-hidden="true">
          {label}
        </span>
      )}
      <span className={`rb-row${k > e && k < l ? "" : " rb-row-edge"}`} aria-hidden="true">
        <span className="rb-end time">{early}</span>
        <span className="rb-track" style={{ "--p": pos } as React.CSSProperties}>
          <span className="rb-band" />
          <span className="rb-mark" />
          {k > e && k < l && <span className="rb-likely time">{likely}</span>}
        </span>
        <span className="rb-end time">{late}</span>
      </span>
    </span>
  );
}
