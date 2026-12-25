// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";

import { config, contentSecurityPolicy, proxy } from "./proxy";

function request(path: string, headers: Record<string, string> = {}): NextRequest {
  return new NextRequest(new URL(path, "https://game.test"), { headers });
}

describe("proxy", () => {
  it("sends language-less paths to the visitor's language", () => {
    const response = proxy(request("/", { "accept-language": "ja-JP,ja;q=0.9" }));
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe("https://game.test/ja");

    const other = proxy(request("/puzzles/x?a=1"));
    expect(other.headers.get("location")).toBe("https://game.test/en/puzzles/x?a=1");
  });

  it("gives each page its own nonce", () => {
    const first = proxy(request("/en")).headers.get("content-security-policy") ?? "";
    const second = proxy(request("/en")).headers.get("content-security-policy") ?? "";

    expect(first).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    expect(first).not.toBe(second);
  });

  it("skips API routes, build assets and files", () => {
    const [matcher] = config.matcher;
    const pattern = new RegExp(`^${matcher?.source ?? ""}$`);
    expect(pattern.test("/en/puzzles/x")).toBe(true);
    expect(pattern.test("/api/tokens")).toBe(false);
    expect(pattern.test("/_next/static/chunk.js")).toBe(false);
    expect(pattern.test("/icon.svg")).toBe(false);
  });
});

describe("contentSecurityPolicy", () => {
  it("allows eval only in development and upgrades requests only in production", () => {
    const production = contentSecurityPolicy("n", true);
    const development = contentSecurityPolicy("n", false);

    expect(production).not.toContain("unsafe-eval");
    expect(production).toContain("upgrade-insecure-requests");
    expect(production).toContain("frame-ancestors 'none'");
    expect(development).toContain("'unsafe-eval'");
    expect(development).not.toContain("upgrade-insecure-requests");
    expect(production).toContain("style-src 'self' 'nonce-n'");
    expect(development).toContain("style-src 'self' 'unsafe-inline'");
  });
});

it("uses the production policy in production builds", () => {
  vi.stubEnv("NODE_ENV", "production");
  const policy = proxy(request("/en")).headers.get("content-security-policy") ?? "";
  vi.unstubAllEnvs();

  expect(policy).not.toContain("unsafe-eval");
});
