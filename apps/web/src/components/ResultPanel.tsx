import { format, type Dictionary } from "@/lib/i18n";
import type { SubmissionResult } from "@/lib/types";

import { reasonMessage } from "./messages";

const STYLES: Record<SubmissionResult["status"], string> = {
  passed: "border-emerald-500 bg-emerald-50 dark:bg-emerald-950/40",
  failed: "border-rose-400 bg-rose-50 dark:bg-rose-950/40",
  disqualified: "border-rose-600 bg-rose-50 dark:bg-rose-950/40",
  demo: "border-sky-400 bg-sky-50 dark:bg-sky-950/40",
};

export function ResultPanel({ t, result }: { t: Dictionary; result: SubmissionResult }) {
  return (
    <section
      aria-labelledby="result-heading"
      className={`space-y-3 rounded-xl border-l-4 p-4 ${STYLES[result.status]}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2
          id="result-heading"
          aria-label={`${t.result.heading}: ${t.result[result.status]}`}
          className="text-lg font-semibold"
        >
          {t.result[result.status]}
        </h2>
        <p className="text-sm text-stone-600 dark:text-stone-300">
          {format(t.result.attempt, { attempt: result.attempt })}
        </p>
      </div>
      <p>{reasonMessage(t, result.reason_code, result.reason)}</p>
      {result.status === "demo" && <p className="text-sm">{t.result.demoNote}</p>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="font-medium">{t.result.scoreLabel}</dt>
        <dd data-testid="result-tokens">{format(t.puzzle.tokens, { tokens: result.prompt_tokens })}</dd>
        {result.model && (
          <>
            <dt className="font-medium">{t.ranking.model}</dt>
            <dd>{result.model}</dd>
          </>
        )}
      </dl>
      <div>
        <h3 className="mb-1 text-sm font-medium">{t.result.output}</h3>
        {result.output === null ? (
          <p className="text-sm text-stone-600 dark:text-stone-300">{t.result.noOutput}</p>
        ) : (
          <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-md bg-white/70 p-3 font-mono text-sm dark:bg-black/30">
            {result.output}
          </pre>
        )}
      </div>
    </section>
  );
}
