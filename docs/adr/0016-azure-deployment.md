# 0016. Azure へのデプロイ構成

- 状態: 採用(2026-12-27 に初回デプロイ)
- 調査日: 2026-12-27

## 背景

運用費 0 円で公開する。まず Azure 無料アカウント(30 日間、使用制限つき)で動かし、期限の前に削除するか、従量課金に移るかを決める。公開してよいのはゲーム画面だけで、管理コンソールには未修正の脆弱性がある([0015](0015-admin-console.md))。

## 決定

- **リソース**: Container Apps 環境 1 つにアプリ 3 つ、Log Analytics、Application Insights、予算、デプロイ用 ID だけを作る。CI の `check-resources.sh` が、一覧にない種類のリソースを拒否する。
- **ネットワーク**: 自前の仮想ネットワークを使わない。使うとロードバランサーと固定 IP が課金される。
- **規模**: API は 0.5 vCPU / 1 GiB、ほかは 0.25 vCPU / 0.5 GiB で、どれも 0〜1 台。API の大きさとリージョンは [0020](0020-database-distance.md) で決めた。使われないときは 0 台になる。1 台の上限は、費用と Neon の負荷の上限でもある。
- **管理コンソールの公開順序**: 新しいアプリは認証なしで始まる。毎回、内部公開で配置し、認証を設定し、最後に外部へ開く。途中で失敗したら閉じたままになる。サインインできるのは、指定した 1 人のオブジェクト ID だけ。
- **クライアントシークレットなし**: 組み込み認証は ID トークンだけを使う。保管と更新が要らない。
- **移行**: GitHub Actions が、作ったばかりの API イメージで Alembic とお題の追加を実行してから配置する。動作中の版とも合う移行だけを書く。
- **権限**: GitHub Actions は OIDC でマネージド ID になり、1 つのリソースグループの共同作成者の権限だけを持つ。main ブランチのトークンだけを受け付ける。
- **起動**: デプロイは手動(`workflow_dispatch`)。CI が成功したコミットだけを配置する。
- **azd**: `azure.yaml` を置き、手元からの `azd provision` と `azd down` に使えるようにする。GitHub Actions では、標準で入っている Azure CLI を使う。

## 理由

- 認証の設定より先に外部公開すると、短時間でも Chainlit の脆弱性に届き、サインイン名のヘッダーも偽装できる。
- 移行用の Container Apps ジョブは、起動と完了待ちの処理が増える。配置前に確実に終わらせるには、Actions で実行するほうが単純になる。
- GitHub の環境(environments)のシークレットは、無料プランの非公開リポジトリでは使えないため、リポジトリのシークレットを使う。

## 影響

- 0 台からの初回表示には時間がかかる。0.25 vCPU の手元の計測では API が約 7 秒。Azure ではイメージの取得と Neon の再開が加わる。
- 配置のたびに、管理コンソールは数分間使えなくなる。
- 24 時間動き続けると、無料枠(月 180,000 vCPU 秒)を超える。API だけなら約 100 時間、画面と合わせると約 66 時間にあたる。無料アカウントの間はクレジットと使用制限で請求にならないが、従量課金に移るなら使用量を先に確かめる。

## 代替案

- **Azure Container Registry、Key Vault**: 有料。GitHub Container Registry と Container Apps のシークレットで足りる。
- **main への push で自動デプロイ**: 運用が落ち着いてから切り替えられる。

## 確認できなかったこと

- 自前のネットワークを使わないときの、環境のロードバランサーの扱い。公式文書は自前のネットワークの場合だけ課金すると書いている。最初の数日の費用画面で確かめる。
- 予算アラートが実際に届くか。無料アカウントでも作成はできた。

## 出典

[Container Apps の課金](https://learn.microsoft.com/azure/container-apps/billing)、[仮想ネットワーク](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks)、[認証](https://learn.microsoft.com/azure/container-apps/authentication)、[Azure Monitor の価格](https://azure.microsoft.com/pricing/details/monitor/)、[予算](https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets)、[使用制限](https://learn.microsoft.com/azure/cost-management-billing/manage/spending-limit)
