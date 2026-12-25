import { NextResponse, type NextRequest } from "next/server";

import { ApiError, gameApi } from "@/lib/api";
import { isSameOrigin } from "@/lib/origin";
import { MAX_PROMPT_CHARS } from "@/lib/session";

/** The live token counter in the editor (G-06). Same origin only. */
export async function POST(request: NextRequest): Promise<NextResponse> {
  if (!isSameOrigin(request.headers)) {
    return NextResponse.json({ error: "forbidden" }, { status: 403 });
  }
  const length = Number(request.headers.get("content-length") ?? "0");
  if (!Number.isFinite(length) || length > 4 * MAX_PROMPT_CHARS + 100) {
    return NextResponse.json({ error: "too_large" }, { status: 413 });
  }

  let prompt: unknown;
  try {
    ({ prompt } = (await request.json()) as { prompt?: unknown });
  } catch {
    return NextResponse.json({ error: "invalid_request" }, { status: 400 });
  }
  if (typeof prompt !== "string" || prompt.length > MAX_PROMPT_CHARS) {
    return NextResponse.json({ error: "invalid_request" }, { status: 400 });
  }
  if (!prompt.trim()) return NextResponse.json({ tokens: 0 });

  try {
    return NextResponse.json({ tokens: await gameApi.tokens(prompt) });
  } catch (error) {
    const status = error instanceof ApiError && error.status < 500 ? 400 : 503;
    return NextResponse.json({ error: "unavailable" }, { status });
  }
}
