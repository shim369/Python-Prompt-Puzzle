import Link from "next/link";
import { headers } from "next/headers";

import { getDictionary, pickLang } from "@/lib/i18n";

export default async function NotFound() {
  // not-found pages do not receive params; the visitor's language is a good guess.
  const lang = pickLang((await headers()).get("accept-language"));
  const t = getDictionary(lang);
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">{t.errors.notFound}</h1>
      <Link href={`/${lang}`} className="underline">
        {t.puzzle.back}
      </Link>
    </div>
  );
}
