import { describe, expect, it } from "vitest";

import {
  checkPrompt,
  cookieIsSecure,
  isSessionToken,
  normalizeNickname,
  sessionFromSetCookie,
} from "./session";

const TOKEN = "abc.123.sig";

describe("session tokens", () => {
  it("accept the API's format and reject anything that could break a header", () => {
    expect(isSessionToken(TOKEN)).toBe(true);
    for (const bad of [undefined, "", "a b", "a;b", "a\r\nb", "x".repeat(201)]) {
      expect(isSessionToken(bad)).toBe(false);
    }
  });

  it("are read from the API's Set-Cookie headers", () => {
    expect(
      sessionFromSetCookie(["other=1; Path=/", `pp_session=${TOKEN}; HttpOnly; Max-Age=2592000`]),
    ).toBe(TOKEN);
    expect(sessionFromSetCookie(["pp_session=bad value; HttpOnly"])).toBeUndefined();
    expect(sessionFromSetCookie(["not_pp_session=abc", "=abc"])).toBeUndefined();
    expect(sessionFromSetCookie([])).toBeUndefined();
  });

  it("are secure unless plain HTTP is chosen explicitly", () => {
    expect(cookieIsSecure({})).toBe(true);
    expect(cookieIsSecure({ PP_SESSION_COOKIE_SECURE: "true" })).toBe(true);
    expect(cookieIsSecure({ PP_SESSION_COOKIE_SECURE: "false" })).toBe(false);
  });
});

describe("nicknames", () => {
  it.each([
    ["alice", "alice"],
    ["  Ｂｏｂ   the_1st ", "Bob the_1st"],
    ["たなか", "たなか"],
    ["a.b-c", "a.b-c"],
    ["x".repeat(20), "x".repeat(20)],
  ])("%j becomes %j", (raw, expected) => {
    expect(normalizeNickname(raw)).toBe(expected);
  });

  it.each(["", "   ", "x".repeat(21), "<script>", "a/b", "😀"])("%j is rejected", (raw) => {
    expect(normalizeNickname(raw)).toBeUndefined();
  });
});

describe("prompts", () => {
  it("must not be blank or longer than 500 characters", () => {
    expect(checkPrompt("Uppercase:")).toBeUndefined();
    expect(checkPrompt("x".repeat(500))).toBeUndefined();
    expect(checkPrompt("  \n")).toBe("prompt_empty");
    expect(checkPrompt("x".repeat(501))).toBe("prompt_too_long");
  });
});
