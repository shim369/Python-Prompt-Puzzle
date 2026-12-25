import { describe, expect, it } from "vitest";

import { format, getDictionary, isLang, pickLang, switchLang } from "./i18n";

function keys(value: unknown, prefix = ""): string[] {
  if (typeof value !== "object" || value === null) return [prefix];
  return Object.entries(value).flatMap(([key, child]) =>
    keys(child, prefix ? `${prefix}.${key}` : key),
  );
}

describe("dictionaries", () => {
  it("have the same keys and no empty text", () => {
    const en = getDictionary("en");
    const ja = getDictionary("ja");
    expect(keys(ja).sort()).toEqual(keys(en).sort());
    for (const dictionary of [en, ja]) {
      for (const key of keys(dictionary)) {
        const text = key.split(".").reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], dictionary);
        expect(typeof text === "string" && text.trim().length > 0, key).toBe(true);
      }
    }
  });

  it("use the same placeholders in both languages", () => {
    const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    const en = getDictionary("en");
    const ja = getDictionary("ja");
    for (const key of keys(en)) {
      const lookup = (d: unknown) =>
        key.split(".").reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], d) as string;
      expect(placeholders(lookup(ja)), key).toEqual(placeholders(lookup(en)));
    }
  });
});

describe("pickLang", () => {
  it.each([
    [null, "en"],
    ["", "en"],
    ["ja", "ja"],
    ["ja-JP,ja;q=0.9,en;q=0.8", "ja"],
    ["en-US,en;q=0.9,ja;q=0.8", "en"],
    ["fr-FR,ja;q=0.5", "ja"],
    ["fr, de", "en"],
    ["en;q=0.1, ja;q=0.9", "ja"],
    ["ja;q=0, en", "en"],
    ["ja;q=abc", "en"],
  ])("%s → %s", (header, expected) => {
    expect(pickLang(header)).toBe(expected);
  });
});

describe("switchLang", () => {
  it.each([
    ["/en", "ja", "/ja"],
    ["/en/puzzles/uppercase", "ja", "/ja/puzzles/uppercase"],
    ["/ja/about", "en", "/en/about"],
    ["/", "ja", "/ja"],
    ["/puzzles", "en", "/en/puzzles"],
  ] as const)("%s in %s is %s", (path, lang, expected) => {
    expect(switchLang(path, lang)).toBe(expected);
  });
});

describe("format", () => {
  it("fills known placeholders and keeps unknown ones", () => {
    expect(format("{a} and {b}", { a: 1 })).toBe("1 and {b}");
  });
});

it("knows its languages", () => {
  expect(isLang("ja")).toBe(true);
  expect(isLang("fr")).toBe(false);
});
