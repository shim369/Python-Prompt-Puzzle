# CLAUDE.md

仕様は docs/requirements.md を参照し、作業前に該当セクションを読む。

- 仕様の正本。指示なしに書き換えない。変更が必要なら、変更案を報告に含める
- git 管理外。コミットしない

## 進め方

- フェーズごとに作業し、終わったら止まって報告する。指示なしに次のフェーズへ進まない
- 判断が分かれることは作り込まず、報告の中で質問する
- 設計上の判断をしたら docs/adr/ に短い ADR(背景、決定、理由、代替案)を書く
- README は英語の README.md が主、日本語の README.ja.md が副。変えるときは両方をそろえる
- コミットは小さく、英語の Conventional Commits 形式にする

## 守ること

- 運用費は 0 円。有料になりうるリソースは作らない。無料枠の条件は docs/adr/0001
- パッケージ管理は uv だけ。依存を変えたら uv.lock も更新する。pip は使わない
- apps/web(Next.js)だけは npm。バージョンを固定し、package-lock.json も更新する(docs/adr/0011)
- ゲーム API はブラウザに公開しない。画面からは Next.js のサーバー側で呼ぶ(docs/adr/0010)
- 秘密情報をコード、テスト、ログ、コミットに入れない
- ログの値は必ずキーワード引数で渡す。文章に埋め込むと伏せ字が効かない(docs/adr/0005)
- 外部 LLM を呼ぶプロバイダーは必ず `QuotaGuardedProvider` で包む(docs/adr/0003)
- LLM の呼び出しは、ゲームからも必ず `GatewayService` を通す。制限と監査ログがここで掛かる(docs/adr/0006)
- トレースに送る項目は `ALLOWED_ATTRIBUTES` に足したものだけ(docs/adr/0017)
- 管理コンソールは、認証を設定する前に外部へ公開しない。Azure で `PP_ADMIN_LOCAL_OPERATOR` を設定しない(docs/adr/0016)
- DB の接続先は `PP_DATABASE_URL` だけで切り替える。外部ホストでは TLS 必須(docs/adr/0004)
- 外部 API を呼ぶテストには `external` マーカーを付ける。CI では実行しない
- 全関数に型ヒントを付け、mypy strict を通す
- 外部からの入力は Pydantic で検証し、長さの上限を設ける
- apps/admin(Chainlit)は Python 3.13 の独立プロジェクト。ワークスペースに入れない(docs/adr/0002)

## コマンド

リポジトリのルートで実行する。

```sh
uv sync                                   # 依存の導入
docker compose up -d --wait postgres      # DB の起動
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run --env-file .env pytest --cov       # .env がないと DB のテストはスキップされる
uv run alembic -c apps/api/alembic.ini upgrade head
uv run alembic -c apps/api/alembic.ini revision --autogenerate --rev-id 0004 -m "describe the change"
uv run uvicorn --factory prompt_puzzle.main:create_app --reload --no-access-log
uv run --env-file .env prompt-puzzle --help   # テナントと API キーの管理
uv run --env-file .env prompt-puzzle setup-game   # ゲームのテナントと、DB にないお題を追加(上書きは --overwrite)
uv run --env-file .env prompt-puzzle export-puzzles   # DB のお題を TOML で書き出す(DB が正本、docs/adr/0014)
uv run --env-file .env pytest -m external     # 実際の Gemini を呼ぶテスト。CI では実行しない
PP_EVAL_API_KEY=... uv run prompt-puzzle-eval run   # ゲートウェイ経由の評価。API を先に起動(evals/README.md)
bash loadtest/run.sh 2 60 0.5              # 負荷試験。外部は呼ばない(DB までの往復 ms、秒数、vCPU)
docker build -f apps/api/Dockerfile -t prompt-puzzle-api .
bicep lint infra/main.bicep && bash infra/check-resources.sh   # Azure には接続しない。デプロイは docs/ops/deploy.md
```

管理コンソールは apps/admin で実行する(Python 3.13 の独立プロジェクト)。

```sh
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest --cov
uv run --env-file .env chainlit run app.py --host 127.0.0.1 --port 8001 --headless   # 先に API を起動
docker build -t prompt-puzzle-admin .
```

ゲーム画面は apps/web で実行する(Node.js 26)。

```sh
npm ci
npm run dev                               # http://localhost:3000(先に API を起動)
npm run lint && npm run typecheck
npm run test:coverage                     # Vitest
npm run demo:record                       # README のデモ動画を撮る
npm run test:e2e                          # Playwright。偽の LLM と API も起動する
docker build -t prompt-puzzle-web .
```
