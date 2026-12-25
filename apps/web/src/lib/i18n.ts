import { en, type Dictionary } from "./messages/en";
import { ja } from "./messages/ja";

export const LANGS = ["en", "ja"] as const;
export type Lang = (typeof LANGS)[number];
export const DEFAULT_LANG: Lang = "en";
export const LANG_NAMES: Record<Lang, string> = { en: "English", ja: "日本語" };

const dictionaries: Record<Lang, Dictionary> = { en, ja };

export type { Dictionary };

export function isLang(value: string): value is Lang {
  return (LANGS as readonly string[]).includes(value);
}

export function getDictionary(lang: Lang): Dictionary {
  return dictionaries[lang];
}

/** Fill "{name}" placeholders. Unknown placeholders are left as they are. */
export function format(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in values ? String(values[key]) : match,
  );
}

/** The best supported language for an Accept-Language header. */
export function pickLang(acceptLanguage: string | null): Lang {
  if (!acceptLanguage) return DEFAULT_LANG;
  const ranked = acceptLanguage
    .split(",")
    .slice(0, 20)
    .map((part, index) => {
      const [tag = "", ...params] = part.trim().split(";");
      const q = params.map((p) => p.trim()).find((p) => p.startsWith("q="));
      const weight = q ? Number(q.slice(2)) : 1;
      return { tag: tag.toLowerCase(), weight: Number.isFinite(weight) ? weight : 0, index };
    })
    .filter((entry) => entry.weight > 0)
    .sort((a, b) => b.weight - a.weight || a.index - b.index);
  for (const { tag } of ranked) {
    const base = tag.split("-")[0] ?? "";
    if (isLang(base)) return base;
  }
  return DEFAULT_LANG;
}

/** The same path in another language: "/en/puzzles/x" becomes "/ja/puzzles/x". */
export function switchLang(pathname: string, lang: Lang): string {
  const [, first = "", ...rest] = pathname.split("/");
  const tail = isLang(first) ? rest : [first, ...rest].filter(Boolean);
  return `/${[lang, ...tail].join("/")}`.replace(/\/$/, "") || `/${lang}`;
}
