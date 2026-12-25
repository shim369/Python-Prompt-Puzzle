# 0011. ゲーム画面のツールとバージョン

- 状態: 採用
- 日付: 2026-12-26

## 背景

ゲーム画面は Next.js(App Router)、TypeScript、Tailwind CSS で作る(要件「技術スタック」)。テストは Vitest と Playwright、脆弱性の確認は npm audit を使う。2026-12-26 時点で、TypeScript 7.1 と ESLint 10 が出ているが、周辺のツールが追いついていないものがある。

## 決定

| 対象 | 採用 | 備考 |
| --- | --- | --- |
| Node.js | 26 系(Active LTS)。イメージは 26.15.1 をダイジェストで固定 | `apps/web/.nvmrc` |
| パッケージ管理 | npm。`package-lock.json` をコミットし、バージョンは固定(`save-exact`) | Python 側は従来どおり uv だけ |
| Next.js / React | 16.5.3 / 19.3.1 | |
| TypeScript | 6.0.3 | 7.x は typescript-eslint が未対応(`<6.1`) |
| ESLint | 10.17.0、typescript-eslint(strict type-checked)、@next/eslint-plugin-next、eslint-plugin-react-hooks | eslint-config-next は ESLint 9 までの依存を含むため使わない |
| Tailwind CSS | 4.3.5 | |
| テスト | Vitest 5.1.2(jsdom、Testing Library)、Playwright 1.66.1(Chromium) | |

- E2E は Mock ではなく、OpenAI 互換の偽の LLM(`apps/web/e2e/fake-llm.mjs`)を API の Ollama 枠に繋いで動かす。正解を返せるので、合格からランキングまでを通しで確かめられる。偽の LLM が 503 を返すと、API はデモモードに切り替わる。
- E2E のデータベースは、名前が `_e2e` で終わるローカルのものだけを使い、毎回テーブルを作り直す。
- コンテナは Next.js の standalone 出力を非 root で動かし、npm と corepack は消す。

## 理由

- ESLint 9 はすでに保守が終わっている。古い ESLint を使うより、未対応のプラグイン(eslint-plugin-react、import、jsx-a11y)を外すほうを選んだ。アクセシビリティは、Playwright と Testing Library でロールとラベルから要素を探すテストで補う。
- 偽の LLM を使えば、CI は外部 API なしで、本番と同じ OpenAI 互換の経路を通る。

## 代替案

- **TypeScript 7**: 型検査は速いが、型情報を使う lint ができなくなる。typescript-eslint が対応したら上げる。それまで Dependabot は TypeScript のメジャー更新を提案しない(`.github/dependabot.yml` の `ignore`)。
- **ESLint 9 と eslint-config-next**: 設定は楽だが、保守の終わった版に固定される。
- **pnpm**: 速く厳密だが、要件のツール一覧(npm audit)と揃えて npm にした。
- **E2E を Mock で動かす**: Mock の答えはデモ扱いで採点されないため、合格とランキングを確かめられない。
