import "server-only";

import type { PuzzleDetail, PuzzleSummary, RankingEntry, Session, SubmissionResult } from "./types";
import { SESSION_COOKIE, isSessionToken, sessionFromSetCookie } from "./session";
import type { Lang } from "./i18n";

/** An error the game API reported, with its stable code (e.g. "too_many_submissions"). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
  ) {
    super(`game API error ${status} ${code}`);
    this.name = "ApiError";
  }
}

interface CallOptions {
  method?: "GET" | "POST";
  body?: unknown;
  session?: string | undefined;
}

interface CallResult<T> {
  data: T;
  session: string | undefined;
}

const TIMEOUT_MS = 30_000;

function baseUrl(): string {
  return (process.env.PP_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
}

export async function call<T>(path: string, options: CallOptions = {}): Promise<CallResult<T>> {
  const headers: Record<string, string> = { accept: "application/json" };
  if (options.body !== undefined) headers["content-type"] = "application/json";
  if (isSessionToken(options.session)) headers.cookie = `${SESSION_COOKIE}=${options.session}`;

  let response: Response;
  try {
    response = await fetch(`${baseUrl()}${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    throw new ApiError(503, "unavailable");
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorCode(response));
  }
  return {
    data: (await response.json()) as T,
    session: sessionFromSetCookie(response.headers.getSetCookie()),
  };
}

async function errorCode(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { error?: { code?: unknown } };
    const code = body.error?.code;
    return typeof code === "string" && /^[a-z_]{1,50}$/.test(code) ? code : "unknown";
  } catch {
    return "unknown";
  }
}

const slugPath = (slug: string): string => `/game/puzzles/${encodeURIComponent(slug)}`;

export const gameApi = {
  async session(session: string | undefined): Promise<Session | null> {
    if (!isSessionToken(session)) return null;
    try {
      return (await call<Session>("/game/session", { session })).data;
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }
  },
  async join(nickname: string): Promise<{ nickname: string; session: string }> {
    const { data, session } = await call<Session>("/game/session", {
      method: "POST",
      body: { nickname, accept_terms: true },
    });
    if (!session) throw new ApiError(502, "unknown");
    return { nickname: data.nickname, session };
  },
  async puzzles(lang: Lang, session: string | undefined): Promise<PuzzleSummary[]> {
    return (await call<PuzzleSummary[]>(`/game/puzzles?lang=${lang}`, { session })).data;
  },
  async puzzle(slug: string, lang: Lang): Promise<PuzzleDetail> {
    return (await call<PuzzleDetail>(`${slugPath(slug)}?lang=${lang}`)).data;
  },
  async ranking(slug: string): Promise<RankingEntry[]> {
    return (await call<RankingEntry[]>(`${slugPath(slug)}/ranking`)).data;
  },
  async submit(slug: string, prompt: string, session: string): Promise<SubmissionResult> {
    return (
      await call<SubmissionResult>(`${slugPath(slug)}/submissions`, {
        method: "POST",
        body: { prompt },
        session,
      })
    ).data;
  },
  async tokens(prompt: string): Promise<number> {
    return (await call<{ tokens: number }>("/game/tokens", { method: "POST", body: { prompt } }))
      .data.tokens;
  },
};
