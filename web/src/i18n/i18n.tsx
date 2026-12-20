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

const HI_PLACES: Record<string, string> = {
  Delhi: "दिल्ली",
  "New Delhi": "नई दिल्ली",
  "Old Delhi": "पुरानी दिल्ली",
  "Hazrat Nizamuddin": "हज़रत निज़ामुद्दीन",
  "Anand Vihar": "आनंद विहार",
  Lucknow: "लखनऊ",
  "Lucknow Jn": "लखनऊ जं.",
  Bengaluru: "बेंगलुरु",
  Amritsar: "अमृतसर",
  Jaipur: "जयपुर",
  Varanasi: "वाराणसी",
  Patna: "पटना",
  Gorakhpur: "गोरखपुर",
  Mumbai: "मुंबई",
  Kolkata: "कोलकाता",
  Kanpur: "कानपुर",
  "Kanpur Central": "कानपुर सेंट्रल",
  Etawah: "इटावा",
  Aligarh: "अलीगढ़",
  Agra: "आगरा",
  Hyderabad: "हैदराबाद",
  Chennai: "चेन्नई",
  "Delhi airport": "दिल्ली एयरपोर्ट",
  "Bengaluru airport": "बेंगलुरु एयरपोर्ट",
  Gaya: "गया",
  Bhubaneswar: "भुवनेश्वर",
  Ranchi: "राँची",
  Moradabad: "मुरादाबाद",
  Rampur: "रामपुर",
  Bareilly: "बरेली",
  Hardoi: "हरदोई",
  Shahjahanpur: "शाहजहाँपुर",
  Alamnagar: "आलमनगर",
  "Lucknow Charbagh": "लखनऊ चारबाग",
  Chandigarh: "चंडीगढ़",
  Srinagar: "श्रीनगर",
  Guwahati: "गुवाहाटी",
};

/** Hindi names learned from the API's station search, so a chosen station shows in Hindi too. */
export function rememberHi(name: string, nameHi: string) {
  if (name && nameHi && !Object.hasOwn(HI_PLACES, name)) HI_PLACES[name] = nameHi;
}

/** Place name in the active language when a Hindi name is known; otherwise as given. */
export function place(name: string | undefined, lang: Lang): string {
  if (!name) return "";
  if (lang !== "hi") return name;
  if (Object.hasOwn(HI_PLACES, name)) return HI_PLACES[name];
  // "Bareilly (NR)": the railway zone in brackets stays as written.
  const z = /^(.+?)\s+(\([A-Z]{1,4}\))$/.exec(name);
  if (z) return `${place(z[1], lang)} ${z[2]}`;
  // "Moradabad Junction": the town's Hindi name with the station word after it.
  const m = /^(.+?)\s+(Junction|Jn\.?|Central|Cantt\.?|City)$/.exec(name);
  if (m && Object.hasOwn(HI_PLACES, m[1])) return `${HI_PLACES[m[1]]} ${HI_SUFFIX[m[2].replace(".", "")]}`;
  return name;
}

const HI_SUFFIX: Record<string, string> = { Junction: "जंक्शन", Jn: "जं.", Central: "सेंट्रल", Cantt: "कैंट", City: "सिटी" };
