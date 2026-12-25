import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { Difficulty } from "@/components/Difficulty";
import { JoinForm } from "@/components/JoinForm";
import { PromptEditor } from "@/components/PromptEditor";
import { RankingTable } from "@/components/RankingTable";
import { join, submit } from "@/lib/actions";
import { ApiError, gameApi } from "@/lib/api";
import { getDictionary, isLang, type Lang } from "@/lib/i18n";
import { currentPlayer, resolveLang } from "@/lib/server";
import type { PuzzleDetail } from "@/lib/types";

type Params = Promise<{ lang: string; slug: string }>;

async function loadPuzzle(slug: string, lang: Lang): Promise<PuzzleDetail> {
  try {
    return await gameApi.puzzle(slug, lang);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 400)) notFound();
    throw error;
  }
}

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const { lang, slug } = await params;
  if (!isLang(lang)) return {};
  try {
    return { title: (await gameApi.puzzle(slug, lang)).title };
  } catch {
    return { title: getDictionary(lang).nav.puzzles };
  }
}

export default async function PuzzlePage({ params }: { params: Params }) {
  const { lang, t } = await resolveLang(params);
  const { slug } = await params;
  const [puzzle, ranking, player] = await Promise.all([
    loadPuzzle(slug, lang),
    gameApi.ranking(slug).catch(() => []),
    currentPlayer(),
  ]);

  return (
    <div className="space-y-8">
      <Link href={`/${lang}`} className="text-sm text-stone-600 hover:underline dark:text-stone-300">
        ← {t.puzzle.back}
      </Link>
      <section className="space-y-3">
        <h1 className="text-3xl font-bold tracking-tight">{puzzle.title}</h1>
        <p className="flex flex-wrap items-center gap-4 text-sm text-stone-600 dark:text-stone-300">
          <span className="flex items-center gap-2">
            {t.puzzle.difficulty} <Difficulty level={puzzle.difficulty} label={t.puzzle.difficulty} />
          </span>
          <span>
            {t.puzzle.scoring}: {t.scoring[puzzle.scoring]}
          </span>
          {puzzle.llm_judged && <span>{t.puzzle.llmJudged}</span>}
        </p>
        <p className="max-w-2xl">{puzzle.description}</p>
      </section>
      <div className="grid gap-4 md:grid-cols-2">
        <section aria-labelledby="input-heading" className="space-y-2">
          <h2 id="input-heading" className="font-semibold">
            {t.puzzle.input}
          </h2>
          <pre className="whitespace-pre-wrap break-words rounded-lg bg-stone-200/70 p-3 font-mono text-sm dark:bg-stone-800">
            {puzzle.input}
          </pre>
          <p className="text-xs text-stone-500">{t.puzzle.inputNote}</p>
        </section>
        <section aria-labelledby="expected-heading" className="space-y-2">
          <h2 id="expected-heading" className="font-semibold">
            {t.puzzle.expected}
          </h2>
          <p className="rounded-lg bg-stone-200/70 p-3 text-sm dark:bg-stone-800">{puzzle.output_format}</p>
        </section>
      </div>
      {player ? (
        <PromptEditor t={t} lang={lang} slug={puzzle.slug} action={submit} />
      ) : (
        <JoinForm t={t} action={join} returnTo={`/${lang}/puzzles/${puzzle.slug}`} />
      )}
      <RankingTable t={t} lang={lang} entries={ranking} />
    </div>
  );
}
