# 0017. Application Insights には許可した項目だけを送る

- 状態: 採用

## 背景

ログではプロンプト本文と秘密情報を伏せている([0005](0005-logging-without-prompts.md))。トレースにも同じ保証が要る。要件は Azure Monitor OpenTelemetry Distro を挙げているが、その既定の動作では次のものが送られる。

- ログの伏せ字の処理を通る前のレコード
- 例外の文章(イベントと状態の説明)。利用者の入力を含みうる
- クエリ文字列つきの URL、接続元、User-Agent

## 決定

- Distro が内部で使う `azure-monitor-opentelemetry-exporter` と、FastAPI の計装を直接使う。
- 送信直前の `AllowlistExporter` で、メソッド、ルート、状態コード、リクエスト ID 以外の属性と、すべてのイベントを捨てる。
- ログは送らない。標準出力の伏せ字済みログを Container Apps が Log Analytics に集める。リクエスト ID で突き合わせる。
- 既定で半分を抽出し(`PP_TRACE_SAMPLE_RATIO`)、`/healthz` と `/readyz` は除く。Log Analytics の日次上限は 0.1 GB(無料は月 5 GB まで)。
- `PP_APPLICATIONINSIGHTS_CONNECTION_STRING` がなければ何も送らない。

## 理由

除外リストは、ライブラリの更新で項目が増えると漏れる。許可リストなら、増えた項目は送られない。

## 代替案

- **Distro と SpanProcessor**: 終了したスパンは公開 API では書き換えられない。
- **上流の LLM 呼び出しのトレース**: 遅延と結果は監査ログにあるため、今は加えない。

## 影響

エクスポーターはベータ版(1.0.0b61)。Distro も同じものに依存している。
