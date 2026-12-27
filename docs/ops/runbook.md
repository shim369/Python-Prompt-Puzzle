# 障害対応手順書

最初に、何が起きているかを確かめます。

```sh
gh run list --workflow operations.yml --limit 5    # 失敗した実行を選び、概要の表を見る
az containerapp logs show -g rg-prompt-puzzle -n prompt-puzzle-api --tail 100
```

直前にデプロイしていたら、原因を調べる前に[前の版に戻します](release.md#前の版に戻す)。

シークレットを変えたら、`gh workflow run deploy.yml --ref main` で配置するまで本番には反映されません。

## 上流(Gemini)の 429・停止

**自動で起きること**: 5xx と接続失敗は 1 回だけ再試行し、だめなら Mock に切り替えます。429 は再試行しません。プレイヤーにはデモモードと表示され、採点とランキングへの登録はされません。

1. ログの `demo_mode` の `reason` を見る。`rate_limited` は 429、それ以外は停止や認証の失敗。
2. 429 なら、Google AI Studio で今の無料枠を確かめる。枠が下がっていたら、`infra/main.bicep` の API の環境変数に `PP_GEMINI_REQUESTS_PER_MINUTE` などを足し、枠より低い値にして配置する。
3. 停止なら、Google の障害情報を見て待つ。復旧すれば次の送信から自動で戻る。
4. 認証の失敗なら、キーが無効になっていないか確かめ、[再発行](#api-キーや接続文字列が漏れた)する。

## 無料枠の上限に達した

**自動で起きること**: ゲートウェイの上限(毎分 10 回、1 日 200 回、1 日 500,000 トークン)に達すると、Gemini を呼ばずにデモモードになります。料金はかかりません。

1. 管理コンソールの `/usage` で、使っているテナントを確かめる。
2. 毎分の上限なら、次の分に戻る。1 日の上限なら、米国太平洋時間の 0 時(日本時間の 16 時か 17 時)まで待つ。
3. ゲーム以外のテナントが使い切っていたら、そのキーを失効するか、テナントを停止する。
4. 一部のプレイヤーが使い切っていたら、`PP_PLAYER_TOKENS_PER_DAY` を下げて配置する。

請求先アカウントを紐づけて枠を増やしてはいけません(費用 0 円の条件)。

## API キーや接続文字列が漏れた

**先に失効し、後から原因を調べます。** 止まる範囲より、使われ続ける被害を優先して防ぎます。

| 漏れたもの | 失効 | 再発行 |
| --- | --- | --- |
| ゲートウェイのキー(`pp_...`) | 管理コンソールの `/revoke`、または `prompt-puzzle revoke-key <prefix>` | `prompt-puzzle create-key <tenant>` |
| 管理キー | 同上 | [deploy.md の手順 4](deploy.md#4-管理コンソール)のキー発行だけを行う。テナントは作り直さない |
| Gemini のキー | Google AI Studio で削除 | 新しいキーを `gh secret set PP_GEMINI_API_KEY` |
| DB の接続文字列 | Neon でロールのパスワードをリセット | 新しい文字列を `gh secret set PP_DATABASE_URL` |
| `GHCR_PULL_TOKEN` | GitHub の設定で削除 | 新しいトークンを `gh secret set GHCR_PULL_TOKEN` |
| `PP_SESSION_SECRET` | 値を替えると、今の署名がすべて無効になる | `openssl rand -hex 32 \| gh secret set PP_SESSION_SECRET`。全プレイヤーが参加し直しになる |
| `CHAINLIT_AUTH_SECRET` | 同上 | `openssl rand -hex 32 \| gh secret set CHAINLIT_AUTH_SECRET` |

1. 表のとおりに失効と再発行をし、配置する。
2. ゲームを 1 回遊び、管理コンソールで `/puzzles` を実行して、動くことを確かめる。
3. 漏れていた間の使われ方を調べる。ゲートウェイのキーは管理コンソールの `/usage`、管理キーは `/audit` で見る。
4. コミットに入っていたら、履歴を消しても漏れたものとして扱う。

Gemini のキーをすぐに用意できないときは、`gh secret delete PP_GEMINI_API_KEY` のあと配置すると、全体がデモモードで動きます。

## DB に接続できない

**影響**: `/readyz` が 503 を返し、お題、送信、管理のすべてが使えません。

1. Neon の管理画面で状態を見る。5 分使われないと停止し、次の接続で自動的に再開する。数秒の失敗なら対応は要らない。
2. 「計算時間」と「外向き通信」が月の上限に達していないか確かめる。達していたら翌月まで止まる。急ぐときは、[バックアップ](backup.md)を別の無料プロジェクトに復元して `PP_DATABASE_URL` を替える。
3. Neon 全体の障害なら、[Neon の状態ページ](https://neonstatus.com/)を見て待つ。
4. 認証の失敗なら、パスワードを変えていないか確かめ、`PP_DATABASE_URL` を登録し直して配置する。
5. Neon は動いているのに API だけがつながらなければ、API を再起動する。

```sh
rev=$(az containerapp revision list -g rg-prompt-puzzle -n prompt-puzzle-api --query "[?properties.active] | [0].name" -o tsv)
az containerapp revision restart -g rg-prompt-puzzle -n prompt-puzzle-api --revision "$rev"
```

## デプロイに失敗した

| 失敗した場所 | 本番の状態 | 対応 |
| --- | --- | --- |
| `images` | 変わっていない | `denied` なら `gh run rerun <ID> --failed` |
| `migrate` | 移行は 1 つのトランザクションなので、途中の状態は残らない | 移行を直してコミットする |
| `deploy` の Azure への配置 | 新しい版が起動しなければ、前の版が動き続ける。管理コンソールは閉じたままのことがある | ログを見て直し、もう一度配置する |
| `deploy` の外からの確認 | 新しい版が動いている | [前の版に戻す](release.md#前の版に戻す) |

## エラーが増えた、ゲームが開かない

1. 画面、API、DB のどこで止まっているかを分ける。画面が開いてお題が出ないなら、API か DB。
2. ログの `level` が `error` の行を見る。同じ `request_id` の行をたどると、1 つのリクエストの流れが分かる。
3. `readiness_check_failed` があれば [DB](#db-に接続できない)へ。
4. イメージを取得できないという記録(`logs show --type system`)があれば、`GHCR_PULL_TOKEN` の期限を確かめる。
5. 使用制限でサブスクリプションが無効になっていないか、Azure Portal で確かめる。

## 判定が遅い

1. 件数を見る。0 台から起動した直後の数件だけなら、対応は要らない。
2. 上流が遅いなら、ほかにできることはない。タイムアウトすればデモモードになる。
3. すべての API が遅いなら、Neon と API のリージョンがそろっているかを確かめる([ADR 0020](../adr/0020-database-distance.md))。

## ログが多すぎる

日次上限(0.1 GB)に達すると、翌日までログが残らず、監視も働きません。どのアプリが多いかを調べ、アクセスが急に増えていないか確かめます。上限は上げません(無料枠は月 5 GB)。

## DB の容量が増えた

1 GB に達すると、書き込みが失敗します。毎日の削除が動いているかを確かめ、Neon の SQL エディターで大きい表を調べます。合格した記録だけは消していないので、増えているのがそこなら、[ADR 0019](../adr/0019-retention-and-monitoring.md) の保持期間を見直します。

## API や管理コンソールが外から見える

すぐに外部からの入口を閉じます。

```sh
az containerapp ingress disable -g rg-prompt-puzzle -n prompt-puzzle-admin
```

API が見えるときは `prompt-puzzle-api` を同じように閉じます(ゲームも止まります)。原因を直して配置すると、正しい順序で開き直します。

## 費用が発生した

予算アラートは通知だけで、課金は止まりません。「コスト分析」で項目を確かめ、一覧([infra/README.md](../../infra/README.md))にないものなら、[deploy.md の手順 8](deploy.md#8-停止と削除) で止めます。

## 記録を残す

30 分以上遊べなかった障害と、鍵の漏えいは、いつ・何が起き・どう直し・次にどう防ぐかを `docs/ops/incidents/` に残します。鍵の値や個人の情報は書きません。
