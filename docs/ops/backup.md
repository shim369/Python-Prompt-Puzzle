# バックアップと復元

## 守るもの

DB だけです。アプリ、インフラ、最初のお題は Git にあり、イメージは作り直せます。シークレットは GitHub から読み出せないので、失ったら[再発行](runbook.md#api-キーや接続文字列が漏れた)します。

| 手段 | 戻せる範囲 | 使うとき |
| --- | --- | --- |
| Neon の履歴 | 過去 6 時間まで(変更量 1 GB まで) | 誤って消した直後 |
| `pg_dump` | 取った時点 | 6 時間より前、Neon のプロジェクトを失った |
| `export-puzzles` | お題だけ | お題の編集を Git で見比べる |

月 1 回と、危険な移行の前に `pg_dump` を取ります。失ってよいのは最長 1 か月分の記録、復旧の目標は 1 時間とします。遊びの記録なので、これより短くする費用と手間はかけません。

## 取る

ファイルにはニックネームとプロンプトが入ります。**リポジトリにも GitHub Actions にも置かず**、暗号化されたディスクに保存し、30 日を過ぎたら消します。

```sh
umask 077; mkdir -p ~/prompt-puzzle-backup
read -rs PP_DATABASE_URL && export PP_DATABASE_URL    # Neon の接続文字列を貼り付ける
docker run --rm -e PP_DATABASE_URL postgres:18.7-alpine \
  sh -c 'pg_dump --format=custom --no-owner --no-privileges "$PP_DATABASE_URL"' \
  > ~/prompt-puzzle-backup/$(date +%Y%m%d).dump
unset PP_DATABASE_URL
```

`pg_dump` は DB と同じかそれより新しいメジャーバージョンが必要です。

## 戻す

**本番に上書きせず、空の DB に戻してから接続先を切り替えます。** 失敗しても元のデータが残ります。

1. 6 時間以内なら、Neon の「Backup & Restore」で時刻を選んで戻す。以下は要らない。
2. Neon に新しいデータベースを作り、その接続文字列で復元する。

```sh
read -rs PP_DATABASE_URL && export PP_DATABASE_URL    # 新しい、空の DB
docker run --rm -i -e PP_DATABASE_URL postgres:18.7-alpine \
  sh -c 'pg_restore --exit-on-error --single-transaction --no-owner --no-privileges -d "$PP_DATABASE_URL"' \
  < ~/prompt-puzzle-backup/<日付>.dump
uv run alembic -c apps/api/alembic.ini upgrade head   # 古いバックアップを今の版に合わせる
uv run prompt-puzzle list-keys                        # 読めることを確かめる
unset PP_DATABASE_URL
```

3. `gh secret set PP_DATABASE_URL` に新しい接続文字列を登録し、配置する。
4. ゲームのランキングを見て、1 回遊ぶ。バックアップの後に失効したキーは有効に戻っているので、失効し直す。

## 訓練の記録

| 日付 | 内容 | 結果 |
| --- | --- | --- |
| 2026-12-27 | 手元の DB を `postgres:18.7-alpine` で取り、空の DB に復元 | すべての表の件数が一致 |

本番の Neon からの取得と復元は、まだ試していません。
