// Receiver view (/t/[code]): for the person meeting the traveller. Arrival range, and their own leave-at time
// from their minutes to the station or airport. Nothing personal: no names, no trip details beyond the place.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { LevelMark } from "../v3/parts";
import { v2Strings } from "../i18n/pages/v2";
import { v3bStrings } from "../i18n/pages/v3b";
import { DataLabel } from "../v3/parts";
import { RangeBand } from "../v3/RangeBand";
import { Roll } from "../fx/motion";
import { LampGlow } from "../fx/LampGlow";
import { v2api } from "./api";
import { sampleReceiver } from "./sample";
import { isPoint } from "./journey";
import recordedView from "./recorded/receiver.json";
import type { ReceiverView, TimeRange } from "./types";
import { AIRPORT_CITY, Credits, clock, clockText, dayText, otherDay, Loading } from "./ui";

const KEY = "foglink.v2.receiverMinutes";

/** Leave-at is the arrival less the minutes to get there, the same rule the server uses; sample and recorded views
 *  apply it here so the stepper works without a network. */
function leaveFrom(arrival: TimeRange, mins: number): TimeRange {
  const back = (iso: string) => new Date(Date.parse(iso) - mins * 60_000).toISOString();
  return { earliest: back(arrival.earliest), likely: back(arrival.likely), latest: back(arrival.latest), label: "estimate" };
}

export function Receiver({ code, now }: { code: string; now: number }) {
  const t = usePageT(v2Strings);
  const tb = usePageT(v3bStrings);
  const { lang } = useI18n();
  const [mins, setMins] = useState<number>(() => Number(localStorage.getItem(KEY)) || 30);
  const [view, setView] = useState<{ s: "loading" } | { s: "ok"; v: ReceiverView } | { s: "gone" } | { s: "error" }>({ s: "loading" });
  const sample = code === "sample";
  const recorded = code === "recorded";
  const [asked, setAsked] = useState(0);
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    try {
      localStorage.setItem(KEY, String(mins));
    } catch {
      /* ignore */
    }
    if (sample) return setView({ s: "ok", v: sampleReceiver(now) });
    if (recorded) return setView({ s: "ok", v: recordedView as ReceiverView });
    // Asked on opening, on a change of minutes and on "Check again" only: train data is rationed, so the page never
    // polls by itself.
    let live = true;
    const id = setTimeout(
      () =>
        v2api
          .receiver(code, mins, lang)
          .then((v) => live && setView({ s: "ok", v }))
          .catch((e) => live && setView({ s: e?.status === 404 ? "gone" : "error" }))
          .finally(() => live && setChecking(false)),
      250, // wait for the stepper to settle
    );
    return () => {
      live = false;
      clearTimeout(id);
    };
    // the language a link was opened in is enough; the screen words it from the fields
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, mins, sample, recorded, asked]);

  if (view.s !== "ok")
    return (
      <main id="main" className="v2-answer v2-wait v3b-state" tabIndex={-1}>
        <div className="v2-state" role={view.s === "loading" ? "status" : "alert"}>
          {view.s === "loading" ? <Loading text={t("loadReceiver")} rows={2} /> : <h1>{view.s === "gone" ? t("rxGone") : t("answerFailed")}</h1>}
          {view.s !== "loading" && <p>{view.s === "gone" ? t("rxGoneSub") : t("answerFailedSub")}</p>}
        </div>
      </main>
    );
  const v = (sample || recorded) && view.v.arrival ? { ...view.v, leaveAt: leaveFrom(view.v.arrival, mins) } : view.v;
  const where = place(v.placeName ?? AIRPORT_CITY[v.place] ?? v.place, lang) || t("rxTheStation");
  // The top medium or high risk of the trip, when the API sends it (optional field).
  const r = (v as typeof v & { risk?: { level?: string; text?: string } }).risk;
  const risk = r && (r.level === "medium" || r.level === "high") && r.text ? { level: r.level as "medium" | "high", text: r.text } : null;
  const leave = v.leaveAt ? clock(v.leaveAt.likely, lang) : null;
  return (
    <main id="main" className="v3-answer v3b v3b-rx" tabIndex={-1}>
      <div className="v3-cols">
        <div className="v3-left">
          <section className="v3-verdict" aria-labelledby="answer-title">
            {sample && (
              <p className="sample-banner">
                <span>{t("sampleData")}</span>
              </p>
            )}
            {recorded && (
              <p className="sample-banner">
                <span>
                  {t("recordedBanner", {
                    day: dayText(v.updatedAt, lang),
                    time: clockText(v.updatedAt, lang),
                  })}
                </span>
              </p>
            )}
            <p className="v3-kicker">{tb("rxGoing", { place: where })}</p>
            <div className={`rx-hero${risk ? ` rx-hero-${risk.level}` : ""}`}>
              {risk && <span className={`rx-halo halo-${risk.level}`} aria-hidden="true" />}
              {risk && <LampGlow level={risk.level} size={560} className="rx-lamp" />}
              <h1 id="answer-title" className="v3-time v3-in" tabIndex={-1}>
                {v.leaveAt && otherDay(v.leaveAt.likely, Date.parse(v.updatedAt)) && <span className="v3-day">{dayText(v.leaveAt.likely, lang)}</span>}
                {leave ? (
                  lang === "hi" ? (
                    <>
                      <span className="v3-big">
                        <span className="v3-part v3-part-pre">{leave.part}</span>
                        <Roll value={leave.time} />
                      </span>
                      <span className="v3-word">{t("v3LeaveAt")}</span>
                    </>
                  ) : (
                    <>
                      <span className="v3-word">{t("v3LeaveAt")}</span>
                      <span className="v3-big">
                        <Roll value={leave.time} />
                        <span className="v3-part">{leave.part}</span>
                      </span>
                    </>
                  )
                ) : (
                  <span className="v3-word">{t("rxNoTime")}</span>
                )}
              </h1>
              {risk && (
                <p className="rx-risk">
                  <LevelMark level={risk.level} /> <span lang={v.lang}>{risk.text}</span>
                </p>
              )}
            </div>
            {v.arrival && v.leaveAt && (
              <p className="v3-range">
                {t("rxForLikely", { time: clockText(v.arrival.likely, lang) })} <DataLabel label={v.arrival.label} />
              </p>
            )}
          </section>
          <div className="rx-side">
            {v.arrival && (
              <div className="v3b-arrive">
                <RangeBand r={v.arrival} lang={lang} label={tb("rxArriveLabel")} />
                <DataLabel label={v.arrival.label} />
              </div>
            )}
            {v.arrival && v.leaveAt && !isPoint(v.arrival) && v.leaveAt.earliest !== v.leaveAt.likely && (
              <p className="rx-early">
                {t("rxEarly", {
                  arr: clockText(v.arrival.earliest, lang),
                  leave: clockText(v.leaveAt.earliest, lang),
                })}
              </p>
            )}
            <div className="home-min v3b-min">
              <span id="rx-m">{t("rxMinutes", { place: where })}</span>
              <div className="stepper" role="group" aria-labelledby="rx-m">
                <button type="button" aria-label={t("less")} onClick={() => setMins((m) => Math.max(5, m - 5))}>
                  −
                </button>
                <output aria-live="polite" className="time">
                  {t("minutes", { n: mins })}
                </output>
                <button type="button" aria-label={t("more")} onClick={() => setMins((m) => Math.min(240, m + 5))}>
                  +
                </button>
              </div>
            </div>
            <p className="checked v3b-checked">
              {t("checked", { time: clockText(v.updatedAt, lang) })}{" "}
              {!sample && !recorded && (
                <button
                  type="button"
                  className={`v3b-second rx-again${checking ? " is-loading" : ""}`}
                  aria-busy={checking}
                  onClick={() => {
                    setChecking(true);
                    setAsked((n) => n + 1);
                  }}
                >
                  <span className="label">{t("rxCheckAgain")}</span>
                </button>
              )}
            </p>
          </div>
          <div className="rx-foot">
            <p className="privacy-line">{t("rxPrivate")}</p>
            <Credits sources={v.sources} />
          </div>
        </div>
      </div>
    </main>
  );
}

/** A receiver address without a valid code: say so plainly, echo nothing back. */
export function BadLink() {
  const t = usePageT(v2Strings);
  return (
    <main id="main" className="v2-answer v2-wait v3b-state" tabIndex={-1}>
      <div className="v2-state" role="alert">
        <h1>{t("rxBadLink")}</h1>
        <p>{t("rxBadLinkSub")}</p>
        <a className="textbtn" href="/">
          {t("rxBadLinkHome")}
        </a>
      </div>
    </main>
  );
}
