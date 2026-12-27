# Python-Prompt-Puzzle

できるだけ短いプロンプトで LLM に正解させるパズルゲームです。正解したプロンプトのうち、トークン数が少ないものほど上位になります。

LLM の呼び出しは、OpenAI 互換の自作ゲートウェイに集めます。レート制限とトークン計測をここで行い、無料枠の中で遊び続けられるようにします。

![お題を選び、プロンプトを短くしながら合格するまで](docs/demo/demo.gif)

手元で偽の LLM を相手に録画しました([動画](docs/demo/demo.webm))。

## 現在の状態

全8フェーズを終え、[公開しています](https://prompt-puzzle-web.redtree-c269a8b5.southeastasia.azurecontainerapps.io)。Azure 無料アカウントの期限(2027 年 1 月下旬)の前に、続けるかどうかを決めます。

| フェーズ | 内容 | 状態 |
| --- | --- | --- |
| 1 | 土台(API の骨組み、DB、ログ、CI) | 完了 |
| 2 | LLM ゲートウェイ | 完了 |
| 3 | ゲーム API と採点 | 完了 |
| 4 | ゲーム画面 | 完了 |
| 5 | LLM の評価 | 完了 |
| 6 | 管理 API と管理コンソール | 完了 |
| 7 | Azure へのデプロイ | 完了 |
| 8 | 運用設計 | 完了 |

## 構成

運用費 0 円で公開するため、無料枠だけを使います。

```mermaid
flowchart LR
    player["プレイヤー"] --> web["ゲーム画面<br/>Next.js"]
    operator["運営者"] --> admin["管理コンソール<br/>Chainlit・Entra ID 認証"]
    web --> api["ゲーム API + LLM ゲートウェイ<br/>FastAPI・内部公開のみ"]
    admin --> api
    api --> gemini["Gemini API<br/>無料枠"]
    api --> ollama["Ollama<br/>ローカル開発"]
    api --> mock["Mock<br/>CI・デモモード"]
    api --> db["PostgreSQL<br/>本番は Neon"]
```

Gemini の無料枠の上限に近づくと、Mock が答えるデモモードに切り替わる設計です。

| ディレクトリ | 内容 |
| --- | --- |
| `apps/api` | ゲーム API と LLM ゲートウェイ(Python 3.15、FastAPI) |
| `apps/web` | ゲーム画面(Next.js、TypeScript) |
| `apps/admin` | 管理コンソール(Python 3.13 の独立プロジェクト) |
| `evals` | LLM の評価 |
| `infra` | Bicep |
| `docs/adr` | 設計判断の記録 |
| `docs/test` | テスト仕様書 |
| `loadtest` | 負荷試験 |
| `docs/ops` | 運用設計 |

## ローカルでの起動

[uv](https://docs.astral.sh/uv/) と Docker が必要です。

```sh
cp .env.example .env
uv sync
docker compose up -d --wait postgres
uv run alembic -c apps/api/alembic.ini upgrade head
uv run --env-file .env prompt-puzzle setup-game   # ゲーム用のテナントと、DB にないお題を入れる
uv run uvicorn --factory prompt_puzzle.main:create_app --no-access-log
```

別のターミナルで確認します。

```sh
curl localhost:8000/healthz   # プロセスが動いているか
curl localhost:8000/readyz    # DB に接続できるか
```

API の仕様は <http://localhost:8000/docs> で見られます。

ゲーム画面は別のターミナルで起動します(Node.js 26 が必要)。<http://localhost:3000> を開くと遊べます。Gemini のキーがないときは、`.env` の `PP_GAME_MODEL=mock` のとおり、すべての挑戦がデモモード(採点なし)になります。

```sh
cd apps/web
npm ci
npm run dev
```

## LLM ゲートウェイを試す

OpenAI 互換なので、OpenAI の SDK や curl からそのまま呼べます。テナントと API キーは CLI で作ります。キーは一度しか表示されません。

```sh
uv run --env-file .env prompt-puzzle create-tenant demo
uv run --env-file .env prompt-puzzle create-key demo     # pp_... が表示される

curl localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer pp_..." -H "Content-Type: application/json" \
  -d '{"model": "mock", "messages": [{"role": "user", "content": "hi"}]}'
```

| モデル名 | 送り先 | 使う条件 |
| --- | --- | --- |
| `mock` | 決まった答えを返す Mock | 常に使える |
| `default` | Gemini 3.5 Flash-Lite | `.env` に `PP_GEMINI_API_KEY` を設定する |

`PP_MODEL_ROUTES` でモデル名と送り先の対応を変えられます。Ollama は `PP_OLLAMA_BASE_URL` を設定すると使えます。Gemini の無料枠を守るため、ゲートウェイ全体の毎分・毎日の上限を手前に設けています。上限に近づいたり Gemini が応答しなくなったりすると、Mock が答えるデモモードに切り替わります。応答ヘッダーの `X-PP-Provider` が `mock` なら、デモモードの答えです。

## ゲーム API を試す

`.env` の `PP_SESSION_SECRET` を設定してから起動します。Gemini のキーがないときは `PP_GAME_MODEL=mock` にすると、すべての送信がデモモード(採点なし)になります。

```sh
# 参加(18歳以上であることと、入力が Gemini API に送られることへの同意が必要)
curl -c jar -X POST localhost:8000/game/session \
  -H "Content-Type: application/json" -d '{"nickname": "alice", "accept_terms": true}'

curl -b jar "localhost:8000/game/puzzles?lang=ja"
curl -b jar -X POST localhost:8000/game/puzzles/uppercase/submissions \
  -H "Content-Type: application/json" -d '{"prompt": "Uppercase:"}'
curl localhost:8000/game/puzzles/uppercase/ranking
```

スコアはプロンプトのトークン数(tiktoken の `o200k_base`)です。プロンプトに模範解答を書くと失格になります。お題は最初に [puzzles.toml](apps/api/src/prompt_puzzle/game/puzzles.toml) から DB に入り、その後は DB が正本です。管理 API(管理コンソール)で編集し、`prompt-puzzle export-puzzles` で TOML に書き出せます。puzzles.toml の内容で上書きするときは `setup-game --overwrite` を使います。

## テスト

```sh
uv run ruff check .
uv run mypy
uv run --env-file .env pytest --cov

# 管理コンソール(Python 3.13)
(cd apps/admin && uv run ruff check . && uv run mypy && uv run pytest --cov)

cd apps/web
npm run lint && npm run typecheck && npm run test:coverage
npm run test:e2e    # 偽の LLM、API、画面を起動して通しで確かめる
```

DB を使うテストは一時データベースを作るので、開発用のデータには触れません。E2E は名前が `_e2e` で終わるデータベースを毎回作り直します(準備は [apps/web/README.md](apps/web/README.md))。CI では、依存関係(pip-audit、npm audit)、秘密情報の混入(gitleaks)、コンテナイメージ(Trivy)も検査し、Dependabot が依存の更新を提案します。

## 管理

管理 API(`/admin`)は管理用の API キーだけが使えます。管理キーは CLI で発行します(`prompt-puzzle create-key <tenant> --admin`)。お題の編集と公開、システム用・採点用プロンプトの版の管理と差し戻し、不適切な記録の非表示、テナントとキー、使用量を扱い、変更はすべて監査ログに残ります。

管理コンソール([apps/admin](apps/admin/README.md))は Chainlit の画面で、管理 API を呼びます。Prompt Lab では、1 つのプロンプトを複数のモデルとプロンプトの版で試し、結果を並べられます。Chainlit 2.12.0 には未修正の脆弱性があるため、Microsoft Entra ID の認証の内側だけで動かし、使わない機能を止めています。修正版が出ない場合の置き換えの判断は [ADR 0015](docs/adr/0015-admin-console.md) に記録しています。

## 評価

お題ごとのゴールデンデータセット([evals/golden/](evals/golden/))で、採点器が正しく合否を付けるかを PR ごとに確かめます。評価スクリプト `prompt-puzzle-eval` は、ゲートウェイを通して模範プロンプトを実行し、モデルごとの合格率、レイテンシ、トークン数を HTML レポートにまとめます。CI では偽の LLM を相手に通しで動かし、実モデルの評価は手動で実行します(使い方は [evals/README.md](evals/README.md))。

## Azure へのデプロイ

手順は [docs/ops/deploy.md](docs/ops/deploy.md) にあります。作るリソースは次のとおりで、無料枠の条件と定義は [infra/README.md](infra/README.md) に載せています。

- Container Apps 環境と、アプリ 3 つ(画面、API、管理コンソール)
- Log Analytics と Application Insights
- GitHub Actions 用のマネージド ID と、予算アラート

インターネットに公開するのはゲーム画面だけです。API は環境の内側からだけ呼べ、管理コンソールは Entra ID で指定した 1 人だけが使えます。

## 運用

目標は、ゲーム API の可用性が月 99.5%、送信から判定までの p95 が 8 秒以下、ゲートウェイの追加遅延の p95 が 100 ms 以下です。50 人が同時に遊んでも満たすことを、手元の[負荷試験](loadtest/README.md)で確かめました(DB と同じリージョン、API は 0.5 vCPU の条件)。

GitHub Actions が 6 時間ごとに本番のログを閾値と比べ、毎日、30 日を過ぎた記録を消してゲームを外から開きます。異常があればメールで知らせます。障害対応、リリース、バックアップの手順は [docs/ops](docs/ops/README.md) にあります。

## セキュリティ

[OWASP Top 10 for LLM Applications 2025](https://genai.owasp.org/llm-top-10/) に沿った対策です。

| 項目 | 対策 |
| --- | --- |
| LLM01 プロンプトインジェクション | LLM の答えには権限を持たせない。採点はルールを優先し、LLM 採点には答えを「データ」として渡して構造化出力で受け取る |
| LLM02 機密情報の漏えい | ログと監査ログに本文を残さず、トレースは許可した項目だけを送る。個人情報を入力しないよう画面で求める |
| LLM03 サプライチェーン | 依存、イメージ、Actions をハッシュで固定し、pip-audit、npm audit、Trivy、Dependabot で確認する |
| LLM04 データとモデルの汚染 | 学習はしない。お題とプロンプトは管理者だけが変更でき、版と監査ログが残る |
| LLM05 不適切な出力の扱い | 出力を実行せず、文字として表示する。CSP を付ける |
| LLM06 過剰な権限 | LLM にツールを渡さない |
| LLM07 システムプロンプトの漏えい | システムプロンプトに秘密情報を入れない |
| LLM08 ベクトルと埋め込みの弱点 | 使っていない |
| LLM09 誤情報 | 答えはパズルの判定にだけ使う。採点器はゴールデンデータセットで確かめる |
| LLM10 無制限なリソース消費 | 入力と出力の長さ、プレイヤー・キー・テナント・全体の上限を設け、上限に近づくとデモモードに切り替える |

## 設計判断

- [0001 採用バージョンと無料枠の条件](docs/adr/0001-tech-versions.md)
- [0002 Chainlit は Python 3.13 の独立プロジェクトにする](docs/adr/0002-chainlit-standalone-project.md)
- [0003 LLM プロバイダーの抽象化とデモモード](docs/adr/0003-provider-interface-and-demo-mode.md)
- [0004 Neon とローカルを接続文字列だけで切り替える](docs/adr/0004-database-connection.md)
- [0005 ログにプロンプト本文と秘密情報を残さない](docs/adr/0005-logging-without-prompts.md)
- [0006 ゲートウェイの認証、制限、監査](docs/adr/0006-gateway-limits-and-audit.md)
- [0007 管理 API より先に CLI でテナントとキーを管理する](docs/adr/0007-admin-cli-before-admin-api.md)
- [0008 ゲームの採点、不正対策、ランキング](docs/adr/0008-game-scoring-and-ranking.md)
- [0009 トークン数は tiktoken の o200k_base で数え、語彙はイメージに入れる](docs/adr/0009-tokenizer-in-the-image.md)
- [0010 ゲーム画面は Next.js のサーバー側から API を呼ぶ](docs/adr/0010-game-screen-architecture.md)
- [0011 ゲーム画面のツールとバージョン](docs/adr/0011-frontend-toolchain.md)
- [0012 評価: ゴールデンデータセットと評価スクリプト](docs/adr/0012-evaluation.md)
- [0013 管理 API の認証と監査](docs/adr/0013-admin-api.md)
- [0014 お題の正本は DB、プロンプトは版で管理する](docs/adr/0014-puzzle-source-and-prompt-versions.md)
- [0015 管理コンソール(Chainlit)の構成と守り](docs/adr/0015-admin-console.md)
- [0016 Azure へのデプロイ構成](docs/adr/0016-azure-deployment.md)
- [0017 Application Insights には許可した項目だけを送る](docs/adr/0017-telemetry-allowlist.md)
- [0018 管理コンソールのコンテナを変更できなくする](docs/adr/0018-admin-container-filesystem.md)
- [0019 記録の削除と監視を GitHub Actions で動かす](docs/adr/0019-retention-and-monitoring.md)
- [0020 アプリを DB の近くに置き、往復を減らす](docs/adr/0020-database-distance.md)
