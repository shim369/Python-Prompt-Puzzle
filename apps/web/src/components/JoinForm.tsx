"use client";

import { useActionState } from "react";

import type { Dictionary } from "@/lib/i18n";
import type { ActionState } from "@/lib/types";

import { errorMessage } from "./messages";

type JoinAction = (previous: ActionState<null>, form: FormData) => Promise<ActionState<null>>;

export function JoinForm({
  t,
  action,
  returnTo,
}: {
  t: Dictionary;
  action: JoinAction;
  returnTo: string;
}) {
  const [state, formAction, pending] = useActionState(action, { kind: "idle" });
  return (
    <form
      action={formAction}
      className="space-y-4 rounded-xl border border-stone-200 bg-white p-5 shadow-sm dark:border-stone-800 dark:bg-stone-900"
    >
      <h2 className="text-lg font-semibold">{t.join.heading}</h2>
      <input type="hidden" name="return_to" value={returnTo} />
      <div className="space-y-1">
        <label htmlFor="nickname" className="block text-sm font-medium">
          {t.join.nickname}
        </label>
        <input
          id="nickname"
          name="nickname"
          required
          maxLength={20}
          autoComplete="nickname"
          aria-describedby="nickname-hint"
          className="w-full max-w-xs rounded-md border border-stone-300 bg-white px-3 py-2 dark:border-stone-700 dark:bg-stone-950"
        />
        <p id="nickname-hint" className="text-xs text-stone-500">
          {t.join.nicknameHint}
        </p>
      </div>
      <section aria-labelledby="notice-heading" className="rounded-lg bg-amber-50 p-4 text-sm dark:bg-amber-950/40">
        <h3 id="notice-heading" className="mb-2 font-semibold">
          {t.join.noticeHeading}
        </h3>
        <ul className="list-disc space-y-1 pl-5">
          <li>{t.join.notice1}</li>
          <li>{t.join.notice2}</li>
          <li>{t.join.notice3}</li>
          <li>{t.join.notice4}</li>
        </ul>
      </section>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" name="accept_terms" required className="mt-1" />
        <span>{t.join.accept}</span>
      </label>
      {state.kind === "error" && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {errorMessage(t, state.code)}
        </p>
      )}
      <button
        type="submit"
        disabled={pending}
        className="rounded-md bg-stone-900 px-4 py-2 font-medium text-white hover:bg-stone-700 disabled:opacity-60 dark:bg-stone-100 dark:text-stone-900"
      >
        {pending ? t.join.submitting : t.join.submit}
      </button>
    </form>
  );
}
