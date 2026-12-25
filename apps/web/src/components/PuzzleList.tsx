import Link from "next/link";

import { format, type Dictionary, type Lang } from "@/lib/i18n";
import type { PuzzleSummary } from "@/lib/types";

import { Difficulty } from "./Difficulty";

export function PuzzleList({
  t,
  lang,
  puzzles,
}: {
  t: Dictionary;
  lang: Lang;
  puzzles: PuzzleSummary[];
}) {
  if (puzzles.length === 0) return <p>{t.home.empty}</p>;
  return (
    <ul className="grid gap-3 sm:grid-cols-2">
      {puzzles.map((puzzle) => (
        <li key={puzzle.slug}>
          <Link
            href={`/${lang}/puzzles/${puzzle.slug}`}
            className="flex h-full flex-col gap-2 rounded-xl border border-stone-200 bg-white p-4 shadow-sm transition hover:border-amber-400 hover:shadow dark:border-stone-800 dark:bg-stone-900"
          >
            <span className="font-semibold">{puzzle.title}</span>
            <span className="flex flex-wrap items-center gap-3 text-xs text-stone-600 dark:text-stone-300">
              <Difficulty level={puzzle.difficulty} label={t.puzzle.difficulty} />
              <span>{t.scoring[puzzle.scoring]}</span>
              {puzzle.llm_judged && <span>{t.puzzle.llmJudged}</span>}
            </span>
            <span className="mt-auto text-sm">
              {puzzle.my_best_tokens === null ? (
                <span className="text-stone-500">{t.puzzle.notCleared}</span>
              ) : (
                <span className="font-medium text-emerald-700 dark:text-emerald-400">
                  {format(t.puzzle.yourBest, { tokens: puzzle.my_best_tokens })}
                </span>
              )}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
