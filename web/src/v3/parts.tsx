// The shared pieces of the board: level mark, run tally, ten dots, board row, change row, risk row, announcement and
// the phone action bar. Shape plus word plus colour for every level; counts drawn as marks, never a percent.
import type { ReactNode } from "react";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { PlaneIcon, TrainIcon } from "../components/Icons";
import type { Label, Lang, Risk } from "../v2/types";
import { Tag } from "../v2/ui";
import { splitCaveat } from "../v2/risk";
import { announceLines, type Level } from "./model";

type T = ReturnType<typeof usePageT<typeof v2Strings.en>>;
type Key = keyof typeof v2Strings.en;

export function useT(): T {
  return usePageT(v2Strings);
}

/** ● Low, ◆ Medium, ▲ High: shape, word and colour together. */
export function LevelMark({ level, big }: { level: Level; big?: boolean }) {
  const t = useT();
  return (
    <span className={`lm lm-${level}${big ? " lm-big" : ""}`}>
      <span className="lm-shape" aria-hidden="true" />
      <span className="lm-word">{t(`lv_${level}` as Key)}</span>
    </span>
  );
}

/** The data label after a figure; its source and time checked show on hover and in its accessible name. */
export function DataLabel({ label, source }: { label: Label; source?: string | null }) {
  if (!source) return <Tag label={label} />;
  return (
    <span title={source}>
      <Tag label={label} />
    </span>
  );
}

/**
 * A count as marks: up to 20 runs one square each, the counted ones filled first; more than 20, one bar split in
 * proportion with the two numbers at its ends. The words always follow; the accessible name is the sentence.
 */
export function RunTally({ n, of, level, words, ends }: { n: number; of: number; level: Level; words: string; ends?: [string, string] }) {
  if (of <= 0) return null;
  if (of <= 20)
    return (
      <span className={`tally tally-${level}`} role="img" aria-label={words}>
        <span className="tally-marks" aria-hidden="true">
          {Array.from({ length: of }, (_, i) => (
            <span key={i} className={i < n ? "tm on" : "tm"} style={{ ["--i" as string]: i } as React.CSSProperties} />
          ))}
        </span>
        <span className="tally-words" aria-hidden="true">
          {words}
        </span>
      </span>
    );
  const pct = Math.max(2, Math.min(98, (n / of) * 100));
  return (
    <span className={`tally tally-${level} tally-bar`} role="img" aria-label={words}>
      <span className="tb" aria-hidden="true">
        <span className="tb-on" style={{ width: `${pct}%` }} />
      </span>
      {ends && (
        <span className="tb-ends" aria-hidden="true">
          <span>{ends[0]}</span>
          <span>{ends[1]}</span>
        </span>
      )}
      <span className="tally-words" aria-hidden="true">
        {words}
      </span>
    </span>
  );
}

/** N mornings in 10 as ten dots; zero is never drawn, it is said. */
export function TenDots({ n, level }: { n: number; level?: Level }) {
  const t = useT();
  if (n <= 0) return <span className="dots-rare">{t("fogRare")}</span>;
  const words = (n === 1 ? t("dots_word1") : t("dots_words", { n }));
  return (
    <span className={`ten ten-${level ?? "low"}`} role="img" aria-label={words}>
      <span className="ten-dots" aria-hidden="true">
        {Array.from({ length: 10 }, (_, i) => (
          <span key={i} className={i < n ? "td on" : "td"} />
        ))}
      </span>
      <span className="tally-words" aria-hidden="true">
        {words}
      </span>
    </span>
  );
}

/** The count of a risk, drawn the way its kind is counted. */
export function RiskCount({ r }: { r: Risk }) {
  const t = useT();
  const c = r.count;
  if (!c) return null;
  if (r.kind === "fog" || r.kind === "flight-fog") return c.of === 10 ? <TenDots n={c.n} level={r.level} /> : null;
  if (r.kind === "long-delay")
    return <RunTally n={c.n} of={c.of} level={r.level} words={c.of <= 20 ? t("tally_runs", c) : t("tally_of", { of: c.of })} ends={[t("tally_late", { n: c.n }), t("tally_ontime", { n: c.of - c.n })]} />;
  return <RunTally n={c.n} of={c.of} level={r.level} words={t("tally_runs", c)} />;
}

/** One risk: level, one sentence (the API's, without the flight caveat), its count drawn, its label. */
export function RiskRow({ r, apiLang }: { r: Risk; apiLang: Lang }) {
  return (
    <li className="rr">
      <LevelMark level={r.level} />
      <p className="rr-text" lang={apiLang}>
        {splitCaveat(r).main}
      </p>
      <div className="rr-meta">
        <RiskCount r={r} />
        <DataLabel label={r.label} />
      </div>
    </li>
  );
}

/** A leg on the board: time | number | from to | level, and the one fact that matters most. The row opens the leg. */
export function BoardRow({
  time,
  day,
  number,
  kind,
  route,
  level,
  fact,
  weak,
  onOpen,
  openLabel,
  style,
  dashed,
  fresh,
}: {
  dashed?: boolean;
  time: string;
  day?: string;
  number: string;
  kind: "train" | "flight";
  route: string;
  level: Level | null;
  fact?: ReactNode;
  weak?: boolean;
  onOpen?: () => void;
  openLabel: string;
  style?: React.CSSProperties;
  fresh?: boolean;
}) {
  const t = useT();
  const body = (
    <>
      <span className="br-time time">
        {time}
        {day && <span className="br-day">{day}</span>}
      </span>
      <span className="br-num">
        <span className="br-icon" aria-hidden="true">
          {kind === "train" ? <TrainIcon /> : <PlaneIcon />}
        </span>
        {number}
      </span>
      <span className="br-route">{route}</span>
      <span className="br-level">{level && <LevelMark level={level} />}</span>
      {(fact || weak) && (
        <span className="br-fact">
          {weak && <span className="weak-tag">{t("weakTag")}</span>}
          {fact}
        </span>
      )}
    </>
  );
  return (
    <li className={`br-li lv-${level ?? "none"}${dashed ? " br-dashed" : ""}${fresh ? " br-new" : ""}`} style={style}>
      {onOpen ? (
        <button type="button" className="br" onClick={onOpen} aria-label={openLabel}>
          {body}
        </button>
      ) : (
        <div className="br">{body}</div>
      )}
    </li>
  );
}

/** A plain row on the board for leaving home or a fixed time to reach. */
export function PointRow({ time, title, sub, style }: { time: string; title: string; sub?: ReactNode; style?: React.CSSProperties }) {
  return (
    <li className="br-li br-point" style={style}>
      <div className="br">
        <span className="br-time time">{time}</span>
        <span className="br-title">{title}</span>
        {sub && <span className="br-fact">{sub}</span>}
      </div>
    </li>
  );
}

/** A change between two legs, indented and smaller: level, where, spare time and what lateness breaks it. */
export function ChangeRow({ level, title, line, weak, style }: { level: Level | null; title: string; line: ReactNode; weak?: boolean; style?: React.CSSProperties }) {
  const t = useT();
  return (
    <li className={`cr lv-${level ?? "none"}${weak ? " cr-weak" : ""}`} style={style}>
      <span className="cr-head">
        {level && <LevelMark level={level} />}
        <span className="cr-title">{title}</span>
        {weak && <span className="weak-tag">{t("weakTag")}</span>}
      </span>
      <span className="cr-line">{line}</span>
    </li>
  );
}

/** The advice: the move as heading, its reason, then the API's check in at most three short lines. */
export function Announcement({ heading, reason, check, apiLang, rule }: { heading: string; reason?: string; check?: string; apiLang: Lang; rule?: ReactNode }) {
  return (
    <section className="ann" aria-label={heading}>
      <h2 className="ann-h">{heading}</h2>
      {reason && <p className="ann-reason">{reason}</p>}
      {check && <AnnCheck lines={announceLines(check)} apiLang={apiLang} rule={rule} />}
      {!check && rule}
    </section>
  );
}

/** The check's first line is the action and stays in view; the rest (what if, what you are owed) opens in place. */
function AnnCheck({ lines, apiLang, rule }: { lines: string[]; apiLang: Lang; rule?: ReactNode }) {
  const t = useT();
  const [head, ...rest] = lines;
  return (
    <div className="ann-check" lang={apiLang}>
      <p>{head}</p>
      {rest.length > 0 && (
        <details className="ann-more">
          <summary lang={undefined}>{t("annMore")}</summary>
          {rest.map((l, i) => (
            <p key={i}>{l}</p>
          ))}
          {rule}
        </details>
      )}
      {rest.length === 0 && rule}
    </div>
  );
}

/** A risk hanging off the stop or change it belongs to: level, the API's sentence, its count drawn. */
export function RiskNote({ r, apiLang, style }: { r: Risk; apiLang: Lang; style?: React.CSSProperties }) {
  return (
    <li className={`rk-note lv-${r.level}`} style={style}>
      <p className="rk-line">
        <LevelMark level={r.level} />{" "}
        <span lang={apiLang}>{splitCaveat(r).main}</span>
      </p>
      <div className="rr-meta">
        <RiskCount r={r} />
        <DataLabel label={r.label} />
      </div>
    </li>
  );
}
