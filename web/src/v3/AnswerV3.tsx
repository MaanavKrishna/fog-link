// The trip's answer. Phone order: plan rail, verdict with its lamp, the answers, what to do and the better option,
// the journey line with risks attached to their stops, the rest, and the fixed action bar (Ask opens the
// conversation in a sheet). Wide: three zones; the verdict column left, the journey in the middle, and the
// conversation in a frosted panel on the right.
import { useRef, useState, type CSSProperties } from "react";
import { place, useI18n } from "../i18n/i18n";
import { ShareIcon, WatchIcon } from "../components/Icons";
import { Sheet } from "../components/Sheet";
import type { JourneyAssessment, JourneyLeg, Lang, LegEstimate, TripSummary } from "../v2/types";
import { answeredLegs, headlineAndMove } from "../v2/journey";
import { risksOf, splitRisks } from "../v2/risk";
import { AIRPORT_CITY, Credits, boardName, clockText, dayText, placeLabel, placeName } from "../v2/ui";
import { Speak, handoverTitle, moveTitle } from "../v2/Answer";
import { RouteFog } from "../v2/RouteFog";
import { anythingSerious, caveatOf, changeFigures, changeLevel, legFact, legLevel, type LegFactKey } from "./model";
import { Announcement, BoardRow, ChangeRow, DataLabel, LevelMark, PointRow, RiskNote, RiskRow, useT } from "./parts";
import { LegSheet } from "./LegSheet";
import { VerdictBlock, tripVerdict, verdictRisk } from "./Verdict";
import { ChatPanel, useChatThread } from "./Chat";
import { LampGlow } from "../fx/LampGlow";
import { useSlider } from "../fx/motion";
import { OptionBlock, optionsOf, swapJourney } from "./Options";
import { pageT, usePageT } from "../i18n/page";
import { v4Strings } from "../i18n/pages/v4";
import type { Journey } from "../v2/types";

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
  onUseJourney,
  onBackToPlan,
  prevLegs,
}: {
  /** The plan before a switch, so the legs that came in can slide in. */
  prevLegs?: Journey["legs"];
  /** Check another plan (from an option or the conversation); the current one is kept to go back to. */
  onUseJourney?: (j: Journey) => void;
  onBackToPlan?: () => void;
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
  const t4 = usePageT(v4Strings);
  const chat = useChatThread();
  const [askOpen, setAskOpen] = useState(false);
  // On a wide screen the conversation is always open beside the answer; on a phone it opens as a sheet.
  const openAsk = () => {
    if (matchMedia("(min-width: 1100px)").matches) document.querySelector<HTMLTextAreaElement>(".fz-chat [data-chat-in]")?.focus();
    else setAskOpen(true);
  };
  const nowTrip = a.trips?.find((x) => x.state === "now");
  const later = shown !== null ? a.trips?.find((x) => x.index === shown && x.state !== "now") ?? null : null;

  const legs = answeredLegs(a);
  const opts = optionsOf(later ?? a);

  const allTripRisks = later ? risksOf(later) : risksOf(a);
  const named = verdictRisk(allTripRisks);
  // The verdict names the biggest risk; the list below holds the rest.
  const risks = allTripRisks.filter((r) => r !== named);
  // Hung off the journey line: risks that matter (not low, not marked foldable) and that the row itself does not say.
  const attached = risks.filter((r) => r.level !== "low" && !(r as typeof r & { fold?: boolean }).fold && r.kind !== "tight-change");
  const summary = later ? (later as TripSummary & { riskSummary?: string }).riskSummary : a.riskSummary;
  const vLevel = tripVerdict(a, t, lang, later ? a.journey.legs.filter((l) => later.legIds.includes(l.id)) : legs, later).level;

  return (
    <main id="main" className="v3-answer fz-answer" tabIndex={-1}>
      <div className="fz-grid">
        <div className="fz-top">
          {a.trips && a.trips.length > 1 && <PlanRail trips={a.trips} risksNow={risksOf(a)} shown={later ? later.index : nowTrip?.index ?? null} onPick={(tr) => setShown(tr.state === "now" ? null : tr.index)} t={t} lang={lang} />}
          {later ? (
            <LaterVerdict part="head" a={a} trip={later} total={a.trips!.length} t={t} lang={lang} now={now} onWatchTrip={onWatchTrip} onBack={() => setShown(null)} />
          ) : (
            <Verdict part="head" a={a} t={t} lang={lang} now={now} audioUrl={audioUrl} recorded={recorded} sample={sample} onEdit={onEdit} nowTrip={nowTrip} legs={legs} />
          )}
        </div>
        <div className="fz-left">
          {later ? (
            <LaterVerdict part="answers" a={a} trip={later} total={a.trips!.length} t={t} lang={lang} now={now} onWatchTrip={onWatchTrip} onBack={() => setShown(null)} />
          ) : (
            <Verdict part="answers" a={a} t={t} lang={lang} now={now} audioUrl={audioUrl} recorded={recorded} sample={sample} onEdit={onEdit} nowTrip={nowTrip} legs={legs} />
          )}
          {onBackToPlan && (
            <button type="button" className="textbtn fz-back" onClick={onBackToPlan}>
              {t4("optBack")}
            </button>
          )}
          {!later && (
            <button type="button" className="textbtn fz-ask" onClick={openAsk}>
              {t4("askOpen")}
            </button>
          )}
          {!later && <Advice a={a} t={t} lang={lang} legs={legs} />}
          {!later && opts.list && opts.list.length > 0 && (
            <section className="fz-options" id="options" aria-labelledby="opt-h">
              <h2 id="opt-h" className="v3-h">
                {t4("optTitle")}
              </h2>
              <OptionBlock o={opts.list[0]} apiLang={apiLang} lang={lang} onCheck={onUseJourney && swapJourney(a.journey, opts.list[0]) ? () => onUseJourney(swapJourney(a.journey, opts.list![0])!) : undefined} />
              <button type="button" className="textbtn" onClick={openAsk}>
                {t4("optMore")}
              </button>
            </section>
          )}
          {!later && opts.list && opts.list.length === 0 && opts.note && (
            <p className="fz-opt-note" lang={apiLang}>
              {opts.note}
            </p>
          )}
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

        <div className="fz-mid">
          <section className="v3-journey" aria-labelledby="v3-j-h">
            <h2 id="v3-j-h" className="v3-h">
              {later ? t("laterBoardH") : t("v3Journey")}
            </h2>
            {later ? (
              <LaterBoard a={a} trip={later} t={t} lang={lang} />
            ) : (
              <Board a={a} legs={legs} t={t} lang={lang} now={now} risks={allTripRisks} onOpen={(id) => setSheet({ k: "leg", id })} attach={attached} prevLegs={prevLegs} />
            )}
          </section>
          {(() => {
            // A risk hangs off the stop or change it belongs to; the list holds only what cannot be attached.
            const loose = later ? risks : risks.filter((r) => !attached.includes(r) && !(r.kind === "tight-change" && r.handover));
            return (
              <section className="v3-risks" aria-labelledby="v3-risk-h">
                <h2 id="v3-risk-h" className="v3-h">
                  {t("riskTitle")}
                </h2>
                {!anythingSerious(loose) ? (
                  <p className="v3-calm">
                    <LevelMark level="low" />{" "}
                    <span lang={summary && !named ? apiLang : undefined}>{named || risks.length > 0 ? t("vd_nothingElse") : (summary ?? t("v3Calm"))}</span>
                  </p>
                ) : (
                  <RiskList risks={loose} apiLang={apiLang} all={allRisks} onAll={() => setAllRisks(true)} t={t} />
                )}
              </section>
            );
          })()}
          <footer className="fz-foot">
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
          </footer>
        </div>

        <aside className="fz-right">
          {/* The trip's level as a signal lamp far off in the fog; the verdict reads beside it. Wide screens only. */}
          <div className={`fz-lamp fz-lamp-${vLevel}`} aria-hidden="true">
            <LampGlow level={vLevel} />
            <span className="fl-bloom" />
            <span className="fl-glow" />
            <span className="fl-core" />
            <span className="fl-post" />
            <span className="fl-disc" />
          </div>
          {!later && (
            <div className="fz-chat">
              <ChatPanel thread={chat} onBackToPlan={onBackToPlan} a={a} lang={lang} tripIndex={nowTrip ? nowTrip.index - 1 : null} onUseJourney={onUseJourney} />
            </div>
          )}
        </aside>
      </div>

      <div className="actionbar v3-bar">
        {!later && (
          <button type="button" className="tool" onClick={() => setAskOpen(true)}>
            <ChatIcon />
            {t4("askShort")}
          </button>
        )}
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
      <Sheet open={askOpen} title={t4("askTitle")} onClose={() => setAskOpen(false)}>
        <div className="chat-sheet">
          <ChatPanel thread={chat} onBackToPlan={onBackToPlan} a={a} lang={lang} tripIndex={nowTrip ? nowTrip.index - 1 : null} onUseJourney={(j) => {
            setAskOpen(false);
            onUseJourney?.(j);
          }} autoFocus />
        </div>
      </Sheet>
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
  const box = useRef<HTMLElement>(null);
  const bar = useSlider(box, ".chip-trip.on", [shown, lang]);
  return (
    <nav className="rail slider-box" aria-label={t("railLabel")} ref={box}>
      <span aria-hidden="true" className="slider" style={bar} />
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
  part = "all",
}: {
  part?: "all" | "head" | "answers";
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
  const first = legs.find((l): l is Extract<JourneyLeg, { kind: "train" | "flight" }> => l.kind === "train" || l.kind === "flight");
  if (part === "answers")
    return (
      <div className="v3-verdict-answers">
        <VerdictBlock v={tripVerdict(a, t, lang, legs)} apiLang={a.journey.lang} kicker={null} part="answers" />
        <p className="v3-range">
          {a.temperature && Math.abs(now - Date.parse(a.temperature.observedAt)) <= TEMP_MAX_AGE && (
            <span className="v3-temp">
              {t("outside", { c: Math.round(a.temperature.celsius) })} {t("outsideAt", { place: place(AIRPORT_CITY[a.temperature.airportIata] ?? a.temperature.airportIata, lang) })} <DataLabel label={a.temperature.label} />
            </span>
          )}
        </p>
      </div>
    );
  return (
    <div className="v3-verdict">
      {(recorded || sample) && (
        <p className="sample-banner">
          <span>{recorded ? t("recordedBanner", { day: dayText(a.generatedAt, lang), time: clockText(a.generatedAt, lang) }) : t("sampleBanner")}</span>
          <button type="button" className="textbtn" onClick={onEdit}>
            {t("sampleUse")}
          </button>
        </p>
      )}
      <VerdictBlock
        v={tripVerdict(a, t, lang, legs)}
        apiLang={a.journey.lang}
        part={part === "head" ? "head" : "all"}
        hear={<Speak url={audioUrl} lang={lang} />}
        kicker={
          nowTrip && a.trips
            ? nowTrip.start
              ? t("tripOf", { n: nowTrip.index, total: a.trips.length, day: dayText(nowTrip.start, lang) })
              : t("tripOf", { n: nowTrip.index, total: a.trips.length, day: "" }).replace(/,\s*$/, "")
            : first
              ? `${first.kind === "train" ? t("stepTrain", { number: first.number }) : t("stepFlight", { number: first.number })}, ${t("fromTo", { from: placeName(first, "from", lang), to: placeName(first, "to", lang) })}`
              : ""
        }
      />
      {part === "all" && (
      <p className="v3-range">
        {a.temperature && Math.abs(now - Date.parse(a.temperature.observedAt)) <= TEMP_MAX_AGE && (
          <span className="v3-temp">
            {t("outside", { c: Math.round(a.temperature.celsius) })} {t("outsideAt", { place: place(AIRPORT_CITY[a.temperature.airportIata] ?? a.temperature.airportIata, lang) })} <DataLabel label={a.temperature.label} />
          </span>
        )}
      </p>
      )}
    </div>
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

function Board({ a, legs, t, lang, now, risks, onOpen, attach = [], prevLegs }: { a: JourneyAssessment; legs: JourneyLeg[]; t: T; lang: Lang; now: number; risks: ReturnType<typeof risksOf>; onOpen: (id: string) => void; attach?: ReturnType<typeof risksOf>; prevLegs?: Journey["legs"] }) {
  const isNew = (l: { number: string; date?: string }) => !!prevLegs && !prevLegs.some((p) => "number" in p && p.number === l.number && (p as { date?: string }).date === l.date);
  // Per risky leg with no steadier option: which other trains were checked, folded under that leg.
  const holder = a as JourneyAssessment & { optionsNotes?: { forLegId: string; text: string }[]; trips?: (TripSummary & { optionsNotes?: { forLegId: string; text: string }[] })[] };
  const notes = [...(holder.optionsNotes ?? []), ...(holder.trips ?? []).flatMap((tr) => tr.optionsNotes ?? [])].filter((n, k, xs) => n && typeof n.text === "string" && xs.findIndex((y) => y.forLegId === n.forLegId) === k);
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
          weak={weak && changeLevel(h) !== "low"}
          style={delay(i++)}
          line={
            <>
              {f.spare !== null && (f.spare >= 0 ? t("chg_spare", { min: f.spare }) : t("chg_short", { min: -f.spare }))}
              {f.absorb !== null && f.absorb > 0 && what && <>; {t("chg_missed", { what, min: f.absorb })}</>} <DataLabel label={sampleOr(a, "estimate")} />
            </>
          }
        />,
      );
      for (const r of attach.filter((x) => x.handover && x.handover.fromLegId === h.fromLegId && x.handover.toLegId === h.toLegId)) rows.push(<RiskNote key={`n-${r.kind}-${h.fromLegId}`} r={r} apiLang={a.journey.lang} style={delay(i++)} />);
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
          weak={a.weakestLink?.legId === l.id && !a.weakestLink.handover && legLevel(risks, l.id) !== "low"}
          onOpen={() => onOpen(l.id)}
          openLabel={t("openLeg", { name })}
          style={delay(i++)}
          fresh={isNew(l)}
        />,
      );
      for (const r of attach.filter((x) => x.legId === l.id)) rows.push(<RiskNote key={`n-${r.kind}-${l.id}`} r={r} apiLang={a.journey.lang} style={delay(i++)} />);
      for (const n of notes.filter((x) => x.forLegId === l.id))
        rows.push(
          <li key={`on-${l.id}`} className="rk-note opt-leg-note" style={delay(i++)}>
            <details>
              <summary className="textbtn">{pageT(v4Strings, lang)("optOthers")}</summary>
              <p className="rk-line" lang={a.journey.lang}>
                {n.text}
              </p>
            </details>
          </li>,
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

function LaterVerdict({ a, trip, total, t, lang, now, onWatchTrip, onBack, part = "all" }: { a: JourneyAssessment; trip: TripSummary; total: number; t: T; lang: Lang; now: number; onWatchTrip?: (t: TripSummary) => void; onBack: () => void; part?: "all" | "head" | "answers" }) {
  const open = !!trip.watchFrom && Date.parse(trip.watchFrom) <= now;
  const legs = a.journey.legs.filter((l) => trip.legIds.includes(l.id));
  if (part === "answers") return <VerdictBlock v={tripVerdict(a, t, lang, legs, trip)} apiLang={a.journey.lang} kicker={null} part="answers" />;
  return (
    <>
      <VerdictBlock
        v={tripVerdict(a, t, lang, legs, trip)}
        apiLang={a.journey.lang}
        part={part === "head" ? "head" : "all"}
        kicker={trip.start ? t("tripOf", { n: trip.index, total, day: dayText(trip.start, lang) }) : t("tripOf", { n: trip.index, total, day: "" })}
      />
      {trip.state === "later" && open && onWatchTrip && (
        <button type="button" className="textbtn" onClick={() => onWatchTrip(trip)}>
          {t("tripWatch")}
        </button>
      )}
      <button type="button" className="textbtn v3-back" onClick={onBack}>
        {t("backToTrip")}
      </button>
    </>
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

const ChatIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M4 5h16v11H9l-5 4z" />
  </svg>
);
