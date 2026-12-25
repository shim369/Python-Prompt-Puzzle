import { expect, it } from "vitest";

import { isSameOrigin } from "./origin";

const check = (headers: Record<string, string>) => isSameOrigin(new Headers(headers));

it("trusts Sec-Fetch-Site when the browser sends it", () => {
  expect(check({ "sec-fetch-site": "same-origin" })).toBe(true);
  expect(check({ "sec-fetch-site": "cross-site", origin: "http://a.test", host: "a.test" })).toBe(false);
  expect(check({ "sec-fetch-site": "same-site" })).toBe(false);
});

it("otherwise compares Origin with the host", () => {
  expect(check({})).toBe(true);
  expect(check({ origin: "https://game.test", host: "game.test" })).toBe(true);
  expect(check({ origin: "https://game.test", host: "internal:3000", "x-forwarded-host": "game.test" })).toBe(true);
  expect(check({ origin: "https://evil.test", host: "game.test" })).toBe(false);
  expect(check({ origin: "null", host: "game.test" })).toBe(false);
});
