// Shapes returned by the game API (apps/api/src/prompt_puzzle/game/router.py).

export type Scoring = "exact" | "normalized" | "regex" | "json_schema" | "word_count";

export interface PuzzleSummary {
  slug: string;
  title: string;
  difficulty: number;
  scoring: Scoring;
  llm_judged: boolean;
  my_best_tokens: number | null;
}

export interface PuzzleDetail {
  slug: string;
  title: string;
  difficulty: number;
  scoring: Scoring;
  llm_judged: boolean;
  description: string;
  output_format: string;
  input: string;
  max_prompt_chars: number;
}

export type SubmissionStatus = "passed" | "failed" | "disqualified" | "demo";

export interface SubmissionResult {
  status: SubmissionStatus;
  passed: boolean;
  reason_code: string;
  reason: string;
  prompt_tokens: number;
  attempt: number;
  output: string | null;
  model: string | null;
}

export interface RankingEntry {
  rank: number;
  nickname: string;
  tokens: number;
  model: string | null;
  attempts: number;
  achieved_at: string;
}

export interface Session {
  nickname: string;
}

/** What server actions hand back to the forms. Error codes are translated by the UI. */
export type ActionState<T> =
  | { kind: "idle" }
  | { kind: "ok"; value: T }
  | { kind: "error"; code: string };
