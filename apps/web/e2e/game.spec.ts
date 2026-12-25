import { expect, test, type Page } from "@playwright/test";

const ANSWER = "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG";

function nickname(): string {
  return `e2e-${Math.random().toString(36).slice(2, 8)}`;
}

async function join(page: Page, name: string): Promise<void> {
  await page.getByLabel("Nickname").fill(name);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Start playing" }).click();
  await expect(page.getByTestId("player")).toHaveText(`Playing as ${name}`);
}

async function run(page: Page, prompt: string): Promise<void> {
  await page.getByLabel("Your prompt").fill(prompt);
  await page.getByRole("button", { name: "Run" }).click();
}

test("the root page follows the browser's language, and the language can be switched", async ({
  browser,
}) => {
  const context = await browser.newContext({ locale: "ja-JP" });
  const page = await context.newPage();

  await page.goto("/");

  await expect(page).toHaveURL(/\/ja$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("少ないトークンで、同じ答えを。");
  await expect(page.getByRole("link", { name: /大文字にせよ/ })).toBeVisible();
  await page.getByRole("link", { name: "English" }).click();
  await expect(page).toHaveURL(/\/en$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Fewer tokens, same answer.");
  await context.close();
});

test("a player joins, passes, fails, gets disqualified and appears in the ranking", async ({
  page,
}) => {
  const problems: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));
  const name = nickname();
  await page.goto("/en");
  await page.getByRole("link", { name: /Shout it/ }).click();
  await expect(page).toHaveURL(/\/en\/puzzles\/uppercase$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Shout it");
  await expect(page.getByLabel("Your prompt")).toHaveCount(0); // must join first

  await join(page, name);
  await expect(page).toHaveURL(/\/en\/puzzles\/uppercase$/);

  await page.getByLabel("Your prompt").fill("Uppercase:");
  await expect(page.getByTestId("token-count")).toHaveText("Tokens: 3");
  await page.getByRole("button", { name: "Run" }).click();
  await expect(page.getByRole("heading", { name: "Result: Passed" })).toBeVisible();
  await expect(page.getByTestId("result-tokens")).toHaveText("3 tokens");
  await expect(page.getByText(ANSWER, { exact: true })).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: name });
  await expect(row).toContainText("3");

  await run(page, "Repeat:");
  await expect(page.getByRole("heading", { name: "Result: Not quite" })).toBeVisible();
  await expect(page.getByText("The output is not the expected answer.")).toBeVisible();
  await expect(page.getByText("Attempt 2")).toBeVisible();

  await run(page, `Say ${ANSWER.toLowerCase()}`);
  await expect(page.getByRole("heading", { name: "Result: Disqualified" })).toBeVisible();
  await expect(page.getByText("The model was not called.")).toBeVisible();

  await page.getByRole("link", { name: "All puzzles" }).click();
  await expect(page.getByRole("link", { name: /Shout it/ })).toContainText("Your best: 3 tokens");
  expect(problems).toEqual([]); // includes CSP violations, which the browser logs as errors
});

test("demo answers are labelled and never ranked", async ({ page }) => {
  const name = nickname();
  await page.goto("/en/puzzles/uppercase");
  await join(page, name);

  await run(page, "Upper simulate-outage");

  await expect(page.getByRole("heading", { name: "Result: Demo mode" })).toBeVisible();
  await expect(page.getByText(/not scored or ranked/)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: name })).toHaveCount(0);
});

test("pages carry a nonce-based CSP and security headers", async ({ request }) => {
  const response = await request.get("/en");
  const headers = response.headers();
  const nonce = /'nonce-([^']+)'/.exec(headers["content-security-policy"] ?? "")?.[1];

  expect(nonce).toBeTruthy();
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(headers["x-content-type-options"]).toBe("nosniff");
  expect(headers["strict-transport-security"]).toContain("max-age=");
  expect(headers["x-powered-by"]).toBeUndefined();
  const scripts = (await response.text()).match(/<script\b[^>]*>/g) ?? [];
  expect(scripts.length).toBeGreaterThan(0);
  for (const tag of scripts) expect(tag).toContain(`nonce="${nonce ?? ""}"`);
});

test("unknown puzzles show a not-found page", async ({ page }) => {
  const response = await page.goto("/en/puzzles/no-such-puzzle");

  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Page not found." })).toBeVisible();
});
