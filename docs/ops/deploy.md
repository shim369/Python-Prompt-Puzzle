# Azure へのデプロイ手順

最初に 1 回だけ準備し、その後は GitHub Actions の Deploy を手動で実行します。構成の理由は [ADR 0016](../adr/0016-azure-deployment.md)、リソースの一覧は [infra/README.md](../../infra/README.md) にあります。

**無料アカウントの 30 日は、登録した時点から始まります。** 手順 1 を済ませてから登録します。

## 1. Azure の登録前に用意するもの

| もの | 内容 |
| --- | --- |
| Neon のプロジェクト | 無料プラン。アプリと同じシンガポールを選び([ADR 0020](../adr/0020-database-distance.md))、**プーラーを通さない(direct)** 接続文字列を使う |
| Gemini の API キー | 請求先アカウントを紐づけていないプロジェクトのもの。省くとデモモードになる |
| GitHub のトークン | classic、権限は `read:packages` だけ。Azure が非公開イメージを取得するときに使う。期限は公開期間より長くする(切れると起動できない) |
| Azure CLI | `brew install azure-cli` |

GitHub にシークレットを登録します。値は入力欄に貼り付けるので、画面にも履歴にも残りません。

```sh
gh secret set PP_DATABASE_URL
gh secret set PP_GEMINI_API_KEY
gh secret set GHCR_PULL_TOKEN
openssl rand -hex 32 | gh secret set PP_SESSION_SECRET
openssl rand -hex 32 | gh secret set CHAINLIT_AUTH_SECRET
```

## 2. Azure の登録と土台

1. [Azure 無料アカウント](https://azure.microsoft.com/pricing/purchase-options/azure-account)に登録する。**使用制限は解除せず、従量課金に切り替えない。**
2. サインインし、使う機能を有効にする。

```sh
az login
for p in Microsoft.App Microsoft.OperationalInsights Microsoft.Insights Microsoft.ManagedIdentity Microsoft.Consumption; do
  az provider register --namespace "$p" --wait
done
```

3. リソースグループ、デプロイ用の ID、予算アラートを作る。

```sh
subject="$(gh api repos/shim369/Python-Prompt-Puzzle/actions/oidc/customization/sub --jq .sub_claim_prefix):ref:refs/heads/main"
az deployment sub create --name bootstrap --location japaneast \
  --template-file infra/bootstrap.bicep \
  --parameters githubSubject="$subject" alertEmail=<通知先> \
  --query properties.outputs
```

subject には不変の ID が入ります(`repo:<owner>@<id>/<repo>@<id>:ref:...`)。名前だけで書くとサインインに失敗します。予算だけが失敗したら、サブスクリプションが新しいためです。最大 48 時間待って、同じコマンドを実行し直します。

4. 出力された値を登録する。秘密ではありません。

```sh
gh variable set AZURE_CLIENT_ID --body <deployClientId>
gh variable set AZURE_TENANT_ID --body <tenantId>
gh variable set AZURE_SUBSCRIPTION_ID --body <subscriptionId>
gh variable set AZURE_RESOURCE_GROUP --body rg-prompt-puzzle
```

## 3. 1 回目のデプロイ(ゲームだけ)

```sh
gh workflow run deploy.yml --ref main
gh run watch
```

DB の移行、お題の追加、配置、外からの確認まで進みます。管理コンソールは、まだ作られません。イメージの登録が `denied` で失敗したら、`gh run rerun <ID> --failed` で一度やり直します(初回に 1 度だけ起きました)。

## 4. 管理コンソール

1. 管理キーを発行し、画面に出さずに登録する。

```sh
read -rs PP_DATABASE_URL && export PP_DATABASE_URL   # Neon の接続文字列を貼り付ける
uv run prompt-puzzle create-tenant console --requests-per-minute 30
key=$(uv run prompt-puzzle create-key console --name azure-console --admin) && printf %s "$key" | gh secret set PP_ADMIN_API_KEY
unset PP_DATABASE_URL key   # 忘れると、ローカルの作業が本番の DB につながる
```

2. Entra ID にアプリを登録し、自分だけがサインインできるようにする。

```sh
admin_url=$(az deployment group list -g rg-prompt-puzzle \
  --query "[?starts_with(name, 'deploy-')] | [0].properties.outputs.adminUrl.value" -o tsv)
app_id=$(az ad app create --display-name prompt-puzzle-admin --sign-in-audience AzureADMyOrg \
  --enable-id-token-issuance true \
  --web-redirect-uris "$admin_url/.auth/login/aad/callback" --query appId -o tsv)
az ad sp create --id "$app_id" --output none
gh variable set ADMIN_ENTRA_CLIENT_ID --body "$app_id"
gh variable set ADMIN_USER_OBJECT_ID --body "$(az ad signed-in-user show --query id -o tsv)"
```

3. もう一度デプロイする。最後の確認で「the console demands a sign-in」が 3 行とも `ok` になることを見る。

## 5. 費用の確認

最初の 3 日は毎日、Azure Portal の「コスト分析」を開きます。反映には 8〜24 時間かかります。想定外の項目があれば、原因を調べる前に手順 8 で止めます。予算アラートは通知だけで、課金は止めません。

## 6. 切り戻し

[リリース手順](release.md#前の版に戻す)にあります。

## 7. リージョンを変える

Container Apps 環境のリージョンは後から変えられません。別のリージョンに新しい名前の環境を作り、アプリを作り直します。**ゲームは 10 分ほど止まる見込みで、URL が変わります。** DB、ログ、シークレットは残ります。

先に `infra/main.bicep` の `appLocation` と環境の名前を変えてプッシュし、`prepare_only=true` でイメージを登録しておくと、止まる時間が短くなります。

```sh
for app in admin web api; do az containerapp delete -g rg-prompt-puzzle -n "prompt-puzzle-$app" --yes; done
gh workflow run deploy.yml --ref main
az containerapp env delete -g rg-prompt-puzzle -n <古い環境> --yes --no-wait
```

環境の削除には 20 分以上かかることがあります。2026-12-27 の移設では、同じ名前を使ったため、消えるまで配置できず、ゲームが約 30 分止まりました。無料アカウントで作れる環境は 1 つのリージョンに 1 つだけなので、同じリージョンの中で作り直すときは、削除が終わるまで待ちます。

配置が終わったら、新しい `adminUrl` で Entra ID のリダイレクト先を更新し、README.md と README.ja.md の URL を直します。

```sh
admin_url=$(az deployment group list -g rg-prompt-puzzle \
  --query "[?starts_with(name, 'deploy-')] | [0].properties.outputs.adminUrl.value" -o tsv)
az ad app update --id "$(gh variable get ADMIN_ENTRA_CLIENT_ID)" \
  --web-redirect-uris "$admin_url/.auth/login/aad/callback"
```

## 8. 停止と削除

無料アカウントの期限の数日前に、削除するか従量課金に移るかを決めます。リソースグループを消すと、中のリソースはすべて戻せなくなります。残したい記録があれば、先に[バックアップ](backup.md)を取ります。

```sh
gh workflow disable operations.yml                # 監視の失敗メールを止める
az resource list -g rg-prompt-puzzle -o table   # 消えるものを確かめる
az group delete -n rg-prompt-puzzle
az consumption budget delete --budget-name prompt-puzzle
az ad app delete --id <ADMIN_ENTRA_CLIENT_ID>
```

続けて、GitHub の `GHCR_PULL_TOKEN` に使ったトークン、Neon のプロジェクト、GitHub のシークレットとパッケージを削除します。リソースを消しても、それまでに発生した料金は取り消されません。
