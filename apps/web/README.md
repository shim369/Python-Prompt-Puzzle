# ゲーム画面

Next.js(App Router)、TypeScript、Tailwind CSS で作ったゲーム画面です。ブラウザは Next.js にだけ接続し、ゲーム API は Next.js のサーバー側から呼びます([ADR 0010](../../docs/adr/0010-game-screen-architecture.md))。

## 開発

Node.js 26 が必要です(`nvm use` で `.nvmrc` の版になります)。先にゲーム API を起動しておきます(ルートの README を参照)。

```sh
npm ci
npm run dev        # http://localhost:3000
```

| 環境変数 | 既定値 | 内容 |
| --- | --- | --- |
| `PP_API_URL` | `http://127.0.0.1:8000` | ゲーム API の URL(サーバー側だけで使う) |
| `PP_SESSION_COOKIE_SECURE` | `true` | `false` で Cookie の Secure 属性を外す。HTTP で `localhost` 以外から開くときだけ使う |

## テスト

```sh
npm run lint && npm run typecheck
npm run test:coverage    # Vitest
npm run test:e2e         # Playwright
```

E2E は、偽の LLM、API、画面の本番ビルドを自動で起動します。データベースは `PP_E2E_DATABASE_URL`、なければルートの `.env` の `PP_DATABASE_URL` の名前に `_e2e` を付けたものを使います。テーブルを毎回作り直すため、名前が `_e2e` で終わるローカルのデータベースしか受け付けません。初回だけ作成します。

```sh
docker compose exec postgres createdb -U prompt_puzzle prompt_puzzle_e2e
npx playwright install chromium
```

## コンテナ

```sh
docker build -t prompt-puzzle-web apps/web
docker run --read-only -p 3000:3000 -e PP_API_URL=http://api:8000 prompt-puzzle-web
```
