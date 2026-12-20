// How it works: the six steps of a trip check (reads, looks up, decides, suggests, talks, tells) as one drawn line, each
// with one sentence and a folded "more"; then how it stays honest and what a text model does and does not do; then the
// AWS services, what it cannot do, and the details (leave time, labels, fog numbers, the fog model, privacy).
import { useEffect, useId, useRef, useState } from "react";
import { useSlider } from "../fx/motion";
import { useMedia } from "../fx/env";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v3RightsStrings } from "../i18n/pages/v3-rights";
import { api } from "../api/client";
import type { SourceRef } from "../api/types";
import { v2api } from "./api";
import type { FogModelCard } from "./types";
import { Credits, Tag } from "./ui";
import { nth, useReveal } from "./FogRecord";

/** The services in the deployed stack, as listed from it. Names are product names and stay in English. */
const AWS = [
  ["apigw", "Amazon API Gateway (HTTP API)"],
  ["lambda", "AWS Lambda"],
  ["ddb", "Amazon DynamoDB"],
  ["sched", "Amazon EventBridge Scheduler"],
  ["sfn", "AWS Step Functions"],
  ["s3", "Amazon S3"],
  ["textract", "Amazon Textract"],
  ["bedrock", "Amazon Bedrock (Amazon Nova Lite, Amazon Ergo, Amazon Nova Pro)"],
  ["transcribe", "Amazon Transcribe"],
  ["polly", "Amazon Polly"],
  ["ssm", "AWS Systems Manager Parameter Store"],
  ["logs", "Amazon CloudWatch Logs"],
  ["iam", "AWS IAM"],
] as const;

/** The six stops of the line: heading, one sentence, the folded detail, and whether the stop is new. Start shows only
 * s1H..s4H, so those four keys keep their words. */
const STEPS = [
  { h: "s1H", body: "s1", more: ["s1m1", "s1m2", "s1m3", "s1m4"], isNew: false },
  { h: "s2H", body: "s2", more: ["s2m1", "s2m2", "s2m3"], isNew: false },
  { h: "s3H", body: "s3", more: ["s3m1", "s3m2", "s3m3"], isNew: false },
  { h: "sSugH", body: "sSug", more: ["sSugM1", "sSugM2", "sSugM3"], isNew: true },
  { h: "sTalkH", body: "sTalk", more: ["sTalkM1", "sTalkM2", "sTalkM3"], isNew: true },
  { h: "s4H", body: "s4", more: ["s4m1", "s4m2", "s4m3"], isNew: false },
] as const;

/** Each limit is backed by the code or the API: live flight boards at three airports, live-data fallback, train-data
 * allowance, the 120 km / 3 hour fog rule, no booking routes and no seat or fare check, and WATCH_MAX_DAYS_AHEAD.
 * lim6 (no PNR status) stays in the strings but is left off to keep the page short; privacy covers it. */
const LIMITS = ["lim1", "lim2", "lim3", "lim4", "lim5", "lim7"] as const;

const ICAO_CITY: Record<string, string> = {
  VIDP: "Delhi",
  VILK: "Lucknow",
  VIAR: "Amritsar",
  VEPT: "Patna",
  VEGY: "Gaya",
};

type TT = ReturnType<typeof usePageT<typeof v3RightsStrings.en>>;
const SERVICES = /Amazon Textract|Amazon Transcribe|Amazon Bedrock|Amazon Polly|AWS Step Functions/g;

/** A step's detail as short points: a bold lead-in and its sentence, with the AWS services it names as quiet labels. */
function Points({ t, keys }: { t: TT; keys: readonly string[] }) {
  return (
    <ul className="h4-points">
      {keys.map((k) => {
        const text = t(k as keyof typeof v3RightsStrings.en);
        const services = [...new Set(text.match(SERVICES) ?? [])];
        return (
          <li key={k}>
            <strong>{t(`${k}L` as keyof typeof v3RightsStrings.en)}</strong>
            <span>{text}</span>
            {services.length > 0 && (
              <span className="h4-svc">
                {services.map((x) => (
                  <span key={x}>{x}</span>
                ))}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** One step's detail: name and summary on the left, the points on the right. */
function StepDetail({ t, i }: { t: TT; i: number }) {
  const st = STEPS[i];
  return (
    <div className="h4-panel-in">
      <div className="h4-panel-head">
        <h3>
          {t(st.h)}
          {st.isNew && <span className="h3-new">{t("hNew")}</span>}
        </h3>
        <p>{t(st.body)}</p>
      </div>
      <Points t={t} keys={st.more} />
    </div>
  );
}

const HEADER_PX = 72;

/**
 * The six stops. Wide screens with room: a pinned scroll scene. The section is tall; a sticky stage holds the line
 * and one shared detail panel, and scroll progress picks the step (the line's ink fills towards the current stop; a
 * step changes only once progress has settled in it, so a fast scroll does not flicker). Clicking a stop or the arrow
 * keys scroll to that step, so scroll and selection always agree. Short screens: the same selector without pinning.
 * Reduced motion: every step's detail, stacked. Phones: an accordion down the line that opens as you scroll.
 */
function StepTabs({ t }: { t: TT }) {
  const wide = useMedia("(min-width: 900px)");
  const tall = useMedia("(min-height: 620px)");
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const pinned = wide && tall && !reduced;
  const [sel, setSel] = useState(0);
  const [open, setOpen] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const scene = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const fill = useRef<HTMLSpanElement>(null);
  const narrow = useRef<HTMLOListElement>(null);
  const bar = useSlider(box, '.h4-tab[aria-selected="true"]', [sel, pinned]);
  const ids = useId();

  // Scroll progress through the scene: continuous for the line fill, settled (about 80 ms) for the step.
  useEffect(() => {
    if (!pinned) return;
    let raf = 0;
    let settle = 0;
    let cur = 0;
    const read = () => {
      raf = 0;
      const w = scene.current;
      const g = stage.current;
      if (!w || !g) return;
      const r = w.getBoundingClientRect();
      const span = Math.max(1, w.offsetHeight - g.offsetHeight);
      const p = Math.min(1, Math.max(0, (HEADER_PX - r.top) / span));
      const f = Math.min(1, Math.max(0, (p * STEPS.length - 0.5) / (STEPS.length - 1)));
      if (fill.current) fill.current.style.transform = `scaleX(${f})`;
      const raw = Math.min(STEPS.length - 1, Math.floor(p * STEPS.length));
      // Hysteresis: leave the current step only once progress is clearly inside another.
      const pos = p * STEPS.length;
      const next = raw !== cur && (pos > cur + 1.06 || pos < cur - 0.06) ? raw : cur;
      if (next !== cur) {
        clearTimeout(settle);
        settle = window.setTimeout(() => {
          cur = next;
          setSel(next);
        }, 80);
      }
    };
    const on = () => {
      if (!raf) raf = requestAnimationFrame(read);
    };
    read();
    window.addEventListener("scroll", on, { passive: true });
    window.addEventListener("resize", on);
    return () => {
      window.removeEventListener("scroll", on);
      window.removeEventListener("resize", on);
      cancelAnimationFrame(raf);
      clearTimeout(settle);
    };
  }, [pinned]);

  // Phones: the stop crossing the middle of the screen opens; a tap opens one until the next stop is scrolled past.
  useEffect(() => {
    if (wide || !narrow.current) return;
    const items = [...narrow.current.querySelectorAll<HTMLElement>(".h4-acc")];
    const io = new IntersectionObserver(
      (es) => {
        for (const e of es) if (e.isIntersecting) setOpen(items.indexOf(e.target as HTMLElement));
      },
      { rootMargin: "-45% 0px -50% 0px" },
    );
    items.forEach((x) => io.observe(x));
    return () => io.disconnect();
  }, [wide]);

  const choose = (i: number) => {
    const n = (i + STEPS.length) % STEPS.length;
    setSel(n);
    box.current?.querySelectorAll<HTMLButtonElement>(".h4-tab")[n]?.focus({ preventScroll: true });
    const w = scene.current;
    const g = stage.current;
    if (pinned && w && g) {
      const span = w.offsetHeight - g.offsetHeight;
      const top = w.getBoundingClientRect().top + window.scrollY - HEADER_PX + ((n + 0.5) / STEPS.length) * span;
      window.scrollTo({ top, behavior: "smooth" });
    }
  };

  if (wide && reduced)
    return (
      <ol className="h4-stack">
        {STEPS.map((x, i) => (
          <li key={x.h} className="h4-panel">
            <StepDetail t={t} i={i} />
          </li>
        ))}
      </ol>
    );

  return (
    <>
      <div ref={scene} className={`h4-wide${pinned ? " h4-scene" : ""}`} style={pinned ? { height: `calc(${STEPS.length} * 70vh)` } : undefined}>
        <div ref={stage} className="h4-stage">
          <div
            ref={box}
            className="h4-tabs slider-box"
            role="tablist"
            aria-label={t("hStepsH")}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight") choose(sel + 1);
              else if (e.key === "ArrowLeft") choose(sel - 1);
              else if (e.key === "Home") choose(0);
              else if (e.key === "End") choose(STEPS.length - 1);
              else return;
              e.preventDefault();
            }}
          >
            {pinned && <span ref={fill} className="h4-fill" aria-hidden="true" />}
            <span aria-hidden="true" className="slider" style={bar} />
            {STEPS.map((x, i) => (
              <button
                key={x.h}
                type="button"
                role="tab"
                id={`${ids}-t${i}`}
                aria-selected={i === sel}
                aria-controls={`${ids}-p`}
                tabIndex={i === sel ? 0 : -1}
                className={`h4-tab${pinned && i < sel ? " is-past" : ""}`}
                onClick={() => choose(i)}
              >
                <span className="h4-dot" aria-hidden="true" />
                <span className="h4-name">
                  {t(x.h)}
                  {x.isNew && <span className="h3-new">{t("hNew")}</span>}
                </span>
                <span className="h4-one">{t(x.body)}</span>
              </button>
            ))}
          </div>
          <div className="h4-panel" role="tabpanel" id={`${ids}-p`} aria-labelledby={`${ids}-t${sel}`}>
            <div key={sel}>
              <StepDetail t={t} i={sel} />
            </div>
          </div>
        </div>
      </div>

      <ol ref={narrow} className="h4-narrow" style={{ ["--open" as string]: open < 0 ? 0 : (open + 0.5) / STEPS.length }}>
        <span className="h4-nfill" aria-hidden="true" />
        {STEPS.map((x, i) => (
          <li key={x.h} className={`h4-acc${open === i ? " is-open" : ""}`}>
            <button type="button" className="h4-acc-btn" aria-expanded={open === i} aria-controls={`${ids}-a${i}`} onClick={() => setOpen(open === i ? -1 : i)}>
              <span className="h4-dot" aria-hidden="true" />
              <span className="h4-name">
                {t(x.h)}
                {x.isNew && <span className="h3-new">{t("hNew")}</span>}
              </span>
              <span className="h4-one">{t(x.body)}</span>
              <span className="r3-chev" aria-hidden="true" />
            </button>
            <div className="h4-acc-wrap">
              <div className="h4-acc-body" id={`${ids}-a${i}`} inert={open !== i}>
                <Points t={t} keys={x.more} />
              </div>
            </div>
          </li>
        ))}
      </ol>
    </>
  );
}

export function HowV2() {
  const t = usePageT(v3RightsStrings);
  const t2 = usePageT(v2Strings);
  const { lang, t: tg } = useI18n();
  const [card, setCard] = useState<FogModelCard | null | "none">(null);
  const [sources, setSources] = useState<SourceRef[]>([]);
  const aws = useReveal<HTMLDListElement>();
  useEffect(() => {
    v2api.model(lang).then(setCard, () => setCard("none"));
  }, [lang]);
  useEffect(() => {
    api.sources().then(
      (r) => r.origin === "api" && setSources(r.data),
      () => {},
    );
  }, []);
  return (
    <main id="main" className="page h3" tabIndex={-1}>
      <header className="r3-head">
        <h1 className="page-title">{t2("hwTitle", { app: tg("appName") })}</h1>
        <p className="page-lead">{t("hLead")}</p>
      </header>

      <section aria-labelledby="h3-steps" className="h4">
        <h2 id="h3-steps" className="r3-h">
          {t("hStepsH")}
        </h2>
        <StepTabs t={t} />
      </section>

      <div className="h3-after h4-after">
        <section className="h4-block" aria-labelledby="h3-honest">
          <h2 id="h3-honest" className="r3-h">
            {t("hHonestH")}
          </h2>
          <p className="h4-lead">{t("hHonest")}</p>
          <Points t={t} keys={["hHonestM1", "hHonestM2"]} />
          <a className="textbtn r3-link" href="/record/">
            {t("hHonestLink")}
          </a>
        </section>
        <section className="h4-block h3-model" aria-labelledby="h3-model">
          <h2 id="h3-model" className="r3-h">
            {t("hModelH")}
          </h2>
          <dl className="h3-model-dl">
            <div>
              <dt>{t("hModelDoesK")}</dt>
              <dd>{t("hModelDoes")}</dd>
            </div>
            <div className="h3-model-never">
              <dt>{t("hModelNotK")}</dt>
              <dd>{t("hModelNot")}</dd>
            </div>
          </dl>
          <p className="h3-privline">{t("hPrivacyLine")}</p>
        </section>
      </div>

      <div className="h3-cols">
        <section className="h3-awsbox" aria-labelledby="h3-aws">
          <h2 id="h3-aws" className="r3-h">
            {t2("hwAwsH")}
          </h2>
          <p className="r3-note">{t2("hwAwsLead")}</p>
          <dl ref={aws.ref} className={`h3-aws ${aws.cls}`}>
            <div className="h3-aws-head" aria-hidden="true">
              <span>{t("hService")}</span>
              <span>{t("hDoes")}</span>
            </div>
            {AWS.map(([k, name], i) => (
              <div key={k} className="h3-aws-row" style={nth(i)}>
                <dt lang="en">{name}</dt>
                <dd>{k === "bedrock" ? t("hAwsBedrock") : t2(`aws_${k}`)}</dd>
              </div>
            ))}
          </dl>
        </section>

        <aside className="h3-side" aria-labelledby="h3-limits">
          <h2 id="h3-limits" className="r3-h">
            {t("hLimitsH")}
          </h2>
          <ul className="h3-limits">
            {LIMITS.map((k) => (
              <li key={k}>{t(k)}</li>
            ))}
          </ul>
        </aside>

        <section className="h3-details" aria-labelledby="h3-details">
          <h2 id="h3-details" className="r3-h">
            {t("hDetailsH")}
          </h2>
          <ul className="r3-rows">
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwLeaveH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <ol className="h3-ol">
                      <li>{t2("hwLeave1")}</li>
                      <li>{t2("hwLeave2")}</li>
                      <li>{t2("hwLeave3")}</li>
                      <li>{t2("hwLeave4")}</li>
                    </ol>
                    <p>{t2("hwPlain")}</p>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwLabelsH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <dl className="h3-labels">
                      {(["live", "forecast", "history", "estimate", "schedule", "sample"] as const).map((l) => (
                        <div key={l}>
                          <dt>
                            <Tag label={l} />
                          </dt>
                          <dd>{t2(`lab_${l}`)}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwFogH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <p>{t2("hwFog1")}</p>
                    <p>{t2("hwFog2")}</p>
                    <p>{t2("hwFog3")}</p>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwModelH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    {card === null ? (
                      <p className="r3-skel-text" role="status">
                        {t("hModelLoading")}
                      </p>
                    ) : card !== "none" ? (
                      <>
                        <p>
                          {t2("hwModelAt", {
                            cities: card.modelAirports.map((c) => place(ICAO_CITY[c] ?? c, lang)).join(", "),
                          })}
                        </p>
                        {card.selectionNoteShort && <p>{card.selectionNoteShort}</p>}
                      </>
                    ) : (
                      <p>{t2("hwModelNone")}</p>
                    )}
                    <a className="textbtn r3-link" href="/record/">
                      {t2("hwRecordLink")}
                    </a>
                  </div>
                </div>
              </details>
            </li>
            <li>
              <details className="r3-row">
                <summary>
                  <span className="r3-title">{t2("hwPrivacyH")}</span>
                  <span className="r3-chev" aria-hidden="true" />
                </summary>
                <div className="r3-acc">
                  <div className="r3-body">
                    <p>{t("hPrivacy")}</p>
                  </div>
                </div>
              </details>
            </li>
          </ul>
        </section>
      </div>

      <Credits sources={sources} />
    </main>
  );
}
