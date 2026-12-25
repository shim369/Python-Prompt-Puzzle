// The browser holds the API's signed session token in an HttpOnly cookie on the web origin.
// The Next.js server forwards it to the API; browsers never talk to the API directly.

export const SESSION_COOKIE = "pp_session";
export const SESSION_MAX_AGE_SECONDS = 30 * 24 * 60 * 60;
export const MAX_PROMPT_CHARS = 500;

// Tokens are "<hex>.<digits>.<base64url>"; anything else is dropped rather than forwarded.
const TOKEN = /^[A-Za-z0-9._-]{1,200}$/;

export function isSessionToken(value: string | undefined): value is string {
  return value !== undefined && TOKEN.test(value);
}

/** The session token from the API's Set-Cookie headers, if it set one. */
export function sessionFromSetCookie(headers: readonly string[]): string | undefined {
  for (const header of headers) {
    const [pair = ""] = header.split(";");
    const index = pair.indexOf("=");
    if (index > 0 && pair.slice(0, index).trim() === SESSION_COOKIE) {
      const value = pair.slice(index + 1).trim();
      if (isSessionToken(value)) return value;
    }
  }
  return undefined;
}

export function cookieIsSecure(env: Record<string, string | undefined> = process.env): boolean {
  // Plain-HTTP local runs opt out explicitly; production is always secure.
  return env.PP_SESSION_COOKIE_SECURE !== "false";
}

const NICKNAME_CHARS = /^[\p{L}\p{N} _.-]+$/u;

/** Mirrors the API's rule so that most mistakes are caught before a round trip. */
export function normalizeNickname(raw: string): string | undefined {
  const nickname = raw.normalize("NFKC").split(/\s+/).filter(Boolean).join(" ");
  // Code points, as Python's len() counts them on the API side.
  // eslint-disable-next-line @typescript-eslint/no-misused-spread
  const length = [...nickname].length;
  if (length < 1 || length > 20 || !NICKNAME_CHARS.test(nickname)) return undefined;
  return nickname;
}

export function checkPrompt(prompt: string): "prompt_empty" | "prompt_too_long" | undefined {
  if (!prompt.trim()) return "prompt_empty";
  if (prompt.length > MAX_PROMPT_CHARS) return "prompt_too_long";
  return undefined;
}
