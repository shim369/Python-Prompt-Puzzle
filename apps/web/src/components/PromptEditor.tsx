"use client";

import { useActionState, useEffect, useState } from "react";

import { format, type Dictionary, type Lang } from "@/lib/i18n";
import { MAX_PROMPT_CHARS } from "@/lib/session";
import type { ActionState, SubmissionResult } from "@/lib/types";

import { errorMessage } from "./messages";
import { ResultPanel } from "./ResultPanel";

type SubmitAction = (
  previous: ActionState<SubmissionResult>,
  form: FormData,
) => Promise<ActionState<SubmissionResult>>;

const DEBOUNCE_MS = 300;

/** Asks the server for the token count after the player stops typing for a moment. */
export function useTokenCount(prompt: string): number | null {
  const [count, setCount] = useState<{ prompt: string; tokens: number | null }>({
    prompt: "",
    tokens: 0,
  });

  useEffect(() => {
    if (!prompt.trim()) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      fetch("/api/tokens", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ prompt }),
        signal: controller.signal,
      })
        .then(async (response) => {
          const body = (await response.json()) as { tokens?: unknown };
          setCount({ prompt, tokens: typeof body.tokens === "number" ? body.tokens : null });
        })
        .catch((error: unknown) => {
          if (!controller.signal.aborted) {
            console.warn("token count failed", error);
            setCount({ prompt, tokens: null });
          }
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [prompt]);

  if (!prompt.trim()) return 0;
  // While a newer count is on its way, show nothing rather than a stale number.
  return count.prompt === prompt ? count.tokens : null;
}

export function PromptEditor({
  t,
  lang,
  slug,
  action,
}: {
  t: Dictionary;
  lang: Lang;
  slug: string;
  action: SubmitAction;
}) {
  const [prompt, setPrompt] = useState("");
  const [state, formAction, pending] = useActionState(action, { kind: "idle" });
  const tokens = useTokenCount(prompt);

  return (
    <div className="space-y-4">
      <form action={formAction} className="space-y-2">
        <input type="hidden" name="slug" value={slug} />
        <input type="hidden" name="lang" value={lang} />
        <label htmlFor="prompt" className="block font-medium">
          {t.editor.label}
        </label>
        <textarea
          id="prompt"
          name="prompt"
          value={prompt}
          onChange={(event) => {
            setPrompt(event.target.value);
          }}
          maxLength={MAX_PROMPT_CHARS}
          rows={4}
          required
          placeholder={t.editor.placeholder}
          aria-describedby="prompt-meta prompt-hint"
          className="w-full rounded-md border border-stone-300 bg-white p-3 font-mono text-sm dark:border-stone-700 dark:bg-stone-950"
        />
        <div
          id="prompt-meta"
          className="flex flex-wrap justify-between gap-2 text-sm text-stone-600 dark:text-stone-300"
        >
          <output aria-live="polite" data-testid="token-count" className="font-semibold">
            {tokens === null ? t.editor.tokensUnknown : format(t.editor.tokens, { tokens })}
          </output>
          <span>{format(t.editor.chars, { count: prompt.length, max: MAX_PROMPT_CHARS })}</span>
        </div>
        <p id="prompt-hint" className="text-xs text-stone-500">
          {t.editor.hint}
        </p>
        <button
          type="submit"
          disabled={pending || !prompt.trim()}
          className="rounded-md bg-amber-500 px-5 py-2 font-semibold text-stone-950 hover:bg-amber-400 disabled:opacity-50"
        >
          {pending ? t.editor.submitting : t.editor.submit}
        </button>
      </form>
      <div aria-live="polite">
        {state.kind === "error" && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            {errorMessage(t, state.code)}
          </p>
        )}
        {state.kind === "ok" && <ResultPanel t={t} result={state.value} />}
      </div>
    </div>
  );
}
