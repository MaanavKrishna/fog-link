// Pieces of the answer shared by the board pages: the spoken answer, a move's title, and a change's title.
import { useRef, useState } from "react";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import type { Handover, JourneyLeg, Lang, Move } from "./types";
import { handoverKind } from "./journey";
import { clockText, placeLabel, placeName } from "./ui";

type T = ReturnType<typeof usePageT<typeof v2Strings.en>>;

export function handoverTitle(h: Handover, legs: JourneyLeg[], t: T, lang: Lang): string {
  const k = handoverKind(h, legs);
  if (k.kind === "reach") return t("reachBy", { place: placeLabel(k.place, legs, lang), time: clockText(k.by, lang) });
  const from = legs.find((l) => l.id === h.fromLegId);
  const to = legs.find((l) => l.id === h.toLegId);
  // Flight to flight at the same airport: "Change at Bengaluru airport".
  if (from?.kind === "flight" && to?.kind === "flight" && from.to === to.from) return t("handoverAirport", { place: placeName(to, "from", lang) });
  return t("handover", { place: handoverPlace(h, legs, lang) });
}

function handoverPlace(h: Handover, legs: JourneyLeg[], lang: Lang): string {
  const from = legs.find((l) => l.id === h.fromLegId);
  const to = legs.find((l) => l.id === h.toLegId);
  if (to && (to.kind === "train" || to.kind === "flight")) return placeName(to, "from", lang);
  if (to?.kind === "appointment") return placeLabel(to.place, legs, lang);
  return from && (from.kind === "train" || from.kind === "flight") ? placeName(from, "to", lang) : "";
}

export function Speak({ url, lang }: { url: string | null; lang: Lang }) {
  const t = usePageT(v2Strings);
  const ref = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  if (!url)
    return (
      <p className="speak speak-off">
        <SpeakerIcon />
        <span>{t("hearOff")}</span>
      </p>
    );
  return (
    <>
      <button
        type="button"
        className="speak"
        aria-pressed={playing}
        onClick={() => {
          const el = ref.current;
          if (!el) return;
          setFailed(false);
          if (el.paused) el.play().catch(() => setPlaying(false));
          else el.pause();
        }}
      >
        {playing ? <PauseIcon /> : <PlayIcon />}
        <span>{t("hear")}</span>
      </button>
      <audio ref={ref} src={url} preload="none" lang={lang} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} onError={() => {
        setPlaying(false);
        setFailed(true);
      }} />
      {failed && (
        <p className="speak-fail" role="alert">
          {t("hearFailed")}
        </p>
      )}
    </>
  );
}

export function moveTitle(m: Move, t: T, lang: Lang): string {
  const k = `mk_${m.kind}` as keyof typeof v2Strings.en;
  if (m.kind === "wait-at-home") return t(k, { time: m.until ? clockText(m.until, lang) : "" });
  if (m.kind === "leave-by") return t(k, { time: m.deadline ? clockText(m.deadline, lang) : "" });
  if (m.kind === "take-alternative-train") return t(k, { number: m.alternative?.number ?? "", time: m.alternative?.depart ? clockText(m.alternative.depart.likely, lang) : "" });
  if (m.kind === "cancel-and-refund") return t(k, { time: m.deadline ? clockText(m.deadline, lang) : "" });
  return t(k);
}

const ic = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
const PlayIcon = () => (
  <svg {...ic}>
    <path d="M8 5.5v13l10-6.5z" fill="currentColor" />
  </svg>
);
const PauseIcon = () => (
  <svg {...ic}>
    <path d="M8 5v14M16 5v14" strokeWidth="3" />
  </svg>
);
const SpeakerIcon = () => (
  <svg {...ic}>
    <path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" />
    <path d="M15.5 9a4 4 0 0 1 0 6" />
  </svg>
);
