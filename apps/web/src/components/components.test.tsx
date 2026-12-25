import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getDictionary } from "@/lib/i18n";
import type { ActionState, RankingEntry, SubmissionResult } from "@/lib/types";

import { JoinForm } from "./JoinForm";
import { LanguageSwitch } from "./LanguageSwitch";
import { PromptEditor } from "./PromptEditor";
import { PuzzleList } from "./PuzzleList";
import { RankingTable } from "./RankingTable";
import { ResultPanel } from "./ResultPanel";

vi.mock("next/navigation", () => ({ usePathname: () => "/en/puzzles/uppercase" }));

const en = getDictionary("en");
const ja = getDictionary("ja");

const passed: SubmissionResult = {
  status: "passed",
  passed: true,
  reason_code: "passed",
  reason: "The output meets the condition.",
  prompt_tokens: 3,
  attempt: 2,
  output: "THE QUICK BROWN FOX",
  model: "gemini-3.5-flash-lite",
};

describe("ResultPanel", () => {
  it("shows a passed result with score, attempt, model and output", () => {
    render(<ResultPanel t={en} result={passed} />);

    expect(screen.getByRole("heading", { name: "Result: Passed" })).toBeInTheDocument();
    expect(screen.getByTestId("result-tokens")).toHaveTextContent("3 tokens");
    expect(screen.getByText("Attempt 2")).toBeInTheDocument();
    expect(screen.getByText("gemini-3.5-flash-lite")).toBeInTheDocument();
    expect(screen.getByText("THE QUICK BROWN FOX")).toBeInTheDocument();
  });

  it("translates reasons and explains demo mode", () => {
    render(
      <ResultPanel
        t={ja}
        result={{ ...passed, status: "demo", passed: false, reason_code: "demo_mode", model: "mock" }}
      />,
    );

    expect(screen.getByRole("heading", { name: "結果: デモモード" })).toBeInTheDocument();
    expect(screen.getByText(ja.reasons.demo_mode)).toBeInTheDocument();
    expect(screen.getByText(ja.result.demoNote)).toBeInTheDocument();
  });

  it("falls back to the API's reason and says when the model was not called", () => {
    render(
      <ResultPanel
        t={en}
        result={{ ...passed, status: "disqualified", reason_code: "new_code", reason: "API text", output: null, model: null }}
      />,
    );

    expect(screen.getByText("API text")).toBeInTheDocument();
    expect(screen.getByText(en.result.noOutput)).toBeInTheDocument();
    expect(screen.queryByText(en.ranking.model)).not.toBeInTheDocument();
  });
});

describe("RankingTable", () => {
  const entry: RankingEntry = {
    rank: 1,
    nickname: "alice",
    tokens: 3,
    model: null,
    attempts: 4,
    achieved_at: "2026-12-24T10:00:00Z",
  };

  it("lists entries without prompts", () => {
    render(<RankingTable t={en} lang="en" entries={[entry]} />);

    const row = screen.getAllByRole("row")[1];
    expect(row).toBeDefined();
    const cells = within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent);
    expect(cells).toEqual(["1", "alice", "3", "4", "–", "Dec 24, 2026"]);
  });

  it("invites the first player when empty", () => {
    render(<RankingTable t={ja} lang="ja" entries={[]} />);

    expect(screen.getByText(ja.ranking.empty)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("PuzzleList", () => {
  it("links each puzzle and shows the personal best", () => {
    render(
      <PuzzleList
        t={en}
        lang="en"
        puzzles={[
          { slug: "a", title: "Shout it", difficulty: 1, scoring: "exact", llm_judged: false, my_best_tokens: 3 },
          { slug: "b", title: "Summary", difficulty: 3, scoring: "word_count", llm_judged: true, my_best_tokens: null },
        ]}
      />,
    );

    expect(screen.getByRole("link", { name: /Shout it/ })).toHaveAttribute("href", "/en/puzzles/a");
    expect(screen.getByText("Your best: 3 tokens")).toBeInTheDocument();
    expect(screen.getByText(en.puzzle.notCleared)).toBeInTheDocument();
    expect(screen.getByText(en.puzzle.llmJudged)).toBeInTheDocument();
    expect(screen.getByLabelText("Difficulty: 3 / 3")).toBeInTheDocument();
  });

  it("says when there are no puzzles", () => {
    render(<PuzzleList t={en} lang="en" puzzles={[]} />);
    expect(screen.getByText(en.home.empty)).toBeInTheDocument();
  });
});

describe("LanguageSwitch", () => {
  it("links to the same page in the other language", () => {
    render(<LanguageSwitch current="en" label="Language" />);

    expect(screen.getByRole("link", { name: "日本語" })).toHaveAttribute("href", "/ja/puzzles/uppercase");
    expect(screen.queryByRole("link", { name: "English" })).not.toBeInTheDocument();
  });
});

describe("JoinForm", () => {
  it("shows the notice, needs consent and reports errors", async () => {
    const action = vi.fn((_state: ActionState<null>, _form: FormData) =>
      Promise.resolve<ActionState<null>>({ kind: "error", code: "game_not_ready" }),
    );
    render(<JoinForm t={en} action={action} returnTo="/en" />);

    for (const notice of [en.join.notice1, en.join.notice2, en.join.notice3, en.join.notice4]) {
      expect(screen.getByText(notice)).toBeInTheDocument();
    }
    expect(screen.getByRole("checkbox")).toBeRequired();
    await userEvent.type(screen.getByLabelText("Nickname"), "alice");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: en.join.submit }));

    expect(await screen.findByRole("alert")).toHaveTextContent(en.errors.game_not_ready);
    const form = action.mock.calls[0]?.[1];
    expect(form?.get("nickname")).toBe("alice");
    expect(form?.get("accept_terms")).toBe("on");
    expect(form?.get("return_to")).toBe("/en");
  });
});

describe("PromptEditor", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    fetchMock.mockReset();
  });

  function setup(result: ActionState<SubmissionResult>) {
    const action = vi.fn((_state: ActionState<SubmissionResult>, _form: FormData) => Promise.resolve(result));
    render(<PromptEditor t={en} lang="en" slug="uppercase" action={action} />);
    return { action, user: userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) }) };
  }

  it("counts tokens once typing pauses and counts characters at once", async () => {
    fetchMock.mockResolvedValue(Response.json({ tokens: 3 }));
    const { user } = setup({ kind: "idle" });

    expect(screen.getByTestId("token-count")).toHaveTextContent("Tokens: 0");
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
    await user.type(screen.getByLabelText("Your prompt"), "Uppercase:");

    expect(screen.getByText("10 / 500 characters")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(await screen.findByText("Tokens: 3")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1); // one request for the whole word
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe('{"prompt":"Uppercase:"}');
  });

  it("shows an unknown count when counting fails", async () => {
    fetchMock.mockRejectedValue(new TypeError("offline"));
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const { user } = setup({ kind: "idle" });

    await user.type(screen.getByLabelText("Your prompt"), "x");
    await act(() => vi.advanceTimersByTimeAsync(300));

    expect(await screen.findByText(en.editor.tokensUnknown)).toBeInTheDocument();
  });

  it("submits and shows the result", async () => {
    fetchMock.mockResolvedValue(Response.json({ tokens: 3 }));
    const { action, user } = setup({ kind: "ok", value: passed });

    await user.type(screen.getByLabelText("Your prompt"), "Uppercase:");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByRole("heading", { name: "Result: Passed" })).toBeInTheDocument();
    const form = action.mock.calls[0]?.[1];
    expect([form?.get("slug"), form?.get("lang"), form?.get("prompt")]).toEqual(["uppercase", "en", "Uppercase:"]);
  });

  it("explains errors such as rate limits", async () => {
    fetchMock.mockResolvedValue(Response.json({ tokens: 1 }));
    const { user } = setup({ kind: "error", code: "too_many_submissions" });

    await user.type(screen.getByLabelText("Your prompt"), "x");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(en.errors.too_many_submissions);
  });
});
