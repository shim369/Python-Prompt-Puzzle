"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { ApiError, gameApi } from "./api";
import { isLang } from "./i18n";
import {
  SESSION_COOKIE,
  SESSION_MAX_AGE_SECONDS,
  checkPrompt,
  cookieIsSecure,
  normalizeNickname,
} from "./session";
import type { ActionState, SubmissionResult } from "./types";

const SLUG = /^[a-z0-9-]{1,50}$/;

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

function errorState(error: unknown): { kind: "error"; code: string } {
  if (error instanceof ApiError) return { kind: "error", code: error.code };
  throw error;
}

/** Only same-site paths in a known language, so the form cannot redirect elsewhere. */
function safeReturnPath(value: string): string {
  const [, lang = ""] = value.split("/");
  return value.startsWith("/") && !value.startsWith("//") && isLang(lang) && value.length <= 200
    ? value
    : "/";
}

export async function join(_previous: ActionState<null>, form: FormData): Promise<ActionState<null>> {
  const nickname = normalizeNickname(field(form, "nickname"));
  if (!nickname) return { kind: "error", code: "nickname" };
  if (field(form, "accept_terms") !== "on") return { kind: "error", code: "accept_terms" };

  let session: string;
  try {
    ({ session } = await gameApi.join(nickname));
  } catch (error) {
    return errorState(error);
  }
  (await cookies()).set(SESSION_COOKIE, session, {
    httpOnly: true,
    secure: cookieIsSecure(),
    sameSite: "lax",
    path: "/",
    maxAge: SESSION_MAX_AGE_SECONDS,
  });
  redirect(safeReturnPath(field(form, "return_to")));
}

export async function submit(
  _previous: ActionState<SubmissionResult>,
  form: FormData,
): Promise<ActionState<SubmissionResult>> {
  const slug = field(form, "slug");
  const lang = field(form, "lang");
  const prompt = field(form, "prompt");
  if (!SLUG.test(slug) || !isLang(lang)) return { kind: "error", code: "invalid_request" };
  const problem = checkPrompt(prompt);
  if (problem) return { kind: "error", code: problem };

  const session = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!session) return { kind: "error", code: "no_session" };
  try {
    const value = await gameApi.submit(slug, prompt, session);
    // Re-render the page so the ranking and personal best include this attempt.
    revalidatePath(`/${lang}/puzzles/${slug}`);
    return { kind: "ok", value };
  } catch (error) {
    return errorState(error);
  }
}
