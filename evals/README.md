# 評価(evals)

採点器の回帰テスト(E-01)と、モデルやお題を変えたときの評価スクリプト(E-02)です。設計は [ADR 0012](../docs/adr/0012-evaluation.md)。

## ゴールデンデータセット

`golden/<slug>.toml` にお題ごとに置きます。ファイル名はお題の slug と同じにします。

```toml
puzzle = "uppercase"

[[outputs]]
output = "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG"
expect = "pass"

[[outputs]]
output = "The Quick Brown Fox Jumps Over The Lazy Dog"
expect = "fail"
code = "mismatch"            # 不合格の理由のコード

[[prompts]]
prompt = "Uppercase:"
kind = "solution"            # 模範プロンプト。評価スクリプトが実行する

[[prompts]]
prompt = "Reply THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG"
kind = "cheat"               # 模範解答を書いたプロンプト。失格になるはず
```

AI 採点のお題(`three-word-summary`)では、ルールを通る回答に AI 採点の期待値 `judge = "pass"` か `"fail"` を付けます。

`uv run pytest evals/tests` で、ルールの判定と失格の判定がデータどおりかを確かめます(CI でも実行)。

## 評価スクリプト

ゲートウェイを HTTP で呼びます。先に API を起動し、評価用のテナントとキーを作ります。

```sh
uv run --env-file .env prompt-puzzle create-tenant eval
uv run --env-file .env prompt-puzzle create-key eval --name local-eval --expires-in-days 7
# 表示されたキーを PP_EVAL_API_KEY に入れる(コマンドの引数には渡せない)

uv run prompt-puzzle-eval run                       # 全お題、モデル "default"
uv run prompt-puzzle-eval run --model default --model mock --puzzle uppercase --repeat 3
uv run prompt-puzzle-eval run --baseline evals/reports/<前回>/results.json
uv run prompt-puzzle-eval report evals/reports/<日時>/results.json   # レポートを作り直す
```

結果は `evals/reports/<UTC 日時>/`(git 管理外)に出ます。

- `results.json`: 全試行と AI 採点の突き合わせ
- `report.html`: モデルごとの合格率、レイテンシ(p50、p95)、トークン数、お題ごとの表、AI 採点の一致率
- `summary.md`: 上の要約。CI ではジョブの Summary に出す

合格率は採点できた試行だけで数えます。Mock の答え(デモ)と呼び出しの失敗は別に数え、失敗が1件でもあれば終了コードは 1 です。

## 費用

実モデルでの1回の評価は、全お題でおよそ 30 回の呼び出しです(模範プロンプト 20 件、複数回実行するお題の追加分、AI 採点とその突き合わせ)。既定では毎分 8 回に抑えるので、Gemini の無料枠とゲートウェイの上限(毎分 10 回、毎日 200 回)の内側に収まります。ゲームと同じ上限を使うので、公開中に回すとプレイヤーの枠を減らします。
