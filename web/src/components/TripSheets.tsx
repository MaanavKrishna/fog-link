// The detail one tap away: why, your rights, sources, and watching the trip.
import { useEffect, useId, useState } from "react";
import type { ExplainResult, Freshness, Leg, Origin, SourceRef, TripAssessment } from "../api/types";
import { ApiError, api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { formatIST, istDate, toMs } from "../lib/time";
import type { SavedTrip } from "../lib/trip";
import { Sheet } from "./Sheet";

/** Only http(s) links are ever rendered. */
export function safeUrl(u: string): string | null {
  try {
    const x = new URL(u);
    return x.protocol === "https:" || x.protocol === "http:" ? x.href : null;
  } catch {
    return null;
  }
}

function Ext({ href, children }: { href: string; children: React.ReactNode }) {
  const u = safeUrl(href);
  if (!u) return <span>{children}</span>;
  return (
    <a href={u} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

// ---------- why ----------

export function WhySheet({
  open,
  onClose,
  a,
  trip,
  apiLang,
}: {
  open: boolean;
  onClose: () => void;
  a: TripAssessment;
  trip: SavedTrip;
  /** The language the assessment's own sentences were written in (the app does not re-ask on a language flip). */
  apiLang?: "en" | "hi";
}) {
  const { t, lang } = useI18n();
  const [plain, setPlain] = useState<ExplainResult | null | "loading" | "error">(null);
  const key = `${lang}|${a.generatedAt}`;
  const [loadedFor, setLoadedFor] = useState("");
  useEffect(() => {
    if (!open || loadedFor === key) return;
    setLoadedFor(key);
    setPlain("loading");
    api
      .explain({ legs: trip.legs, transferMinutes: trip.transferMinutes }, a, lang)
      .then((r) => setPlain(r.data))
      .catch(() => setPlain("error"));
  }, [open, key]); // eslint-disable-line react-hooks/exhaustive-deps

  const legName = (id: string) => {
    const l = a.legs.find((x) => x.id === id);
    return l ? `${l.number} ${l.from}–${l.to}` : id;
  };
  return (
    <Sheet open={open} title={t("whyTitle")} onClose={onClose}>
      <section>
        <h3>{t("whyApiSays")}</h3>
        <p lang={apiLang}>{a.headline.text}</p>
      </section>
      {a.connections.length > 0 && (
        <section>
          <h3>{t("whyTheMaths")}</h3>
          <ul className="lines" lang={apiLang}>
            {a.connections.flatMap((c) => c.arithmetic.map((line, i) => <li key={`${c.fromLegId}-${i}`}>{line}</li>))}
          </ul>
        </section>
      )}
      {a.exposures.length > 0 && (
        <section>
          <h3>{t("whyFog")}</h3>
          {a.exposures.map((e) => (
            <div key={e.legId} style={{ marginBottom: "var(--s-4)" }}>
              <p className="meta" style={{ marginBottom: "var(--s-2)" }}>
                {legName(e.legId)}
              </p>
              <ul className="lines" lang={apiLang}>
                {e.exposure.reasons.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}
      {a.assumptions.length > 0 && (
        <section>
          <h3>{t("whyAssumed")}</h3>
          <ul className="lines" lang={apiLang}>
            {a.assumptions.map((x) => (
              <li key={x.id}>{x.text}</li>
            ))}
          </ul>
        </section>
      )}
      <section aria-busy={plain === "loading"}>
        <h3>{t("whyPlain")}</h3>
        {plain === "loading" && <p className="meta">{t("whyPlainLoading")}</p>}
        {plain === "error" && <p className="meta">{t("serviceDown")}</p>}
        {plain && typeof plain === "object" && (
          <>
            <div style={{ whiteSpace: "pre-line" }}>{plain.text}</div>
            <p className="meta" style={{ marginTop: "var(--s-2)" }}>
              {plain.generatedBy === "model" ? t("whyByModel") : t("whyByTemplate")}
            </p>
          </>
        )}
      </section>
    </Sheet>
  );
}

// ---------- rights ----------

export function RightsSheet({ open, onClose, a, now }: { open: boolean; onClose: () => void; a: TripAssessment; now: number }) {
  const { t, lang } = useI18n();
  const seen = new Set<string>();
  const rights = a.rights.filter((r) => {
    const k = `${r.rule.id}|${r.legId ?? ""}`;
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
  const groups: [StringKey, typeof rights][] = [
    ["rightsNow", rights.filter((r) => r.applies === "now")],
    ["rightsIf", rights.filter((r) => r.applies === "if-it-happens")],
  ];
  return (
    <Sheet open={open} title={t("rightsTitle")} onClose={onClose}>
      <p className="note">{t("rightsIntro")}</p>
      {rights.length === 0 && <p>{t("rightsNone")}</p>}
      {groups
        .filter(([, list]) => list.length > 0)
        .map(([head, list]) => (
          <section key={head}>
            <h3>{t(head)}</h3>
            <div style={{ display: "grid", gap: "var(--s-5)" }}>
              {list.map((r) => {
                const hi = lang === "hi" ? r.rule.hi : undefined;
                const showBy = r.deadline && toMs(r.deadline) > now;
                return (
                  <article key={`${r.rule.id}-${r.legId ?? ""}`} className="rule">
                    <h4>{hi?.situation ?? r.rule.situation}</h4>
                    <p>{hi?.entitlement ?? r.rule.entitlement}</p>
                    <p>{hi?.action ?? r.rule.action}</p>
                    {showBy && (
                      <p className="by">
                        {t("rightsBy", { time: `${dateLabel(istDate(r.deadline!), lang)}, ${formatIST(r.deadline!)}` })}
                      </p>
                    )}
                    {r.rule.status === "unsettled" && <p className="notice">{t("rightsUnsettled")}</p>}
                    {(hi?.caveat ?? r.rule.caveat) && <p className="meta">{hi?.caveat ?? r.rule.caveat}</p>}
                    <blockquote lang="en">
                      <span className="sr-only">{t("rightsWording")}: </span>
                      {r.rule.quote}
                    </blockquote>
                    <p className="meta">
                      <Ext href={r.rule.source.url}>{r.rule.source.label}</Ext>
                    </p>
                  </article>
                );
              })}
            </div>
          </section>
        ))}
    </Sheet>
  );
}

// ---------- sources ----------

const FRESH: Record<Freshness, StringKey> = {
  live: "freshLive",
  forecast: "freshForecast",
  history: "freshHistory",
  schedule: "freshSchedule",
  sample: "freshSample",
};

export function SourcesSheet({ open, onClose, sources, origin }: { open: boolean; onClose: () => void; sources: SourceRef[]; origin: Origin }) {
  const { t, lang } = useI18n();
  const unique = [...new Map(sources.map((s) => [s.id, s])).values()];
  return (
    <Sheet open={open} title={t("sourcesTitle")} onClose={onClose}>
      {origin === "sample" && <p className="notice">{t("sampleData")}</p>}
      {origin === "fixture" && <p className="notice">{t("fixtureData")}</p>}
      <ul style={{ display: "grid", gap: "var(--s-4)" }}>
        {unique.map((s) => (
          <li key={s.id} className="source">
            <span className="meta">
              {t(FRESH[s.freshness])}
              {s.asOf ? `, ${t("asOf", { date: dateLabel(s.asOf, lang) })}` : ""}
            </span>
            <Ext href={s.url}>{s.label}</Ext>
          </li>
        ))}
      </ul>
      <p className="note">{t("disclaimer")}</p>
    </Sheet>
  );
}

// ---------- watch ----------

type WatchState = { s: "idle" } | { s: "sending" } | { s: "done" } | { s: "error"; key: StringKey };

export function WatchSheet({
  open,
  onClose,
  legs,
  transferMinutes,
  available,
  example,
  onUnavailable,
}: {
  open: boolean;
  onClose: () => void;
  legs: Leg[];
  transferMinutes?: number;
  available: boolean;
  example: boolean;
  onUnavailable: () => void;
}) {
  const { t, lang } = useI18n();
  const id = useId();
  const [email, setEmail] = useState("");
  const [consent, setConsent] = useState(false);
  const [state, setState] = useState<WatchState>({ s: "idle" });
  const lastArr = legs.reduce((m, l) => Math.max(m, toMs(l.scheduledArr)), 0);
  const until = `${dateLabel(istDate(lastArr), lang)}, ${formatIST(lastArr)}`;
  const valid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim());

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!valid || !consent) return setState({ s: "error", key: "watchInvalid" });
    setState({ s: "sending" });
    try {
      await api.watch({ email: email.trim(), trip: { legs, transferMinutes }, lang });
      setState({ s: "done" });
      setEmail("");
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501 || err.status === 503)) {
        setState({ s: "error", key: "watchOff" });
        onUnavailable();
      } else if (err instanceof ApiError && err.status === 429) setState({ s: "error", key: err.message === "watch-limit" ? "watchLimit" : "busy" });
      else if (err instanceof ApiError && err.status === 400)
        setState({ s: "error", key: err.detail === "trip-over" ? "watchOver" : err.detail === "bad-address" ? "watchInvalid" : "watchRejected" });
      else setState({ s: "error", key: "watchError" });
    }
  };

  return (
    <Sheet open={open} title={t("watchTitle")} onClose={onClose}>
      {example ? (
        <p>{t("watchNeedsReal")}</p>
      ) : !available ? (
        <p>{t("watchOff")}</p>
      ) : state.s === "done" ? (
        <p role="status">{t("watchDone")}</p>
      ) : (
        <form onSubmit={submit} noValidate style={{ display: "grid", gap: "var(--s-5)" }}>
          <p>{t("watchIntro")}</p>
          <div className="field">
            <label htmlFor={`${id}-e`}>{t("watchEmail")}</label>
            <input
              id={`${id}-e`}
              type="email"
              inputMode="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              aria-invalid={state.s === "error" && state.key === "watchInvalid" && !valid ? true : undefined}
            />
          </div>
          <label className="consent" htmlFor={`${id}-ok`}>
            <input id={`${id}-ok`} type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>{t("watchConsent", { until })}</span>
          </label>
          <button type="submit" className="board" style={{ justifyContent: "center" }} disabled={state.s === "sending"}>
            {state.s === "sending" ? t("watchSending") : t("watchSubmit")}
          </button>
          <p role="status" className={state.s === "error" ? "err" : ""}>
            {state.s === "error" ? t(state.key) : ""}
          </p>
        </form>
      )}
    </Sheet>
  );
}
