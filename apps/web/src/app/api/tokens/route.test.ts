// @vitest-environment node
import { NextRequest } from "next/server";
import { beforeEach, expect, it, vi } from "vitest";

const tokens = vi.fn<(prompt: string) => Promise<number>>();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  gameApi: { tokens },
}));

const { POST } = await import("./route");
const { ApiError } = await import("@/lib/api");

function post(body: string, headers: Record<string, string> = {}): NextRequest {
  return new NextRequest("https://game.test/api/tokens", {
    method: "POST",
    body,
    headers: { "content-type": "application/json", "sec-fetch-site": "same-origin", ...headers },
  });
}

beforeEach(() => {
  tokens.mockReset();
});

it("counts the prompt's tokens through the API", async () => {
  tokens.mockResolvedValue(3);

  const response = await POST(post('{"prompt": "Uppercase:"}'));

  expect(await response.json()).toEqual({ tokens: 3 });
  expect(tokens).toHaveBeenCalledWith("Uppercase:");
});

it("answers 0 for a blank prompt without calling the API", async () => {
  expect(await (await POST(post('{"prompt": "  "}'))).json()).toEqual({ tokens: 0 });
  expect(tokens).not.toHaveBeenCalled();
});

it.each([
  ["cross-site requests", '{"prompt": "x"}', { "sec-fetch-site": "cross-site" }, 403],
  ["bodies that are too large", '{"prompt": "x"}', { "content-length": "100000" }, 413],
  ["invalid JSON", "{", {}, 400],
  ["a missing prompt", "{}", {}, 400],
  ["prompts over 500 characters", JSON.stringify({ prompt: "x".repeat(501) }), {}, 400],
])("rejects %s", async (_name, body, headers, status) => {
  expect((await POST(post(body, headers))).status).toBe(status);
  expect(tokens).not.toHaveBeenCalled();
});

it("reports API problems without details", async () => {
  tokens.mockRejectedValue(new ApiError(503, "unavailable"));
  expect((await POST(post('{"prompt": "x"}'))).status).toBe(503);

  tokens.mockRejectedValue(new ApiError(400, "invalid_request"));
  expect((await POST(post('{"prompt": "x"}'))).status).toBe(400);
});
