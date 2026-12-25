"use client";

import { useParams } from "next/navigation";

import { getDictionary, isLang } from "@/lib/i18n";

export default function ErrorPage({ reset }: { reset: () => void }) {
  const { lang } = useParams<{ lang: string }>();
  const t = getDictionary(isLang(lang) ? lang : "en");
  return (
    <div role="alert" className="space-y-4">
      <p>{t.errors.unknown}</p>
      <button
        type="button"
        onClick={reset}
        className="rounded-md bg-stone-900 px-4 py-2 text-white dark:bg-stone-100 dark:text-stone-900"
      >
        {t.errors.retry}
      </button>
    </div>
  );
}
