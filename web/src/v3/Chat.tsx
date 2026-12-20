// "Ask about this trip": a conversation about the plan on screen. A text model talks; every fact, option and count
// comes from the checker (POST /v2/chat). The transcript lives in memory only and is never stored.
import { useEffect, useRef, useState } from "react";
import { usePageT } from "../i18n/page";
import { v4Strings } from "../i18n/pages/v4";
import { ApiError, apiHttp } from "../api/client";
import type { Journey, JourneyAssessment, Lang } from "../v2/types";
import { risksOf } from "../v2/risk";
import { StreamText } from "../fx/motion";
import { OptionBlock, journeyOf, type OptionCard } from "./Options";

type Msg = { role: "user" | "assistant"; text: string; cards?: OptionCard[]; readBy?: string; proposed?: Journey | null; kept?: boolean; capped?: boolean; took?: number; at?: number; switched?: boolean };
type Offer = unknown;
type ChatResponse = { reply?: string; cards?: OptionCard[]; suggestions?: string[]; readBy?: string; proposedJourney?: unknown; offer?: Offer; capReached?: string | null };

/** The plan the checker proposes: a whole journey, or its legs list on the trip on screen. */
function proposedOf(x: unknown, base: Journey): Journey | null {
  if (Array.isArray(x)) return x.length > 0 ? { ...base, legs: x as Journey["legs"] } : null;
  return journeyOf(x);
}

/** Starter questions from the trip itself: the train at risk, and a day earlier. */
function starters(a: JourneyAssessment, t: ReturnType<typeof usePageT<typeof v4Strings.en>>): string[] {
  const risky = risksOf(a).find((r) => (r.kind === "cancellation" || r.kind === "long-delay") && r.level !== "low" && r.legId);
  const leg = risky && a.journey.legs.find((l) => l.id === risky.legId);
  const n = leg && (leg.kind === "train" || leg.kind === "flight") ? leg.number : null;
  return [...(n ? [t("askSafer", { number: n }), t("askCancelled", { number: n })] : []), t("askEarlier")];
}

/** Development only (?chatfixture): a canned reply in the response's shape, until the endpoint is live. */
async function fixture(q: string, a: JourneyAssessment): Promise<ChatResponse> {
  await new Promise((r) => setTimeout(r, 900));
  const lang = a.journey.lang;
  return {
    reply: lang === "hi" ? `"${q}" के लिए जाँच ने यह पाया (नमूना जवाब)।` : `For "${q}", the checker found this (sample reply).`,
    cards: [
      {
        title: lang === "hi" ? "नमूना विकल्प" : "Sample option",
        legs: [{ mode: "train", number: "S-101", from: "AGC", to: "CDG", depart: a.journey.legs[0] && "scheduledDep" in a.journey.legs[0] ? a.journey.legs[0].scheduledDep : undefined }],
        why: lang === "hi" ? "नमूना कारण।" : "Sample reason.",
        evidence: { cancelledRuns: 0, runsChecked: 14 },
        tradeoff: lang === "hi" ? "नमूना समझौता।" : "Sample trade-off.",
        label: "sample",
      },
    ],
    suggestions: [],
    readBy: "rules",
  };
}

/** One conversation per answer, shared by the wide panel and the phone sheet. In memory only. */
export function useChatThread(resetKey?: string) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [state, setState] = useState<"idle" | "thinking" | "error" | "cap">("idle");
  const [suggest, setSuggest] = useState<string[]>([]);
  // The last reply's offer goes back with the next message, so a yes re-checks the trip with it.
  const [offer, setOffer] = useState<Offer | null>(null);
  const [capText, setCapText] = useState<string | null>(null);
  // A new plan starts a new conversation.
  const seen = useRef(resetKey);
  useEffect(() => {
    if (seen.current === resetKey) return;
    seen.current = resetKey;
    setMsgs([]);
    setSuggest([]);
    setOffer(null);
    setCapText(null);
    setState("idle");
  }, [resetKey]);
  return { msgs, setMsgs, state, setState, suggest, setSuggest, offer, setOffer, capText, setCapText };
}
export type ChatThread = ReturnType<typeof useChatThread>;

export function ChatPanel({ a, lang, tripIndex, onUseJourney, onBackToPlan, autoFocus, thread }: { a: JourneyAssessment; lang: Lang; tripIndex: number | null; onUseJourney?: (j: Journey) => void; onBackToPlan?: () => void; autoFocus?: boolean; thread?: ChatThread }) {
  const t = usePageT(v4Strings);
  const own = useChatThread();
  const { msgs, setMsgs, state, setState, suggest, setSuggest, offer, setOffer, capText, setCapText } = thread ?? own;
  const [text, setText] = useState("");
  // Replies can take several seconds: after five, the thinking line says it is still checking.
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (state !== "thinking") return setSlow(false);
    const id = setTimeout(() => setSlow(true), 5000);
    return () => clearTimeout(id);
  }, [state]);
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const apiLang = a.journey.lang;
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);
  useEffect(() => {
    if (msgs.length > 0) end.current?.scrollIntoView({ block: "nearest" });
  }, [msgs, state]);

  // The thinking line counts seconds; when the reply lands it folds into "Thought for N s" (model replies) or
  // "From the checker". The orb breathes at rest, swirls while thinking and pulses while a reply streams in.
  const started = useRef(0);
  const [secs, setSecs] = useState(0);
  const [speaking, setSpeaking] = useState(false);
  // Stateful send: label, then a spinner while thinking, then a tick for a moment when the reply lands.
  const [sentOk, setSentOk] = useState(false);
  useEffect(() => {
    if (!sentOk) return;
    const id = setTimeout(() => setSentOk(false), 900);
    return () => clearTimeout(id);
  }, [sentOk]);
  useEffect(() => {
    if (state !== "thinking") return;
    setSecs(0);
    const id = setInterval(() => setSecs(Math.round((Date.now() - started.current) / 1000)), 1000);
    return () => clearInterval(id);
  }, [state]);
  useEffect(() => {
    if (!speaking) return;
    const id = setTimeout(() => setSpeaking(false), 1600);
    return () => clearTimeout(id);
  }, [speaking]);
  const grow = () => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    if (el.value) el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };
  useEffect(grow, [text]);

  const ask = async (q: string) => {
    const question = q.trim().slice(0, 600);
    if (!question || state === "thinking") return;
    started.current = Date.now();
    const next: Msg[] = [...msgs, { role: "user", text: question }];
    setMsgs(next);
    setText("");
    setState("thinking");
    try {
      const useFixture = process.env.NODE_ENV === "development" && new URLSearchParams(location.search).has("chatfixture");
      const body = { journey: a.journey, tripIndex, lang, messages: next.slice(-12).map((m) => ({ role: m.role, text: m.text.slice(0, 600) })), ...(offer ? { offer } : {}) };
      const res = useFixture ? await fixture(question, a) : await apiHttp<ChatResponse>("POST", "/v2/chat", body);
      setMsgs([...next, { role: "assistant", text: res.reply ?? "", cards: res.cards ?? [], readBy: res.readBy, proposed: proposedOf(res.proposedJourney, a.journey), capped: !!res.capReached, took: Math.max(1, Math.round((Date.now() - started.current) / 1000)), at: Date.now() }]);
      setSpeaking(true);
      setSentOk(true);
      setOffer(res.offer === undefined || res.offer === null || (Array.isArray(res.offer) && res.offer.length === 0) ? null : res.offer);
      setSuggest(Array.isArray(res.suggestions) ? res.suggestions.slice(0, 3) : []);
      setState("idle");
    } catch (e) {
      const capped = e instanceof ApiError && e.status === 429;
      setCapText(capped && e.detail && /\s/.test(e.detail) ? e.detail : null);
      setState(capped ? "cap" : "error");
    }
  };

  const shown = msgs.length === 0 ? starters(a, t) : suggest;
  return (
    <section className="chat" aria-labelledby="chat-h">
      <h2 id="chat-h" className="v3-h chat-h">
        <span className={`orb orb-${state === "thinking" ? "think" : speaking ? "speak" : "idle"}`} aria-hidden="true">
          <span />
        </span>
        {t("askTitle")}
      </h2>
      <p className="chat-intro">{t("askIntro")}</p>
      <div className="chat-thread" aria-live="polite">
        {msgs.map((m, i) =>
          m.role === "user" ? (
            <p key={i} className="chat-you">
              <span className="sr-only">{t("askYou")}: </span>
              {m.text}
            </p>
          ) : (
            <div key={i} className={`chat-reply${m.at && Date.now() - m.at < 3000 ? " is-fresh" : ""}`}>
              <p lang={apiLang}>
                {m.at && Date.now() - m.at < 3000 ? <StreamText text={m.text} cap={1400} step={28} /> : m.text}
              </p>
              {m.capped ? (
                <p className="chat-rules">{t("askCapReached")}</p>
              ) : (
                <p className="chat-rules">{m.readBy === "rules" ? t("askFromChecker") : m.took ? t("askThought", { n: m.took }) : null}</p>
              )}
              {(m.cards ?? []).map((c, k) => {
                const j = journeyOf(c.variant);
                return (
                  <div key={k} className="chat-card" style={{ animationDelay: `${Math.min(1400, m.text.split(/\s+/).length * 28) + 120 + k * 90}ms` }}>
                    <OptionBlock o={c} apiLang={apiLang} lang={lang} onCheck={j && onUseJourney && !m.proposed ? () => onUseJourney(j) : undefined} />
                  </div>
                );
              })}
              {m.switched && (
                <p className="chat-done">
                  {t("optSwitched")}{" "}
                  {onBackToPlan && (
                    <button type="button" className="textbtn" onClick={onBackToPlan}>
                      {t("optBack")}
                    </button>
                  )}
                </p>
              )}
              {m.proposed && onUseJourney && !m.kept && !m.switched && (
                <div className="chat-switch" style={{ animationDelay: `${Math.min(1400, m.text.split(/\s+/).length * 28) + 200}ms` }}>
                  <button
                    type="button"
                    className="board"
                    onClick={() => {
                      setMsgs((xs) => xs.map((x, n) => (n === i ? { ...x, switched: true } : x)));
                      setOffer(null);
                      onUseJourney(m.proposed!);
                    }}
                  >
                    <span className="label">{t("optSwitch")}</span>
                  </button>
                  <button type="button" className="textbtn" onClick={() => setMsgs((xs) => xs.map((x, n) => (n === i ? { ...x, kept: true } : x)))}>
                    {t("optKeep")}
                  </button>
                </div>
              )}
            </div>
          ),
        )}
        {state === "thinking" && (
          <p className="chat-thinking" role="status">
            <span className="chat-dots" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
            {t("askThinking")}
            {slow && <span className="chat-still">{t("askStill")}</span>}
            <span className="chat-secs">{t("askSecs", { n: secs })}</span>
          </p>
        )}
        {state === "error" && (
          <p className="chat-error" role="alert">
            {t("askError")}
          </p>
        )}
        {state === "cap" && (
          <p className="chat-error" role="alert">
            {capText ?? t("askCap")}
          </p>
        )}
        <div ref={end} />
      </div>
      {shown.length > 0 && state !== "cap" && (
        <ul className="chat-starters" key={msgs.length}>
          {shown.map((s, k) => (
            <li key={s} style={{ animationDelay: `${(msgs.length ? Math.min(1400, (msgs[msgs.length - 1]?.text ?? "").split(/\s+/).length * 28) + 240 : 0) + k * 70}ms` }}>
              <button type="button" className="textbtn" onClick={() => ask(s)} disabled={state === "thinking"}>
                {s}
              </button>
            </li>
          ))}
        </ul>
      )}
      {state !== "cap" && (
        <form
          className="chat-form"
          onSubmit={(e) => {
            e.preventDefault();
            ask(text);
          }}
        >
          <label className="sr-only" htmlFor="chat-in">
            {t("askPlaceholder")}
          </label>
          <textarea
            id="chat-in"
            ref={input}
            className="chat-in"
            rows={1}
            maxLength={600}
            value={text}
            placeholder={t("askPlaceholder")}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              // Enter sends; Shift+Enter starts a new line.
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                ask(text);
              }
            }}
            autoComplete="off"
          />
          {text.length > 500 && (
            <span className="chat-left" aria-live="polite">
              {t("askLeft", { n: text.length })}
            </span>
          )}
          <button type="submit" className={`board chat-send${state === "thinking" ? " is-loading" : sentOk ? " is-done" : ""}`} disabled={!text.trim() && state !== "thinking"}>
            <span className="label">{t("askSend")}</span>
          </button>
        </form>
      )}
    </section>
  );
}
