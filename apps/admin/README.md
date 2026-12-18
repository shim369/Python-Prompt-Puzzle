# 管理コンソール(Prompt Lab)

フェーズ6で、Chainlit を使って作る。

Python 3.13 の独立した uv プロジェクトとし、ルートのワークスペースには入れない([ADR 0002](../../docs/adr/0002-chainlit-standalone-project.md))。未修正の脆弱性があるため、Microsoft Entra ID の認証の内側だけで動かし、MCP とファイルアップロードは無効にする。
