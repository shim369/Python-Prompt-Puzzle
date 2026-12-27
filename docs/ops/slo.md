# SLO と監視

## 目標

| 項目 | 目標 | 測り方 |
| --- | --- | --- |
| ゲーム API の可用性 | 月 99.5% | 5xx 以外の応答の割合。`/healthz` と `/readyz` は除く |
| ゲートウェイの追加遅延 | p95 100 ms 以下 | 負荷試験で Mock を呼んだときの応答時間 |
| 送信から判定まで | p95 8 秒以下 | `/submissions` の処理時間 |
| 同時プレイヤー | 50 人で上の 3 つを満たす | [負荷試験](../../loadtest/README.md) |

可用性は API に届いたリクエストだけから計算します。API に届かない障害は毎日の外形確認でしか見つからないため、最長で約 1 日気づけません。0 台からの起動待ちは、API の処理時間に含まれません。

デモモードの応答は成功として数えます。ゲームを止めないための設計どおりの動作だからです。ただし、頻度は別に監視します。

## アラートの閾値

[slo_check.py](../../infra/monitor/slo_check.py) が 6 時間ごとに調べます。対応は[障害対応手順書](runbook.md)にあります。

| 項目 | 期間 | 知らせる条件 | 対応 |
| --- | --- | --- | --- |
| サーバーエラー(5xx) | 6 時間 | 5 件以上、かつ 2% 以上 | [エラー](runbook.md#エラーが増えたゲームが開かない) |
| 送信の p95 | 6 時間 | 8,000 ms 超(5 件以上のとき) | [遅い](runbook.md#判定が遅い) |
| 上流の 429 | 6 時間 | 5 件以上 | [上流](runbook.md#上流geminiの-429停止) |
| 上流のそのほかの失敗 | 6 時間 | 5 件以上 | 同上 |
| 無料枠の上限到達 | 6 時間 | 1 件以上 | [上限](runbook.md#無料枠の上限に達した) |
| エラーログ | 6 時間 | 1 件以上 | [エラー](runbook.md#エラーが増えたゲームが開かない) |
| DB に接続できない | 6 時間 | 5 件以上 | [DB](runbook.md#db-に接続できない) |
| ゲームのトークン消費 | 24 時間 | 400,000 以上(全体上限の 80%) | [上限](runbook.md#無料枠の上限に達した) |
| ログの量 | 24 時間 | 80 MB 以上(日次上限の 80%) | [ログ](runbook.md#ログが多すぎる) |
| DB の容量 | 毎日 | 800 MB 超(無料枠は 1 GB) | [容量](runbook.md#db-の容量が増えた) |
| 外からの確認 | 毎日 | ゲームにお題が出ない、API に外から届く、管理コンソールがサインインを求めない | [エラー](runbook.md#エラーが増えたゲームが開かない)、[露出](runbook.md#api-や管理コンソールが外から見える) |
| 予算 | 随時 | 月 100 円の 10% と 100%(Azure からメール) | [費用](runbook.md#費用が発生した) |

件数が少ないと割合や p95 はぶれるので、最低件数を設けています。

## 手で調べる

```sh
gh workflow run operations.yml -f job=logs    # 今すぐ閾値と比べる
gh run list --workflow operations.yml
```

ログは Azure Portal の Log Analytics `prompt-puzzle-logs` で検索します。1 か月の可用性は次で求めます。ログの保持は 30 日です。

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(30d) and ContainerAppName_s == 'prompt-puzzle-api'
| extend r = parse_json(Log_s)
| where r.event == 'http_request' and r.path !in ('/healthz', '/readyz')
| summarize availability = 100.0 * countif(toint(r.status) < 500) / count(), requests = count()
```
