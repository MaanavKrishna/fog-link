// "Ask about this trip": a conversation about the plan on screen. A text model talks; every fact, option and count
// comes from the checker (POST /v2/chat). The transcript lives in memory only and is never stored.
import { useEffect, useId, useRef, useState } from "react";
import { usePageT } from "../i18n/page";
import { v4Strings } from "../i18n/pages/v4";
import { ApiError, apiHttp } from "../api/client";
import type { Journey, JourneyAssessment, Lang } from "../v2/types";
import { risksOf } from "../v2/risk";
import { StreamText } from "../fx/motion";
import { journeyOf, type OptionCard } from "./Options";
import { formatReply } from "./replyFormat";
import { ArrowUpIcon } from "../components/Icons";
import { clockText } from "../v2/ui";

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
  // When the current question was sent, shared by the wide panel and the phone sheet.
  const startedAt = useRef(0);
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
  return { msgs, setMsgs, state, setState, suggest, setSuggest, offer, setOffer, capText, setCapText, startedAt };
}
export type ChatThread = ReturnType<typeof useChatThread>;

export function ChatPanel({ a, lang, tripIndex, onUseJourney, onBackToPlan, autoFocus, thread }: { a: JourneyAssessment; lang: Lang; tripIndex: number | null; onUseJourney?: (j: Journey) => void; onBackToPlan?: () => void; autoFocus?: boolean; thread?: ChatThread }) {
  const t = usePageT(v4Strings);
  const own = useChatThread();
  const { msgs, setMsgs, state, setState, suggest, setSuggest, offer, setOffer, capText, setCapText, startedAt: started } = thread ?? own;
  const [text, setText] = useState("");
  const inId = useId();
  // Replies can take several seconds: after five, the thinking line says it is still checking.
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (state !== "thinking") return setSlow(false);
    const id = setTimeout(() => setSlow(true), 5000);
    return () => clearTimeout(id);
  }, [state]);
  const input = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const apiLang = a.journey.lang;
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);
  useEffect(() => {
    // Bring the newest exchange into view from its question, so a long reply is read from its start.
    const el = scroller.current;
    if (!el || msgs.length === 0) return;
    const you = el.querySelectorAll<HTMLElement>(".cx-you");
    const last = you[you.length - 1];
    const top = last ? last.offsetTop - 12 : el.scrollHeight;
    el.scrollTo({ top, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [msgs, state]);

  // The thinking line counts seconds; when the reply lands it folds into "Thought for N s" (model replies) or
  // "From the checker". The orb breathes at rest, swirls while thinking and pulses while a reply streams in.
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
    if (el.value) el.style.height = `${Math.min(el.scrollHeight, 104)}px`;
  };
  useEffect(grow, [text]);

  // A turn can take up to about 10 s on a warm server and a few more on a cold start; past 15 s the line below
  // offers to send the same question again.
  const CHAT_TIMEOUT_MS = 15_000;
  const ask = async (q: string, retry = false) => {
    const question = q.trim().slice(0, 600);
    if (!question || state === "thinking") return;
    started.current = Date.now();
    const base = retry && msgs[msgs.length - 1]?.role === "user" ? msgs.slice(0, -1) : msgs;
    const next: Msg[] = [...base, { role: "user", text: question }];
    setMsgs(next);
    setText("");
    setState("thinking");
    try {
      const useFixture = process.env.NODE_ENV === "development" && new URLSearchParams(location.search).has("chatfixture");
      const body = { journey: a.journey, tripIndex, lang, messages: next.slice(-12).map((m) => ({ role: m.role, text: m.text.slice(0, 600) })), ...(offer ? { offer } : {}) };
      const res = useFixture ? await fixture(question, a) : await apiHttp<ChatResponse>("POST", "/v2/chat", body, undefined, CHAT_TIMEOUT_MS);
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
  const fresh = (m: Msg) => !!m.at && Date.now() - m.at < 3000;
  const mine = new Set(a.journey.legs.flatMap((l) => ("number" in l && l.number ? [l.number] : [])));
  const lastReply = msgs.map((m, k) => (m.role === "assistant" ? k : -1)).filter((k) => k >= 0).pop() ?? -1;
  const keep = (i: number) => setMsgs((xs) => xs.map((x, n) => (n === i ? { ...x, kept: true } : x)));
  return (
    <section className="cx flex h-full min-h-0 flex-col" aria-labelledby="chat-h">
      <header className="shrink-0 px-5 pt-5 pb-3">
        <h2 id="chat-h" className="flex items-center gap-3 font-display text-[17px] font-semibold tracking-[-0.01em] text-ink">
          <span className={`orb orb-${state === "thinking" ? "think" : speaking ? "speak" : "idle"}`} aria-hidden="true">
            <span />
          </span>
          {t("askTitle")}
        </h2>
        {msgs.length === 0 && <p className="mt-1.5 pl-[34px] text-[13px] leading-snug text-muted">{t("askIntro")}</p>}
      </header>

      <div
        ref={scroller}
        className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-4 [mask-image:linear-gradient(to_bottom,transparent,#000_18px,#000_calc(100%-22px),transparent)]"
        aria-live="polite"
      >
        {msgs.length === 0 && (
          <div>
            <p className="mb-2 text-[13px] font-medium text-muted">{t("askTry")}</p>
            <ul className="grid gap-1">
              {shown.map((q) => (
                <li key={q}>
                  <button
                    type="button"
                    onClick={() => ask(q)}
                    className="cx-row group relative w-full rounded-control px-3 py-2.5 text-left text-[15px] leading-snug text-ink transition-colors duration-slow ease-dusk hover:bg-paper-2 hover:duration-quick"
                  >
                    <span className="absolute inset-y-2 left-0 w-0.5 origin-top scale-y-0 rounded-full bg-ink transition-transform duration-slow ease-dusk group-hover:scale-y-100" aria-hidden="true" />
                    {q}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="grid gap-5">
          {msgs.map((m, i) =>
            m.role === "user" ? (
              <p key={i} className="cx-you ml-auto w-fit justify-self-end max-w-[85%] rounded-[18px] rounded-br-[10px] bg-ink/[0.07] px-3.5 py-2 text-[15px] leading-normal text-ink">
                <span className="sr-only">{t("askYou")}: </span>
                {m.text}
              </p>
            ) : (
              <div key={i} className={`cx-reply grid grid-cols-[14px_minmax(0,1fr)] gap-x-2.5${fresh(m) ? " is-fresh" : ""}`}>
                <span className="mt-[7px] size-2.5 rounded-full bg-wait shadow-[0_0_0_1px_var(--color-ink)]" aria-hidden="true" />
                <div className="min-w-0 text-[15px] leading-[1.55] text-ink" lang={apiLang}>
                  <ReplyBody text={m.text} animate={fresh(m)} mine={mine} yours={t("askYours")} />
                  <p className="mt-2 text-[12.5px] text-muted">{m.capped ? t("askCapReached") : m.readBy === "rules" ? t("askFromChecker") : m.took ? t("askThought", { n: m.took }) : null}</p>
                  {(m.cards ?? []).map((c, k) => (
                    <ChatCard
                      key={k}
                      c={c}
                      lang={lang}
                      apiLang={apiLang}
                      delay={fresh(m) ? Math.min(1400, m.text.split(/\s+/).length * 28) + 120 + k * 90 : 0}
                      actions={i === lastReply && !!offer && !m.kept && !m.proposed && k === 0}
                      onCheck={() => {
                        const j = journeyOf(c.variant);
                        if (j && onUseJourney) onUseJourney(j);
                        else ask(t("askYes"));
                      }}
                      onKeep={() => keep(i)}
                    />
                  ))}
                  {m.switched && (
                    <p className="cx-done mt-3 flex flex-wrap items-center gap-2 text-[14px] font-semibold text-ink">
                      <span className="size-2 rounded-full bg-calm" aria-hidden="true" />
                      {t("optSwitched")}{" "}
                      {onBackToPlan && (
                        <button type="button" onClick={onBackToPlan} className="font-semibold underline decoration-rule decoration-1 underline-offset-4 transition-colors duration-slow hover:decoration-ink hover:decoration-2">
                          {t("optBack")}
                        </button>
                      )}
                    </p>
                  )}
                  {m.proposed && onUseJourney && !m.kept && !m.switched && (
                    <div className="cx-switch mt-3 flex flex-wrap items-center gap-3" style={{ animationDelay: `${fresh(m) ? Math.min(1400, m.text.split(/\s+/).length * 28) + 200 : 0}ms` }}>
                      <button
                        type="button"
                        className="cx-primary rounded-control bg-ink px-4 py-2.5 text-[14px] font-semibold text-paper-2 transition-transform duration-slow ease-dusk active:scale-[0.97]"
                        onClick={() => {
                          setMsgs((xs) => xs.map((x, n) => (n === i ? { ...x, switched: true } : x)));
                          setOffer(null);
                          onUseJourney(m.proposed!);
                        }}
                      >
                        {t("optSwitch")}
                      </button>
                      <button type="button" onClick={() => keep(i)} className="text-[14px] font-semibold text-ink underline decoration-rule underline-offset-4 hover:decoration-ink">
                        {t("optKeep")}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            ),
          )}
          {state === "thinking" && (
            <p className="chat-thinking flex flex-wrap items-center gap-x-2 gap-y-1 text-[14px] [&>span]:whitespace-nowrap" role="status">
              <span className="chat-dots" aria-hidden="true">
                <span />
                <span />
                <span />
              </span>
              {t("askThinking")}
              {slow && <span>{t("askStill")}</span>}
              <span className="tabular-nums">{t("askSecs", { n: secs })}</span>
            </p>
          )}
          {state === "error" && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-control border border-rule bg-paper-2 px-3 py-2 text-[14px] text-ink" role="alert">
              <span>{t("askError")}</span>
              {msgs[msgs.length - 1]?.role === "user" && (
                <button type="button" onClick={() => ask(msgs[msgs.length - 1].text, true)} className="cx-retry font-semibold underline decoration-rule underline-offset-4 hover:decoration-ink">
                  {t("askRetry")}
                </button>
              )}
            </div>
          )}
          {state === "cap" && (
            <p className="rounded-control border border-rule bg-paper-2 px-3 py-2 text-[14px] text-ink" role="alert">
              {capText ?? t("askCap")}
            </p>
          )}
        </div>
      </div>

      <footer className="shrink-0 border-t border-rule px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))]">
        {msgs.length > 0 && shown.length > 0 && state !== "cap" && (
          <ul className="-mx-1 mb-2.5 flex gap-1.5 overflow-x-auto px-1 pb-0.5 [scrollbar-width:none] lg:flex-wrap" key={msgs.length}>
            {shown.map((q, k) => (
              <li key={q} className="cx-chip shrink-0" style={{ animationDelay: `${k * 70}ms` }}>
                <button
                  type="button"
                  onClick={() => ask(q)}
                  disabled={state === "thinking"}
                  className="whitespace-nowrap rounded-full border border-rule bg-paper-2/70 px-3 py-1.5 text-[13px] text-ink transition-colors duration-slow ease-dusk hover:border-ink hover:bg-paper-2 hover:duration-quick disabled:opacity-50 lg:whitespace-normal lg:text-left"
                >
                  {q}
                </button>
              </li>
            ))}
          </ul>
        )}
        {state !== "cap" && (
          <form
            className="cx-field relative flex items-end rounded-[18px] border border-rule bg-paper-2 transition-[border-color,box-shadow] duration-slow ease-dusk focus-within:border-ink focus-within:shadow-[0_0_0_3px_var(--color-paper-2),0_0_0_4px_var(--color-ink)]"
            onSubmit={(e) => {
              e.preventDefault();
              ask(text);
            }}
          >
            <label className="sr-only" htmlFor={inId}>
              {t("askPlaceholder")}
            </label>
            <textarea
              id={inId}
              data-chat-in=""
              ref={input}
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
              className="cx-in block max-h-[104px] min-h-[46px] w-full flex-1 resize-none bg-transparent py-3 pr-2 pl-4 text-[15px] leading-[1.45] text-ink outline-none placeholder:text-muted"
            />
            <button
              type="submit"
              aria-label={t("askSend")}
              disabled={!text.trim() && state !== "thinking"}
              className={`cx-send relative m-1.5 grid size-9 shrink-0 place-items-center rounded-full bg-ink text-paper-2 transition-[opacity,transform] duration-slow ease-dusk active:scale-[0.92] disabled:bg-ink/20 disabled:text-paper-2${state === "thinking" ? " is-loading" : sentOk ? " is-done" : ""}`}
            >
              <ArrowUpIcon />
            </button>
          </form>
        )}
        {text.length > 500 && (
          <p className="mt-1 text-right text-[12px] text-muted tabular-nums" aria-live="polite">
            {t("askLeft", { n: text.length })}
          </p>
        )}
      </footer>
    </section>
  );
}

/** A reply given its shape: paragraphs, a list of trains as rows (the traveller's own marked), a source under its
 *  paragraph, and a closing question on its own line. The words are the reply's own, in order. */
function ReplyBody({ text, animate, mine, yours }: { text: string; animate: boolean; mine: Set<string>; yours: string }) {
  const blocks = formatReply(text);
  const say = (s: string) => (animate ? <StreamText text={s} cap={900} step={24} /> : s);
  return (
    <div className="grid gap-2.5">
      {blocks.map((b, k) =>
        b.kind === "q" ? (
          <p key={k} className="font-semibold">
            {say(b.text)}
          </p>
        ) : b.kind === "list" ? (
          <div key={k}>
            {b.lead && <p>{say(b.lead)}</p>}
            <ul className="my-1.5 divide-y divide-rule rounded-control border border-rule bg-paper-2/60">
              {b.rows.map((r) => (
                <li key={r.number + r.time} className="flex items-baseline gap-2 px-3 py-1.5 text-[14px]">
                  <span className="font-semibold tabular-nums">{r.number}</span>
                  {mine.has(r.number) && <span className="rounded-full bg-ink px-1.5 py-px text-[11px] font-semibold text-paper-2">{yours}</span>}
                  <span className="ml-auto text-muted">{r.join}</span>
                  <span className="font-medium tabular-nums">{r.time}</span>
                </li>
              ))}
            </ul>
            {b.tail && <p>{say(b.tail)}</p>}
            {b.source && <p className="mt-1 text-[12px] leading-snug text-muted">{b.source}</p>}
          </div>
        ) : (
          <div key={k}>
            <p>{say(b.text)}</p>
            {b.source && <p className="mt-1 text-[12px] leading-snug text-muted">{b.source}</p>}
          </div>
        ),
      )}
    </div>
  );
}

/** An option the checker found, as a small card: what it is, what gets better and worse, the note, and the actions. */
function ChatCard({ c, lang, apiLang, delay, actions, onCheck, onKeep }: { c: OptionCard; lang: Lang; apiLang: Lang; delay: number; actions: boolean; onCheck: () => void; onKeep: () => void }) {
  const t = usePageT(v4Strings);
  const side = (x: string) => {
    const k = `side_${x}` as keyof typeof v4Strings.en;
    return k in v4Strings.en ? t(k) : x;
  };
  return (
    <article className="cx-card mt-3 rounded-control border border-rule bg-paper-2/80 p-3.5" style={{ animationDelay: `${delay}ms` }}>
      {c.title && (
        <h3 className="font-display text-[15px] font-semibold text-ink" lang={apiLang}>
          {c.title}
        </h3>
      )}
      {(c.legs ?? []).map((l, k) => (
        <p key={k} className="mt-1 flex flex-wrap items-baseline gap-x-2 text-[13px] text-muted">
          <span className="font-semibold text-ink tabular-nums">{l.number}</span>
          <span>
            {l.from} – {l.to}
          </span>
          {l.depart && (
            <span className="tabular-nums">
              {clockText(l.depart, lang)}
              {l.arrive ? ` – ${clockText(l.arrive, lang)}` : ""}
            </span>
          )}
        </p>
      ))}
      {(c.better?.length || c.worse?.length) && (
        <dl className="mt-2.5 grid gap-1 text-[13.5px]">
          {c.better && c.better.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="size-2 rounded-full bg-calm" aria-hidden="true" />
              <dt className="w-14 text-muted">{t("optBetter")}</dt>
              <dd className="font-medium text-ink">{c.better.map(side).join(", ")}</dd>
            </div>
          )}
          {c.worse && c.worse.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="size-2 rotate-45 bg-[var(--signal-wait-mark)] shadow-[0_0_0_1px_var(--color-ink)]" aria-hidden="true" />
              <dt className="w-14 text-muted">{t("optWorse")}</dt>
              <dd className="font-medium text-ink">{c.worse.map(side).join(", ")}</dd>
            </div>
          )}
        </dl>
      )}
      <p className="mt-2 text-[12.5px] text-muted">{c.note ?? t("optSeats")}</p>
      {actions && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button type="button" onClick={onCheck} className="rounded-control bg-ink px-3.5 py-2 text-[14px] font-semibold text-paper-2 transition-transform duration-slow ease-dusk active:scale-[0.97]">
            {t("optCheckTrip")}
          </button>
          <button type="button" onClick={onKeep} className="text-[14px] font-semibold text-ink underline decoration-rule underline-offset-4 hover:decoration-ink">
            {t("optKeep")}
          </button>
        </div>
      )}
    </article>
  );
}
