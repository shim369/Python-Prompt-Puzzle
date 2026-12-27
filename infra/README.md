# インフラ

Azure の構成を Bicep で定義します。手順は [docs/ops/deploy.md](../docs/ops/deploy.md)、判断の理由は [ADR 0016](../docs/adr/0016-azure-deployment.md) にあります。

## 作るリソース

| リソース | 用途 | 費用 |
| --- | --- | --- |
| Container Apps 環境(従量課金プラン) | アプリの置き場所 | 管理費なし(専用プロファイルと自前のネットワークを使わない) |
| Container App × 3 | 画面(公開)、API(内部のみ)、管理コンソール(Entra ID 必須) | 月 180,000 vCPU 秒、360,000 GiB 秒、200 万リクエストまで無料。0 台なら使用料なし |
| Log Analytics | ログとトレースの保存 | 月 5 GB まで無料。日次上限 0.1 GB、保持 30 日 |
| Application Insights | リクエストの記録 | Log Analytics の取り込み量に含まれる |
| マネージド ID | GitHub Actions のサインイン | 無料 |
| 予算 | 月 100 円の 10% と 100% で通知 | 公式文書に課金の記載なし |

アプリはデータベースと同じシンガポール、ログは東日本に置きます([ADR 0020](../docs/adr/0020-database-distance.md))。API は 0.5 vCPU / 1 GiB、ほかは 0.25 vCPU / 0.5 GiB です。ゲームを開いている時間が月に約 66 時間を超えると、無料枠を使い切ります。毎日の確認が使うのは、その 1 割ほどの見込みです。

無料枠はサブスクリプション全体の合計です。Container Registry、Key Vault、データベース、Azure OpenAI は作りません。

## ファイル

| ファイル | 内容 |
| --- | --- |
| `bootstrap.bicep` | 最初に 1 回だけ。リソースグループ、デプロイ用の ID、予算 |
| `main.bicep` | アプリと監視。デプロイのたびに適用 |
| `main.bicepparam` | 環境変数から値を渡す。秘密情報は書かない |
| `modules/admin.bicep` | 管理コンソール。認証を設定してから外部に開く |
| `check-resources.sh` | 上の表にない種類のリソースがあれば失敗する(CI) |
| `smoke-test.sh` | デプロイ後と毎日、外から確かめる |
| `monitor/slo_check.py` | 本番のログを SLO の閾値と比べる([docs/ops/slo.md](../docs/ops/slo.md)) |

## 検証

Bicep CLI が必要です。Azure には接続しません。

```sh
bicep lint infra/main.bicep && bicep lint infra/bootstrap.bicep
bash infra/check-resources.sh
```
