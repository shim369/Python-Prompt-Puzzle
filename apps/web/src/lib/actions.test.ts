import { beforeEach, describe, expect, it, vi } from "vitest";

const cookieStore = { get: vi.fn(), set: vi.fn() };
const redirect = vi.fn((path: string) => {
  throw new Error(`redirect:${path}`);
});
const revalidatePath = vi.fn();
const api = { join: vi.fn(), submit: vi.fn() };

vi.mock("next/headers", () => ({ cookies: () => Promise.resolve(cookieStore) }));
vi.mock("next/navigation", () => ({ redirect }));
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  gameApi: api,
}));

const { join, submit } = await import("./actions");
const { ApiError } = await import("./api");

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(values)) data.set(key, value);
  return data;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.unstubAllEnvs();
});

describe("join", () => {
  const valid = { nickname: " alice ", accept_terms: "on", return_to: "/ja/puzzles/x" };

  it("sets the session cookie and returns to the page", async () => {
    api.join.mockResolvedValue({ nickname: "alice", session: "a.1.s" });

    await expect(join({ kind: "idle" }, form(valid))).rejects.toThrow("redirect:/ja/puzzles/x");

    expect(api.join).toHaveBeenCalledWith("alice");
    expect(cookieStore.set).toHaveBeenCalledWith("pp_session", "a.1.s", {
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      path: "/",
      maxAge: 2_592_000,
    });
  });

  it.each(["https://evil.test/", "//evil.test", "/fr/x", "/en".padEnd(300, "x")])(
    "never redirects to %s",
    async (returnTo) => {
      api.join.mockResolvedValue({ nickname: "alice", session: "a.1.s" });

      await expect(join({ kind: "idle" }, form({ ...valid, return_to: returnTo }))).rejects.toThrow(
        "redirect:/",
      );
      expect(redirect).toHaveBeenCalledWith("/");
    },
  );

  it("checks the nickname and consent before calling the API", async () => {
    expect(await join({ kind: "idle" }, form({ ...valid, nickname: "<b>" }))).toEqual({
      kind: "error",
      code: "nickname",
    });
    expect(await join({ kind: "idle" }, form({ nickname: "alice" }))).toEqual({
      kind: "error",
      code: "accept_terms",
    });
    expect(api.join).not.toHaveBeenCalled();
  });

  it("reports API errors by code", async () => {
    api.join.mockRejectedValue(new ApiError(503, "game_not_ready"));

    expect(await join({ kind: "idle" }, form(valid))).toEqual({ kind: "error", code: "game_not_ready" });
    expect(cookieStore.set).not.toHaveBeenCalled();
  });

  it("lets unexpected errors reach the error page", async () => {
    api.join.mockRejectedValue(new Error("bug"));

    await expect(join({ kind: "idle" }, form(valid))).rejects.toThrow("bug");
  });
});

describe("submit", () => {
  const valid = { slug: "uppercase", lang: "en", prompt: "Uppercase:" };
  const result = { status: "passed", passed: true, prompt_tokens: 3 };

  it("runs the prompt with the session and refreshes the page", async () => {
    cookieStore.get.mockReturnValue({ value: "a.1.s" });
    api.submit.mockResolvedValue(result);

    expect(await submit({ kind: "idle" }, form(valid))).toEqual({ kind: "ok", value: result });
    expect(api.submit).toHaveBeenCalledWith("uppercase", "Uppercase:", "a.1.s");
    expect(revalidatePath).toHaveBeenCalledWith("/en/puzzles/uppercase");
  });

  it.each([
    [{ ...valid, slug: "../admin" }, "invalid_request"],
    [{ ...valid, lang: "fr" }, "invalid_request"],
    [{ ...valid, prompt: "  " }, "prompt_empty"],
    [{ ...valid, prompt: "x".repeat(501) }, "prompt_too_long"],
  ])("rejects %j", async (values, code) => {
    expect(await submit({ kind: "idle" }, form(values))).toEqual({ kind: "error", code });
    expect(api.submit).not.toHaveBeenCalled();
  });

  it("needs a session", async () => {
    cookieStore.get.mockReturnValue(undefined);

    expect(await submit({ kind: "idle" }, form(valid))).toEqual({ kind: "error", code: "no_session" });
  });

  it("reports limits and outages by code", async () => {
    cookieStore.get.mockReturnValue({ value: "a.1.s" });
    api.submit.mockRejectedValue(new ApiError(429, "too_many_submissions"));

    expect(await submit({ kind: "idle" }, form(valid))).toEqual({
      kind: "error",
      code: "too_many_submissions",
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("uses a plain cookie only when told to", async () => {
    vi.stubEnv("PP_SESSION_COOKIE_SECURE", "false");
    api.join.mockResolvedValue({ nickname: "alice", session: "a.1.s" });

    await expect(join({ kind: "idle" }, form({ nickname: "a", accept_terms: "on" }))).rejects.toThrow();

    expect(cookieStore.set).toHaveBeenCalledWith("pp_session", "a.1.s", expect.objectContaining({ secure: false }));
  });
});
