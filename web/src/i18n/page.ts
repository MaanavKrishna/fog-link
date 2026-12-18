import type { Lang } from "../api/types";
import { interpolate } from "./strings";
import { useI18n } from "./i18n";

/**
 * Strings for one page live next to it (src/i18n/pages/<page>.ts) as { en, hi }, Hindi written as people speak it.
 * usePageT returns a translator for that dictionary in the active language.
 */
export function usePageT<T extends Record<string, string>>(dict: { en: T; hi: { [K in keyof T]: string } }) {
  const { lang } = useI18n();
  return pageT(dict, lang);
}

export function pageT<T extends Record<string, string>>(dict: { en: T; hi: { [K in keyof T]: string } }, lang: Lang) {
  const d = lang === "hi" ? dict.hi : dict.en;
  return (key: keyof T, vars?: Record<string, string | number>) => interpolate(String(d[key] ?? dict.en[key] ?? key), vars);
}
