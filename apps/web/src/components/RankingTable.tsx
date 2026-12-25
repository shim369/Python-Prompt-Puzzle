import type { Dictionary, Lang } from "@/lib/i18n";
import type { RankingEntry } from "@/lib/types";

export function RankingTable({
  t,
  lang,
  entries,
}: {
  t: Dictionary;
  lang: Lang;
  entries: RankingEntry[];
}) {
  const dates = new Intl.DateTimeFormat(lang === "ja" ? "ja-JP" : "en-US", {
    dateStyle: "medium",
    timeZone: "UTC",
  });
  return (
    <section aria-labelledby="ranking-heading" className="space-y-2">
      <h2 id="ranking-heading" className="text-lg font-semibold">
        {t.ranking.heading}
      </h2>
      {entries.length === 0 ? (
        <p className="text-stone-600 dark:text-stone-300">{t.ranking.empty}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-stone-300 dark:border-stone-700">
              <tr>
                <th scope="col" className="py-2 pr-3">{t.ranking.rank}</th>
                <th scope="col" className="py-2 pr-3">{t.ranking.player}</th>
                <th scope="col" className="py-2 pr-3 text-right">{t.ranking.tokens}</th>
                <th scope="col" className="py-2 pr-3 text-right">{t.ranking.attempts}</th>
                <th scope="col" className="py-2 pr-3">{t.ranking.model}</th>
                <th scope="col" className="py-2">{t.ranking.date}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.rank} className="border-b border-stone-200 dark:border-stone-800">
                  <td className="py-2 pr-3 font-semibold">{entry.rank}</td>
                  <td className="py-2 pr-3">{entry.nickname}</td>
                  <td className="py-2 pr-3 text-right font-mono">{entry.tokens}</td>
                  <td className="py-2 pr-3 text-right">{entry.attempts}</td>
                  <td className="py-2 pr-3 text-stone-600 dark:text-stone-300">{entry.model ?? "–"}</td>
                  <td className="py-2">
                    <time dateTime={entry.achieved_at}>{dates.format(new Date(entry.achieved_at))}</time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-stone-500">{t.ranking.note}</p>
    </section>
  );
}
