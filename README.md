# Python-Prompt-Puzzle

構成は業務の LLMaaS(マルチテナント、計測、評価、運用設計)と同じです。OpenAI 互換のゲートウェイにテナント管理、レート制限、トークン計測を集め、その上で小さなゲームを動かします。

ゲームは、できるだけ短いプロンプトで LLM に正解させるパズルです。正解したプロンプトのうち、トークン数が少ないものほど上位になります。

## 現在の状態

全8フェーズのうち、フェーズ1(土台)まで実装しています。まだ遊べません。

| フェーズ | 内容 | 状態 |
| --- | --- | --- |
| 1 | 土台(API の骨組み、DB、ログ、CI) | 完了 |
| 2 | LLM ゲートウェイ | 未着手 |
| 3 | ゲーム API と採点 | 未着手 |
| 4 | ゲーム画面 | 未着手 |
| 5 | LLM の評価 | 未着手 |
| 6 | 管理コンソール | 未着手 |
| 7 | Azure へのデプロイ | 未着手 |
| 8 | 運用設計 | 未着手 |

## 完成時の構成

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
| `apps/web` | ゲーム画面 |
| `apps/admin` | 管理コンソール(Python 3.13 の独立プロジェクト) |
| `evals` | LLM の評価 |
| `infra` | Bicep |
| `docs/adr` | 設計判断の記録 |
| `docs/test` | テスト仕様書 |
| `docs/ops` | 運用設計 |

## ローカルでの起動

[uv](https://docs.astral.sh/uv/) と Docker が必要です。

```sh
cp .env.example .env
uv sync
docker compose up -d --wait postgres
uv run alembic -c apps/api/alembic.ini upgrade head
uv run uvicorn --factory prompt_puzzle.main:create_app --no-access-log
```

別のターミナルで確認します。

```sh
curl localhost:8000/healthz   # プロセスが動いているか
curl localhost:8000/readyz    # DB に接続できるか
```

API の仕様は <http://localhost:8000/docs> で見られます。

## テスト

```sh
uv run ruff check .
uv run mypy
uv run --env-file .env pytest --cov
```

DB を使うテストは一時データベースを作るので、開発用のデータには触れません。CI では、依存関係(pip-audit)、秘密情報の混入(gitleaks)、コンテナイメージ(Trivy)も検査します。

## 設計判断

- [0001 採用バージョンと無料枠の条件](docs/adr/0001-tech-versions.md)
- [0002 Chainlit は Python 3.13 の独立プロジェクトにする](docs/adr/0002-chainlit-standalone-project.md)
- [0003 LLM プロバイダーの抽象化とデモモード](docs/adr/0003-provider-interface-and-demo-mode.md)
- [0004 Neon とローカルを接続文字列だけで切り替える](docs/adr/0004-database-connection.md)
- [0005 ログにプロンプト本文と秘密情報を残さない](docs/adr/0005-logging-without-prompts.md)
