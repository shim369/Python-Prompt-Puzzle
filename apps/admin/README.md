# 管理コンソール(Prompt Lab)

運営者向けの画面です。Chainlit で作り、お題、プロンプトの版、テナントと API キー、使用量を管理 API 経由で扱います。Python 3.13 の独立した uv プロジェクトで、ルートのワークスペースには入れません([ADR 0002](../../docs/adr/0002-chainlit-standalone-project.md))。

Chainlit 2.12.0 には未修正の脆弱性があります。インターネットに公開せず、Microsoft Entra ID の認証の内側だけで動かします。使わない機能は止めてあります([ADR 0015](../../docs/adr/0015-admin-console.md))。

## ローカルでの起動

先にルートで API を起動し、管理キーを発行します。

```sh
# リポジトリのルートで
uv run --env-file .env prompt-puzzle create-tenant console --requests-per-minute 30
uv run --env-file .env prompt-puzzle create-key console --name local-console --admin --expires-in-days 7
```

```sh
cd apps/admin
cp .env.example .env      # PP_ADMIN_API_KEY に上のキー、CHAINLIT_AUTH_SECRET に乱数を入れる
uv sync
uv run --env-file .env chainlit run app.py --host 127.0.0.1 --port 8001 --headless
```

http://localhost:8001 を開くと、`PP_ADMIN_LOCAL_OPERATOR` の名前でサインインします。Azure では Entra ID のサインイン名が使われます。

## できること

`/` を入力するとコマンドの一覧が出ます。`/help` で一覧を表示します。

| 用途 | コマンド |
| --- | --- |
| お題 | `/puzzles`、`/show <slug>`、`/new`、`/edit <slug>`、`/publish`、`/unpublish`、`/delete` |
| プロンプトの版 | `/prompts <slug> <system\|judge>`、`/diff`、`/prompt`、`/restore` |
| Prompt Lab | `/draft <slug> <system\|judge>`、`/lab <slug> models=default,mock system=current,draft judge=1` |
| 記録の非表示 | `/players [ニックネーム]`、`/hide <player-id>`、`/unhide <player-id>` |
| テナントとキー | `/tenants`、`/tenant-new`、`/tenant-enable`、`/tenant-disable`、`/keys`、`/key-new`、`/revoke` |
| 使用量と監査 | `/usage [日数]`、`/audit` |

- お題は TOML で編集します。`/edit` が表示した内容を直して送り返します。
- 変わったプロンプトは新しい版になり、次の挑戦から使われます。
- 不適切なニックネームは `/players` で探し、`/hide` でそのプレイヤーの記録をすべてのランキングから外します。`/unhide` で戻せます。
- 削除、テナントの停止、キーの失効は、実行前に確認します。
- Prompt Lab はゲームと同じ採点をゲートウェイ経由で行い、結果を挑戦として記録しません。コンソールのテナントの制限と、Gemini の無料枠を使います。

## テスト

```sh
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
```
