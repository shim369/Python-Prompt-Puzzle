# リリース手順

## ふだんのリリース

1. main に入れ、CI が成功するのを待つ。
2. `gh workflow run deploy.yml --ref main` で配置する。
3. 最後の確認がすべて `ok` になったら、ゲームを 1 回遊ぶ。

Container Apps は、新しいリビジョンの準備ができるまで前のリビジョンに流し続けるので、ゲームは止まりません。管理コンソールだけは、安全な順序で開き直すため数分使えません。

**移行は先に実行されます。** 前の版でも動く移行だけを書きます。列を消すときは、使うのをやめる版と、消す版の 2 回に分けます。

## 段階的なリリース

採点やゲートウェイを大きく変えたときに、一部のアクセスだけを新しい版に流して確かめます。イメージだけを替える手順なので、環境変数やインフラを変える版には使いません。

> 本番ではまだ実施していません。コマンドの引数は Azure CLI のヘルプで確かめました。

1. イメージの登録と DB の移行だけを行う。

```sh
gh workflow run deploy.yml --ref main -f prepare_only=true
```

2. 今の版に 100% を固定してから、新しい版を 0% で置く。

```sh
app=(-g rg-prompt-puzzle -n prompt-puzzle-api)
old=$(az containerapp revision list "${app[@]}" --query "[?properties.active] | [0].name" -o tsv)
az containerapp revision set-mode "${app[@]}" --mode multiple
az containerapp ingress traffic set "${app[@]}" --revision-weight "$old=100"

sha=$(git rev-parse origin/main)
az containerapp update "${app[@]}" --revision-suffix "r${sha:0:7}" \
  --image "ghcr.io/shim369/python-prompt-puzzle/prompt-puzzle-api:$sha" --output none
new="prompt-puzzle-api--r${sha:0:7}"
```

3. 10%、50%、100% と増やす。段階ごとに 1 時間ほど置き、`gh workflow run operations.yml -f job=logs` とログで、エラーと遅延を確かめる。

```sh
az containerapp ingress traffic set "${app[@]}" --revision-weight "$old=90" "$new=10"
```

4. 問題があれば `"$old=100" "$new=0"` に戻す。
5. 100% にして問題がなければ、ふだんのリリースを実行する。Bicep が 1 リビジョンの設定に戻し、画面と管理コンソールも同じ版にそろえる。

2 つのリビジョンが同時に動く間は、無料枠を 2 倍の速さで使います。

## 前の版に戻す

すぐに戻すときは、前のリビジョンを写して新しいリビジョンにします。直近の 5 つまで残っています。

```sh
app=(-g rg-prompt-puzzle -n prompt-puzzle-api)    # 画面なら prompt-puzzle-web
az containerapp revision list "${app[@]}" --all \
  --query "[].{name:name, active:properties.active, created:properties.createdTime}" -o table
az containerapp revision copy "${app[@]}" --from-revision <戻したいリビジョン> --output none
```

2026-12-27 に本番の API で練習しました。約 90 秒で切り替わり、その間もゲームは途切れませんでした。写す元と先は同じイメージで、画面では試していません。

- DB の移行とシークレットは戻りません。
- 次の配置で元の版に戻らないよう、続けて `git revert` し、CI の成功を待って配置します。
- 管理コンソールは写さず、`git revert` と配置で戻します。認証の設定順を守るためです。
