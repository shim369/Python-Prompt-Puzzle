import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, call, gameApi } from "./api";

const TOKEN = "abc.123.sig";
const fetchMock = vi.fn<typeof fetch>();

function json(
  body: unknown,
  init: { status?: number; headers?: Record<string, string> } = {},
): Response {
  return new Response(JSON.stringify(body), {
    status: init.status ?? 200,
    headers: { "content-type": "application/json", ...init.headers },
  });
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("PP_API_URL", "http://api.test/");
});

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("call", () => {
  it("forwards the session as a cookie and sends JSON", async () => {
    fetchMock.mockResolvedValue(json({ ok: true }));

    await call("/game/x", { method: "POST", body: { a: 1 }, session: TOKEN });

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("http://api.test/game/x");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe('{"a":1}');
    expect(init?.headers).toMatchObject({ cookie: `pp_session=${TOKEN}`, "content-type": "application/json" });
  });

  it("never forwards a malformed session", async () => {
    fetchMock.mockResolvedValue(json({}));

    await call("/game/x", { session: "evil\r\nx: y" });

    expect(fetchMock.mock.calls[0]?.[1]?.headers).not.toHaveProperty("cookie");
  });

  it("turns API errors into ApiError with the code", async () => {
    fetchMock.mockResolvedValue(
      json({ error: { code: "too_many_submissions" } }, { status: 429 }),
    );

    await expect(call("/game/x")).rejects.toMatchObject({ status: 429, code: "too_many_submissions" });
  });

  it.each([
    ["not json", "unknown"],
    [JSON.stringify({ error: { code: "<b>bad</b>" } }), "unknown"],
    [JSON.stringify({}), "unknown"],
  ])("does not trust odd error bodies: %s", async (body, code) => {
    fetchMock.mockResolvedValue(new Response(body, { status: 500 }));

    await expect(call("/game/x")).rejects.toMatchObject({ status: 500, code });
  });

  it("reports an unreachable API as unavailable", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));

    await expect(call("/game/x")).rejects.toEqual(new ApiError(503, "unavailable"));
  });
});

describe("gameApi", () => {
  it("joins and returns the session token from Set-Cookie", async () => {
    fetchMock.mockResolvedValue(
      json({ nickname: "alice" }, { status: 201, headers: { "set-cookie": `pp_session=${TOKEN}; HttpOnly` } }),
    );

    await expect(gameApi.join("alice")).resolves.toEqual({ nickname: "alice", session: TOKEN });
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe('{"nickname":"alice","accept_terms":true}');
  });

  it("fails to join without a session cookie", async () => {
    fetchMock.mockResolvedValue(json({ nickname: "alice" }, { status: 201 }));

    await expect(gameApi.join("alice")).rejects.toBeInstanceOf(ApiError);
  });

  it("treats a missing or rejected session as no player", async () => {
    await expect(gameApi.session(undefined)).resolves.toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();

    fetchMock.mockResolvedValue(json({ error: { code: "no_session" } }, { status: 401 }));
    await expect(gameApi.session(TOKEN)).resolves.toBeNull();

    fetchMock.mockResolvedValue(json({ error: { code: "x" } }, { status: 500 }));
    await expect(gameApi.session(TOKEN)).rejects.toBeInstanceOf(ApiError);

    fetchMock.mockResolvedValue(json({ nickname: "bob" }));
    await expect(gameApi.session(TOKEN)).resolves.toEqual({ nickname: "bob" });
  });

  it("builds the puzzle URLs", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({ tokens: 3 })));

    await gameApi.puzzles("ja", TOKEN);
    await gameApi.puzzle("a b", "en");
    await gameApi.ranking("x");
    await gameApi.submit("x", "p", TOKEN);
    await expect(gameApi.tokens("p")).resolves.toBe(3);

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "http://api.test/game/puzzles?lang=ja",
      "http://api.test/game/puzzles/a%20b?lang=en",
      "http://api.test/game/puzzles/x/ranking",
      "http://api.test/game/puzzles/x/submissions",
      "http://api.test/game/tokens",
    ]);
  });
});
