import { createContext, useContext } from "react";
import type { Lang } from "../api/types";
import { en, hi, interpolate, type StringKey } from "./strings";

export type T = (key: StringKey, vars?: Record<string, string | number>) => string;

interface I18n {
  lang: Lang;
  t: T;
  setLang: (l: Lang) => void;
}

export function makeT(lang: Lang): T {
  const dict = lang === "hi" ? hi : en;
  return (key, vars) => interpolate(dict[key] ?? en[key] ?? key, vars);
}

export const I18nContext = createContext<I18n>({ lang: "en", t: makeT("en"), setLang: () => {} });

export function useI18n() {
  return useContext(I18nContext);
}

/** Day label for a timeline day change, in the active language, IST. */
export function dayLabel(t: number, lang: Lang): string {
  return new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "Asia/Kolkata",
  }).format(new Date(t));
}

export function dateLabel(iso: string, lang: Lang): string {
  const d = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(`${iso}T12:00:00+05:30`) : new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(d);
}
