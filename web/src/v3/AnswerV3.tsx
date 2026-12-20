// The answer as a departure board. Phone order: plan rail, verdict (the time), announcement (the move and the check),
// what could go wrong (at most three risks with their counts drawn), your journey (the board), three quiet links that
// open sheets, a sources line, and the fixed action bar. Wide: the verdict column sits left over the scene and stays
// put; risks and the board fill the right.
import { useState, type CSSProperties } from "react";
import { place, useI18n } from "../i18n/i18n";
import { Lamps } from "../components/Lamps";
import { ShareIcon, WatchIcon } from "../components/Icons";
import { Sheet } from "../components/Sheet";
import type { JourneyAssessment, JourneyLeg, Lang, LegEstimate, TripSummary } from "../v2/types";
import { answeredLegs, headlineAndMove, isPoint } from "../v2/journey";
import { risksOf, splitRisks } from "../v2/risk";
import { AIRPORT_CITY, Credits, boardName, clock, clockText, dayText, otherDay, placeLabel, placeName, rangeText } from "../v2/ui";
import { Speak, handoverTitle, moveTitle } from "../v2/Answer";
import { RouteFog } from "../v2/RouteFog";
import { anythingSerious, caveatOf, changeFigures, changeLevel, legFact, legLevel, type LegFactKey } from "./model";
import { Announcement, BoardRow, ChangeRow, DataLabel, LevelMark, PointRow, RiskRow, useT } from "./parts";
import { LegSheet } from "./LegSheet";

const TEMP_MAX_AGE = 3 * 3600_000;
type T = ReturnType<typeof useT>;
type SheetKind = { k: "leg"; id: string } | { k: "route" } | { k: "rights" } | { k: "how" } | { k: "sources" } | null;

export function AnswerV3({
  a,
  audioUrl,
  onEdit,
  onWatch,
  onShare,
  onWatchTrip,
  recorded,
}: {
  a: JourneyAssessment;
  audioUrl: string | null;
  onEdit: () => void;
  onWatch: () => void;
  onShare: () => void;
  onWatchTrip?: (trip: TripSummary) => void;
  recorded?: boolean;
}) {
  const t = useT();
  const { lang } = useI18n();
  const apiLang = a.journey.lang;
  const sample = a.sources.some((s) => s.freshness === "sample");
  const now = recorded ? Date.parse(a.generatedAt) : Date.now();
  const [shown, setShown] = useState<number | null>(null); // a later trip chosen on the plan rail
  const [sheet, setSheet] = useState<SheetKind>(null);
  const [allRisks, setAllRisks] = useState(false);
  const nowTrip = a.trips?.find((x) => x.state === "now");
  const later = shown !== null ? a.trips?.find((x) => x.index === shown && x.state !== "now") ?? null : null;

  const legs = answeredLegs(a);
  const first = legs.find((l): l is Extract<JourneyLeg, { kind: "train" | "flight" }> => l.kind === "train" || l.kind === "flight");
  const scene = first?.kind === "flight" ? "airport" : "station";
  const board = first ? { en: boardName(placeName(first, "from", "en")), hi: boardName(placeName(first, "from", "hi")) } : undefined;
  const firstStop = a.routeFog[0];
  const vis = firstStop?.live?.visibilityM ?? firstStop?.forecast?.visibilityM ?? null;
  const lh = a.leaveHome;

  const risks = later ? risksOf(later) : risksOf(a);
  const summary = later ? (later as TripSummary & { riskSummary?: string }).riskSummary : a.riskSummary;

  return (
    <main id="main" className="v3-answer" tabIndex={-1}>
      <div className="stage-wrap answer-stage v3-stage">
        <Lamps visibilityM={vis} variant={scene} board={board} at={lh ? Date.parse(lh.range.likely) : undefined} className="stage" />
      </div>

      {a.trips && a.trips.length > 1 && <PlanRail trips={a.trips} risksNow={risksOf(a)} shown={later ? later.index : nowTrip?.index ?? null} onPick={(tr) => setShown(tr.state === "now" ? null : tr.index)} t={t} lang={lang} />}

      <div className="v3-cols">
        <div className="v3-left">
          {later ? (
            <LaterVerdict trip={later} total={a.trips!.length} t={t} lang={lang} now={now} onWatchTrip={onWatchTrip} onBack={() => setShown(null)} />
          ) : (
            <Verdict a={a} t={t} lang={lang} now={now} audioUrl={audioUrl} recorded={recorded} sample={sample} onEdit={onEdit} nowTrip={nowTrip} legs={legs} />
          )}
          {!later && <Advice a={a} t={t} lang={lang} legs={legs} />}
          <div className="v3-actions">
            <button type="button" className="board" onClick={onWatch}>
              <WatchIcon />
              <span className="label">{t("keepWatching")}</span>
            </button>
            <button type="button" className="tool" onClick={onShare} aria-label={t("shareReceiver")}>
              <ShareIcon />
              {t("shareShort")}
            </button>
          </div>
        </div>

        <div className="v3-right">
          <section className="v3-risks" aria-labelledby="v3-risk-h">
            <h2 id="v3-risk-h" className="v3-h">
              {t("riskTitle")}
            </h2>
            {!anythingSerious(risks) ? (
              <p className="v3-calm">
                <LevelMark level="low" />{" "}
                <span lang={summary ? apiLang : undefined}>{summary ?? t("v3Calm")}</span>
              </p>
            ) : (
              <RiskList risks={risks} apiLang={apiLang} all={allRisks} onAll={() => setAllRisks(true)} t={t} />
            )}
          </section>

          <section className="v3-journey" aria-labelledby="v3-j-h">
            <h2 id="v3-j-h" className="v3-h">
              {later ? t("laterBoardH") : t("v3Journey")}
            </h2>
            {later ? (
              <LaterBoard a={a} trip={later} t={t} lang={lang} />
            ) : (
              <Board a={a} legs={legs} t={t} lang={lang} now={now} risks={risks} onOpen={(id) => setSheet({ k: "leg", id })} />
            )}
          </section>

          {!later && (
            <nav className="v3-links" aria-label={t("v3Journey")}>
              {a.routeFog.length > 0 && (
                <button type="button" className="textbtn" onClick={() => setSheet({ k: "route" })}>
                  {t("lnkRoute")}
                </button>
              )}
              <button type="button" className="textbtn" onClick={() => setSheet({ k: "rights" })}>
                {t("lnkRights")}
              </button>
              <button type="button" className="textbtn" onClick={() => setSheet({ k: "how" })}>
                {t("lnkHow")}
              </button>
            </nav>
          )}
          <p className="v3-sources">
            <button type="button" className="textbtn" onClick={() => setSheet({ k: "sources" })}>
              {t("srcLine", { n: new Set([...a.sources, ...a.routeFog.flatMap((s) => s.sources)].filter((s) => s.freshness !== "sample").map((s) => s.label)).size })}
            </button>
            <span className="v3-checked">
              {t("checked", { time: clockText(a.generatedAt, lang) })}{" "}
              <button type="button" className="textbtn" onClick={onEdit}>
                {t("editTrip")}
              </button>
            </span>
          </p>
        </div>
      </div>

      <div className="actionbar v3-bar">
        <button type="button" className="board" onClick={onWatch}>
          <WatchIcon />
          <span className="label">{t("keepWatching")}</span>
        </button>
        <button type="button" className="tool" onClick={onShare} aria-label={t("shareReceiver")}>
          <ShareIcon />
          {t("shareShort")}
        </button>
      </div>

      <LegSheet a={a} legId={sheet?.k === "leg" ? sheet.id : null} onClose={() => setSheet(null)} />
      <Sheet open={sheet?.k === "route"} title={t("lnkRoute")} onClose={() => setSheet(null)}>
        <div className="v3-sheet-route">
          <RouteFog a={a} />
        </div>
      </Sheet>
      <Sheet open={sheet?.k === "rights"} title={t("lnkRights")} onClose={() => setSheet(null)}>
        <RightsBody a={a} t={t} lang={lang} />
      </Sheet>
      <Sheet open={sheet?.k === "how"} title={t("lnkHow")} onClose={() => setSheet(null)}>
        <HowBody a={a} t={t} lang={lang} />
      </Sheet>
      <Sheet open={sheet?.k === "sources"} title={t("sources")} onClose={() => setSheet(null)}>
        <Credits sources={[...a.sources, ...a.routeFog.flatMap((s) => s.sources)]} />
      </Sheet>
    </main>
  );
}

function PlanRail({ trips, risksNow, shown, onPick, t, lang }: { trips: TripSummary[]; risksNow: ReturnType<typeof risksOf>; shown: number | null; onPick: (t: TripSummary) => void; t: T; lang: Lang }) {
  return (
    <nav className="rail" aria-label={t("railLabel")}>
      <ol>
        {trips.map((tr) => {
          const lvl = (tr.state === "now" ? splitLevel(risksNow) : splitLevel(risksOf(tr))) ?? null;
          const on = tr.index === shown;
          return (
            <li key={tr.index}>
              <button type="button" className={`chip-trip${on ? " on" : ""}${tr.state === "done" ? " done" : ""}`} aria-pressed={on} onClick={() => onPick(tr)}>
                <span className="ct-day">{tr.start ? dayText(tr.start, lang) : t("tripHead", { n: tr.index, day: "" })}</span>
                {lvl && <span className={`ct-mark lm-${lvl}`} aria-label={t(`lv_${lvl}` as keyof typeof import("../i18n/pages/v2").v2Strings.en)}><span className="lm-shape" aria-hidden="true" /></span>}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function splitLevel(r: ReturnType<typeof risksOf>) {
  return r.some((x) => x.level === "high") ? "high" : r.some((x) => x.level === "medium") ? "medium" : r.length ? "low" : null;
}

function Verdict({
  a,
  t,
  lang,
  now,
  audioUrl,
  recorded,
  sample,
  onEdit,
  nowTrip,
  legs,
}: {
  a: JourneyAssessment;
  t: T;
  lang: Lang;
  now: number;
  audioUrl: string | null;
  recorded?: boolean;
  sample: boolean;
  onEdit: () => void;
  nowTrip?: TripSummary;
  legs: JourneyLeg[];
}) {
  const { headline } = headlineAndMove(a);
  const lh = a.leaveHome;
  const point = !!lh && isPoint(lh.range);
  const leaveAt = headline.state === "wait" || headline.state === "planned" ? headline.at : null;
  const big = leaveAt ? clock(leaveAt, lang) : headline.state === "by" ? clock(headline.at, lang) : null;
  const word = headline.state === "by" || point ? t("v3LeaveBy") : t("v3LeaveAt");
  const first = legs.find((l): l is Extract<JourneyLeg, { kind: "train" | "flight" }> => l.kind === "train" || l.kind === "flight");
  return (
    <section className="v3-verdict" aria-labelledby="answer-title">
      {(recorded || sample) && (
        <p className="sample-banner">
          <span>{recorded ? t("recordedBanner", { day: dayText(a.generatedAt, lang), time: clockText(a.generatedAt, lang) }) : t("sampleBanner")}</span>
          <button type="button" className="textbtn" onClick={onEdit}>
            {t("sampleUse")}
          </button>
        </p>
      )}
      <p className="v3-kicker">
        {nowTrip && a.trips
          ? nowTrip.start
            ? t("tripOf", { n: nowTrip.index, total: a.trips.length, day: dayText(nowTrip.start, lang) })
            : t("tripOf", { n: nowTrip.index, total: a.trips.length, day: "" }).replace(/,\s*$/, "")
          : first
            ? `${first.kind === "train" ? t("stepTrain", { number: first.number }) : t("stepFlight", { number: first.number })}, ${t("fromTo", { from: placeName(first, "from", lang), to: placeName(first, "to", lang) })}`
            : ""}
      </p>
      <div className="v3-time-row">
        <h1 id="answer-title" className="v3-time v3-in" tabIndex={-1}>
          {leaveAt && otherDay(leaveAt, now) && !nowTrip && <span className="v3-day">{dayText(leaveAt, lang)}</span>}
          {headline.state === "unknown" ? (
            <span className="v3-word">{t("noLeave")}</span>
          ) : headline.state === "now" ? (
            <span className="v3-big">{t("leaveNow")}</span>
          ) : headline.state === "wait" ? (
            <>
              <span className="v3-word">{t("notYet")}</span>
              {big && (
                <span className="v3-big">
                  {big.time}
                  <span className="v3-part">{big.part}</span>
                </span>
              )}
            </>
          ) : big ? (
            lang === "hi" ? (
              <>
                <span className="v3-big">
                  <span className="v3-part v3-part-pre">{big.part}</span>
                  {big.time}
                </span>
                <span className="v3-word">{word}</span>
              </>
            ) : (
              <>
                <span className="v3-word">{word}</span>
                <span className="v3-big">
                  {big.time}
                  <span className="v3-part">{big.part}</span>
                </span>
              </>
            )
          ) : (
            <span className="v3-big v3-big-text">{t("mk_leave-as-planned")}</span>
          )}
        </h1>
        <div className="v3-hear">
          <Speak url={audioUrl} lang={lang} />
        </div>
      </div>
      <p className="v3-range">
        {lh && !point && <>{t("rangeLine", rangeText(lh.range, lang))} </>}
        {lh && <DataLabel label={lh.range.label} />}
        {a.temperature && Math.abs(now - Date.parse(a.temperature.observedAt)) <= TEMP_MAX_AGE && (
          <span className="v3-temp">
            {t("outside", { c: Math.round(a.temperature.celsius) })} {t("outsideAt", { place: place(AIRPORT_CITY[a.temperature.airportIata] ?? a.temperature.airportIata, lang) })} <DataLabel label={a.temperature.label} />
          </span>
        )}
      </p>
    </section>
  );
}

function Advice({ a, t, lang, legs }: { a: JourneyAssessment; t: T; lang: Lang; legs: JourneyLeg[] }) {
  const { move } = headlineAndMove(a);
  const first = legs.find((l) => l.kind === "train" || l.kind === "flight");
  const est = a.legs.find((l) => l.legId === (move.legId ?? first?.id));
  const noLive = !!est && !est.inputs.some((i) => i.label === "live");
  const moveLeg = legs.find((l) => l.id === (move.legId ?? first?.id));
  const reason =
    noLive && move.reasonCode === "on-time-so-far"
      ? moveLeg?.kind === "flight"
        ? t("rcNoLiveFlight", { place: placeName(moveLeg, "from", lang) })
        : t("rcNoLiveYet")
      : t(`rc_${move.reasonCode}` as keyof typeof import("../i18n/pages/v2").v2Strings.en);
  return (
    <Announcement
      heading={moveTitle(move, t, lang)}
      reason={reason}
      check={move.check?.text}
      apiLang={a.journey.lang}
      rule={
        move.check?.ruleId || move.ruleId ? (
          <a className="mv-rule" href="/rights/">
            {t("rule")}
          </a>
        ) : undefined
      }
    />
  );
}

function RiskList({ risks, apiLang, all, onAll, t }: { risks: ReturnType<typeof risksOf>; apiLang: Lang; all: boolean; onAll: () => void; t: T }) {
  const { shown, folded } = splitRisks(risks, 3);
  const list = all ? [...shown, ...folded] : shown;
  const caveat = caveatOf(risks);
  return (
    <>
      <ul className="rr-list">
        {list.map((r, i) => (
          <RiskRow key={`${r.kind}-${i}`} r={r} apiLang={apiLang} />
        ))}
      </ul>
      {!all && folded.length > 0 && (
        <button type="button" className="textbtn v3-more" onClick={onAll}>
          {t("v3More", { n: folded.length })}
        </button>
      )}
      {caveat && (
        <p className="v3-caveat" lang={apiLang}>
          {caveat}
        </p>
      )}
    </>
  );
}

export function factWords(f: LegFactKey | null, t: T): string | null {
  if (!f) return null;
  switch (f.k) {
    case "cancelled":
      return t("fact_cancelled", { n: f.n, of: f.of });
    case "diverted":
      return t("fact_diverted", { n: f.n, of: f.of });
    case "late":
      return t("fact_late", { n: f.n, of: f.of });
    case "fog":
      return t("fact_fog", { n: f.n });
    case "lateNow":
      return t("fact_lateNow", { min: f.min });
    default:
      return t(`fact_${f.k}` as keyof typeof import("../i18n/pages/v2").v2Strings.en);
  }
}

const delay = (i: number): CSSProperties => ({ ["--i" as string]: i }) as CSSProperties;

function Board({ a, legs, t, lang, now, risks, onOpen }: { a: JourneyAssessment; legs: JourneyLeg[]; t: T; lang: Lang; now: number; risks: ReturnType<typeof risksOf>; onOpen: (id: string) => void }) {
  const lh = a.leaveHome;
  const weakH = a.weakestLink?.handover;
  let prevDay = lh ? dayOf(lh.range.likely) : dayOf(new Date(now).toISOString());
  let i = 0;
  const rows: React.ReactNode[] = [];
  if (lh)
    rows.push(
      <PointRow key="home" time={clockText(lh.range.likely, lang)} title={t("leaveHome")} sub={<>{t("ground", { min: lh.homeToFirstMinutes })}</>} style={delay(i++)} />,
    );
  for (const l of legs) {
    for (const h of a.handovers.filter((x) => x.toLegId === l.id)) {
      const f = changeFigures(h);
      const from = legs.find((x) => x.id === h.fromLegId);
      const what = from && (from.kind === "train" || from.kind === "flight") ? from.number : "";
      const weak = !!weakH && weakH.fromLegId === h.fromLegId && weakH.toLegId === h.toLegId;
      rows.push(
        <ChangeRow
          key={`h-${h.fromLegId}-${h.toLegId}`}
          level={changeLevel(h)}
          title={handoverTitle(h, legs, t, lang)}
          weak={weak}
          style={delay(i++)}
          line={
            <>
              {f.spare !== null && (f.spare >= 0 ? t("chg_spare", { min: f.spare }) : t("chg_short", { min: -f.spare }))}
              {f.absorb !== null && f.absorb > 0 && what && <>; {t("chg_missed", { what, min: f.absorb })}</>} <DataLabel label={sampleOr(a, "estimate")} />
            </>
          }
        />,
      );
    }
    if (l.kind === "train" || l.kind === "flight") {
      const est = a.legs.find((x) => x.legId === l.id);
      const at = est?.depart?.likely ?? l.scheduledDep ?? `${l.date}T00:00:00+05:30`;
      const day = dayOf(at);
      const showDay = day !== prevDay;
      prevDay = day;
      const name = `${l.kind === "train" ? t("stepTrain", { number: l.number }) : t("stepFlight", { number: l.number })}, ${t("fromTo", { from: placeName(l, "from", lang), to: placeName(l, "to", lang) })}`;
      rows.push(
        <BoardRow
          key={l.id}
          time={l.scheduledDep || est?.depart ? clockText(at, lang) : "–"}
          day={showDay ? dayText(at, lang) : undefined}
          number={l.number}
          kind={l.kind}
          route={t("fromTo", { from: boardName(placeName(l, "from", lang)), to: boardName(placeName(l, "to", lang)) })}
          level={legLevel(risks, l.id)}
          fact={factLine(legFact(risks, l, est), est, t)}
          weak={a.weakestLink?.legId === l.id && !a.weakestLink.handover}
          onOpen={() => onOpen(l.id)}
          openLabel={t("openLeg", { name })}
          style={delay(i++)}
        />,
      );
    } else if (l.kind === "appointment") {
      if (!a.handovers.some((h) => h.toLegId === l.id))
        rows.push(<PointRow key={l.id} time={clockText(l.by, lang)} title={t("stepAppointment", { place: placeLabel(l.place, legs, lang), time: clockText(l.by, lang) })} style={delay(i++)} />);
      else rows.push(<PointRow key={l.id} time={clockText(l.by, lang)} title={placeLabel(l.place, legs, lang)} style={delay(i++)} />);
    } else if (l.kind === "ground") {
      rows.push(<ChangeRow key={l.id} level={null} title={l.note ? t("reachStation", { place: place(l.note, lang) }) : t("ground", { min: l.minutes })} line={l.note ? t("ground", { min: l.minutes }) : ""} style={delay(i++)} />);
    }
  }
  return <ol className="board-list">{rows}</ol>;
}

function factLine(f: LegFactKey | null, est: LegEstimate | undefined, t: T) {
  const w = factWords(f, t);
  if (!w) return null;
  const label = f && (f.k === "lateNow" || f.k === "onTimeNow" || f.k === "stateCancelled" || f.k === "stateDiverted") ? "live" : f && (f.k === "schedule" || f.k === "timetable" || f.k === "notStarted") ? "schedule" : "history";
  return (
    <>
      {w} {est && <DataLabel label={label} />}
    </>
  );
}

const dayOf = (iso: string) => new Date(Date.parse(iso) + 5.5 * 3600_000).toISOString().slice(0, 10);
const sampleOr = (a: JourneyAssessment, l: "estimate") => (a.sources.some((s) => s.freshness === "sample") ? "sample" : l);

/** A later trip chosen on the rail: its board from the plan, levels and facts from its recorded runs and fog record. */
function LaterBoard({ a, trip, t, lang }: { a: JourneyAssessment; trip: TripSummary; t: T; lang: Lang }) {
  const legs = a.journey.legs.filter((l) => trip.legIds.includes(l.id));
  const risks = risksOf(trip);
  let prev = "";
  return (
    <ol className="board-list">
      {legs.map((l, i) => {
        if (l.kind !== "train" && l.kind !== "flight") return null;
        const at = l.scheduledDep ?? `${l.date}T12:00:00+05:30`;
        const d = dayOf(at);
        const showDay = d !== prev;
        prev = d;
        return (
          <BoardRow
            key={l.id}
            time={l.scheduledDep ? clockText(at, lang) : "–"}
            day={showDay ? dayText(at, lang) : undefined}
            number={l.number}
            kind={l.kind}
            route={t("fromTo", { from: boardName(placeName(l, "from", lang)), to: boardName(placeName(l, "to", lang)) })}
            level={legLevel(risks, l.id)}
            fact={factWords(legFact(risks, l, undefined), t)}
            openLabel={l.number}
            style={delay(i)}
          />
        );
      })}
    </ol>
  );
}

function LaterVerdict({ trip, total, t, lang, now, onWatchTrip, onBack }: { trip: TripSummary; total: number; t: T; lang: Lang; now: number; onWatchTrip?: (t: TripSummary) => void; onBack: () => void }) {
  const open = !!trip.watchFrom && Date.parse(trip.watchFrom) <= now;
  return (
    <section className="v3-verdict" aria-labelledby="answer-title">
      <p className="v3-kicker">{trip.start ? t("tripOf", { n: trip.index, total, day: dayText(trip.start, lang) }) : t("tripOf", { n: trip.index, total, day: "" })}</p>
      <h1 id="answer-title" className="v3-later-h" tabIndex={-1}>
        {trip.state === "done" ? t("tripDone") : trip.watchFrom ? t("laterNoLeave", { day: dayText(trip.watchFrom, lang) }) : t("tripLater")}
      </h1>
      {trip.state === "later" && open && onWatchTrip && (
        <button type="button" className="textbtn" onClick={() => onWatchTrip(trip)}>
          {t("tripWatch")}
        </button>
      )}
      <button type="button" className="textbtn v3-back" onClick={onBack}>
        {t("backToTrip")}
      </button>
    </section>
  );
}

function RightsBody({ a, t, lang }: { a: JourneyAssessment; t: T; lang: Lang }) {
  const { move } = headlineAndMove(a);
  const facts = a.legs.flatMap((l) => (l.facts ?? []).filter((f) => f.kind === "if-it-happens").map((f) => ({ leg: l.legId, f })));
  const seen = new Set<string>();
  const uniq = facts.filter(({ f }) => !seen.has(f.text) && seen.add(f.text));
  return (
    <div className="v3-sheet">
      {a.otherMoves.length > 0 && (
        <section>
          <h3>{t("otherOptions")}</h3>
          <ul className="lines">
            {a.otherMoves.map((m) => (
              <li key={`${m.kind}-${m.rank}`}>
                <strong>{moveTitle(m, t, lang)}</strong>
                <br />
                <span>{t(`rc_${m.reasonCode}` as keyof typeof import("../i18n/pages/v2").v2Strings.en)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {move.check?.text && <p lang={a.journey.lang}>{move.check.text}</p>}
      {a.alternatives?.note && !move.check?.text?.includes(a.alternatives.note) && <p lang={a.journey.lang}>{a.alternatives.note}</p>}
      {uniq.length > 0 && (
        <section>
          <h3>{t("rIfDelayed")}</h3>
          <ul className="lines">
            {uniq.map(({ f }, i) => (
              <li key={i} lang={a.journey.lang}>
                {f.text.replace(/^(If it happens|अगर ऐसा हो):\s*/, "")}
              </li>
            ))}
          </ul>
        </section>
      )}
      <a className="mv-rule" href="/rights/">
        {t("rule")}
      </a>
    </div>
  );
}

function HowBody({ a, t, lang }: { a: JourneyAssessment; t: T; lang: Lang }) {
  const inputs = a.legs.flatMap((l) => l.inputs.map((x) => ({ leg: l.legId, x })));
  return (
    <div className="v3-sheet">
      {inputs.length > 0 && (
        <ul className="lines">
          {inputs.map(({ leg, x }, i) => (
            <li key={`${leg}-${i}`}>
              <span lang={a.journey.lang}>{x.text}</span> <DataLabel label={x.label} source={x.source?.label} />
            </li>
          ))}
        </ul>
      )}
      {a.waitAvoided && a.waitAvoided.minutes > 0 && <p>{a.waitAvoided.text ? <span lang={a.journey.lang}>{a.waitAvoided.text}</span> : null}</p>}
      {a.constants.length > 0 && (
        <ul className="lines">
          {/* Minutes, hours and distances only; thresholds kept as shares are named in the How it works page. */}
          {a.constants.filter((c) => c.unit !== "factor").map((c) => (
            <li key={c.id}>
              <span lang={a.journey.lang}>{c.text}</span>: {c.value} {c.unit} <DataLabel label={c.label} />
            </li>
          ))}
        </ul>
      )}
      <p className="v3-checked">{t("checked", { time: clockText(a.generatedAt, lang) })}</p>
    </div>
  );
}
