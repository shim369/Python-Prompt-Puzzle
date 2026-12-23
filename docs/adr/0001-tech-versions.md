# 0001. 採用バージョンと無料枠の条件

- 状態: 採用
- 調査日: 2026-12-18

## 背景

運用費 0 円で公開するため、各サービスの無料枠が設計の制約になる。ライブラリは最新安定版を使い、既知の脆弱性がないことを確認してから採用する。

## 決定

Python 3.15 を採用する。主要な依存は 3.15.3 で、すべてビルド済み wheel から導入でき、import も通った。3.14 に下げる必要はない。

| 対象 | 最新安定版 | 使う場所 |
| --- | --- | --- |
| Python | 3.15.3 | Docker イメージ、CI(`.python-version` は `3.15`) |
| uv | 0.14.0 | Docker イメージ、CI |
| FastAPI | 0.168.3 | api |
| Pydantic | 2.14.4 | api |
| SQLAlchemy | 2.1.10 | api |
| Alembic | 1.20.1 | api |
| openai | 3.76.1 | api(フェーズ2、2026-12-24 時点) |
| tiktoken | 0.14.0 | フェーズ3で追加 |
| Chainlit | 2.12.0 | フェーズ6で追加([0002](0002-chainlit-standalone-project.md)) |
| Next.js | 16.5.3 | フェーズ4で追加 |
| PostgreSQL | 18.7 | ローカルと CI |

正確な版は `uv.lock` が正本。使っていない依存は、使うフェーズまで追加しない。

## 脆弱性

Chainlit 以外は、上の Python と npm のパッケージについて OSV に既知の脆弱性の登録はなかった。`uv.lock` 全体は CI の pip-audit で継続して確認する。

Chainlit は 2.12.0 が最新のままで、次の 2 件に修正版がない。OSV をバージョン指定で検索しても 2.12.0 は該当なしと返るため、**pip-audit が通っても安全とは言えない**。

| CVE | 内容 |
| --- | --- |
| CVE-2026-86099 | 未認証で socket.io の sessionId からパスをたどり、ディレクトリを削除できる |
| CVE-2026-120492 | MCP の `allowed_urls` をすり抜ける SSRF |

## 無料枠

### Gemini API

| 項目 | 確認した内容 |
| --- | --- |
| 無料で使えるテキスト生成モデルの例 | Gemini 3.5 Flash-Lite(安定版 `gemini-3.5-flash-lite`。採用)、Gemini 4 Hydrogen、3.8 Flash、3.6 Flash、3.1 Flash-Lite、2.5 Flash-Lite |
| 無料枠がないモデルの例 | Gemini 4 Carbon、4 Neon、3.1 Pro Preview |
| 上限の単位 | 毎分リクエスト数、毎分入力トークン数、1 日リクエスト数。API キー単位ではなくプロジェクト単位 |
| 1 日の区切り | 太平洋時間の 0 時 |
| 上限の数値 | 上記テキスト生成モデルの値は公式文書に載っておらず、AI Studio の画面で確認する。記載値は保証されない |
| 入力の扱い | 入力と出力は Google の製品改善に使われ、人が読む場合がある。機密情報や個人情報は送れない |
| 利用者の制限 | 18 歳未満向け、または 18 歳未満が利用しそうなサービスでは使えない。欧州経済領域、スイス、英国の利用者には有料版だけを使える |

OpenAI 互換エンドポイントは `https://generativelanguage.googleapis.com/v1beta/openai/`。公式文書に、ストリーミング、`stream_options.include_usage`、構造化出力(`response_format`)の例がある。互換機能はベータ扱い。

思考の量は `reasoning_effort` で調整する。`none` で無効にできるのは 2.5 系だけで、3 系と 4 系では無効にできない。短い `max_tokens` が思考だけで尽きないか、フェーズ2で実際に確かめる。

### Neon 無料プラン(プロジェクトあたり)

| 項目 | 上限 | 超えたとき |
| --- | --- | --- |
| 計算時間 | 月 100 CU 時間(0.25 CU で約 400 時間) | 翌月まで停止 |
| 保存容量 | 1 GB | 容量が増える書き込みが失敗 |
| 外向き通信 | 月 5 GB | 翌月まで停止 |

5 分間使われないと停止し、この動作は無効にできない。超過分の請求はない。

### Azure Container Apps(サブスクリプションあたり)

月 180,000 vCPU 秒、360,000 GiB 秒、200 万リクエストまで無料。0.25 vCPU / 0.5 GiB のレプリカ 1 個で約 200 時間にあたる。ゼロ台のときは課金されない。超過分は課金される。

## 代替案

- **Python 3.14**: 互換性は高いが、3.15 で問題が出ておらず、サポート期間も短い。
- **無料枠の上限値をコードに固定する**: 予告なく変わりうるため採らない。設定値として外から与える。

## 出典

- [Gemini API 料金](https://ai.google.dev/gemini-api/docs/pricing)、[レート制限](https://ai.google.dev/gemini-api/docs/rate-limits)、[追加利用規約](https://ai.google.dev/gemini-api/terms)、[OpenAI 互換](https://ai.google.dev/gemini-api/docs/openai)
- [Neon 無料プランの上限](https://neon.com/faqs/free-plan-limits-and-quotas)
- [Azure Container Apps の課金](https://learn.microsoft.com/azure/container-apps/billing)
- [OSV](https://osv.dev/)、[PyPI](https://pypi.org/)
