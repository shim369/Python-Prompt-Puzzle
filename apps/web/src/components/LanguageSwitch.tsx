"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { LANGS, LANG_NAMES, switchLang, type Lang } from "@/lib/i18n";

export function LanguageSwitch({ current, label }: { current: Lang; label: string }) {
  const pathname = usePathname();
  return (
    <nav aria-label={label} className="flex gap-1 text-sm">
      {LANGS.map((lang) =>
        lang === current ? (
          <span
            key={lang}
            aria-current="true"
            className="rounded-md bg-stone-900 px-2 py-1 text-white dark:bg-stone-100 dark:text-stone-900"
          >
            {LANG_NAMES[lang]}
          </span>
        ) : (
          <Link
            key={lang}
            href={switchLang(pathname, lang)}
            hrefLang={lang}
            lang={lang}
            className="rounded-md px-2 py-1 text-stone-600 hover:bg-stone-200 dark:text-stone-300 dark:hover:bg-stone-800"
          >
            {LANG_NAMES[lang]}
          </Link>
        ),
      )}
    </nav>
  );
}
