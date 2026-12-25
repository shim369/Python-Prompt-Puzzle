import "server-only";

import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { cache } from "react";

import { gameApi } from "./api";
import { getDictionary, isLang, type Dictionary, type Lang } from "./i18n";
import { SESSION_COOKIE } from "./session";
import type { Session } from "./types";

export async function sessionToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value;
}

/** The current player, or null. Cached per request: layout and page both ask. */
export const currentPlayer = cache(async (): Promise<Session | null> => {
  try {
    return await gameApi.session(await sessionToken());
  } catch {
    return null; // the page shows its own error if the API is down
  }
});

export async function resolveLang(params: Promise<{ lang: string }>): Promise<{
  lang: Lang;
  t: Dictionary;
}> {
  const { lang } = await params;
  if (!isLang(lang)) notFound();
  return { lang, t: getDictionary(lang) };
}
