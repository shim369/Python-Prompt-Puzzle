import { JoinForm } from "@/components/JoinForm";
import { PuzzleList } from "@/components/PuzzleList";
import { join } from "@/lib/actions";
import { gameApi } from "@/lib/api";
import { currentPlayer, resolveLang, sessionToken } from "@/lib/server";
import type { PuzzleSummary } from "@/lib/types";

export default async function Home({ params }: { params: Promise<{ lang: string }> }) {
  const { lang, t } = await resolveLang(params);
  const player = await currentPlayer();
  let puzzles: PuzzleSummary[] | null;
  try {
    puzzles = await gameApi.puzzles(lang, await sessionToken());
  } catch {
    puzzles = null;
  }

  return (
    <div className="space-y-10">
      <section className="space-y-3">
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">{t.home.heading}</h1>
        <p className="max-w-2xl text-stone-700 dark:text-stone-300">{t.home.lead}</p>
      </section>
      {!player && <JoinForm t={t} action={join} returnTo={`/${lang}`} />}
      <section aria-labelledby="puzzles-heading" className="space-y-4">
        <h2 id="puzzles-heading" className="text-xl font-semibold">
          {t.home.puzzles}
        </h2>
        {puzzles === null ? (
          <p role="alert">{t.home.unavailable}</p>
        ) : (
          <PuzzleList t={t} lang={lang} puzzles={puzzles} />
        )}
      </section>
    </div>
  );
}
