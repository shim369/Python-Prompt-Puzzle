import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import type { ReactNode } from "react";

import { LanguageSwitch } from "@/components/LanguageSwitch";
import { LANGS, format, getDictionary, isLang } from "@/lib/i18n";
import { currentPlayer, resolveLang } from "@/lib/server";

import "../globals.css";

type Params = Promise<{ lang: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const { lang } = await params;
  const t = getDictionary(isLang(lang) ? lang : "en");
  return {
    title: { default: t.meta.title, template: `%s | ${t.meta.title}` },
    description: t.meta.description,
    alternates: { languages: Object.fromEntries(LANGS.map((l) => [l, `/${l}`])) },
  };
}

export default async function LangLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Params;
}) {
  // Every page renders per request, so each response gets its own CSP nonce.
  await connection();
  const { lang, t } = await resolveLang(params);
  const player = await currentPlayer();

  return (
    <html lang={lang}>
      <body className="flex min-h-screen flex-col">
        <header className="border-b border-stone-200 bg-white/80 dark:border-stone-800 dark:bg-stone-900/80">
          <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3">
            <Link href={`/${lang}`} className="text-lg font-bold tracking-tight">
              {t.meta.title}
            </Link>
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <Link href={`/${lang}`} className="hover:underline">
                {t.nav.puzzles}
              </Link>
              <Link href={`/${lang}/about`} className="hover:underline">
                {t.nav.about}
              </Link>
              {player && (
                <span data-testid="player" className="text-stone-600 dark:text-stone-300">
                  {format(t.nav.playingAs, { nickname: player.nickname })}
                </span>
              )}
              <LanguageSwitch current={lang} label={t.nav.language} />
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-8">{children}</main>
        <footer className="border-t border-stone-200 px-4 py-4 text-center text-xs text-stone-500 dark:border-stone-800">
          {t.footer.note}
        </footer>
      </body>
    </html>
  );
}
