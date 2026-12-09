# 仲良し君（stop_predictor）取扱説明書

翌営業日にストップ高になりそうな10銘柄・ストップ安になりそうな10銘柄を、AI を使わず決定的な計算だけで出すツール。
同じ入力からは必ず同じ20銘柄が出る。設計の全体は [docs/設計書.md](docs/設計書.md)（第10章がこの説明書の元）。

毎日やることは「データを日付フォルダに置く → predict を実行 → 大引け後に judge を実行」の3つだけ。

## 1. 初回の準備

1. Python 3.11 以上を入れる。
2. このフォルダで `pip install -e ".[dev]"` を実行する（pandas・openpyxl・xlrd・pytest が入る）。
3. `config/holidays.csv` に当年と翌年の東証休場日が入っているか確認する。
4. `python -m pytest` がすべて通ることを確認する。

## 2. 毎日の操作

| 時刻（JST） | 操作 | コマンド |
| --- | --- | --- |
| 0:30〜6:30 | 抽出roid君1号の出力を `data/raw/<予想する日>/` に集め、最後に `_READY` を置く | `python -m stoppred collect --src <抽出roid君1号の output> --date 2026-12-08` |
| 同上 | 予想を作る | `python -m stoppred predict --date 2026-12-08` |
| 18:00〜21:00 | 当日分の jpxquote（大引け後の取得。17時過ぎに終わる）を同じフォルダに追加 | `python -m stoppred collect --src <同> --date 2026-12-08 --judge` |
| 同上 | 答え合わせ | `python -m stoppred judge --date 2026-12-08` |
| 週1回（土曜） | 到達率表の更新案を出す | `python -m stoppred calibrate` |

抽出roid君1号の出力名や列が変わったときは、本番の前に `python -m stoppred check-layout --raw <フォルダ>` で検査する。

### 抽出roid君1号からの受け渡し（collect）

抽出roid君1号は原本を `output/raw/<保存した瞬間の日付>/` に、jpxquote などのまとめを `output/抽出roid君1号_<モード>_<日時>.xlsx` に置く。
取得が0時をまたいだり、大引け後（`batch_stop`）と朝（`batch_stop_pre`）の2回に分けたりすると、フォルダが2つ以上に分かれる。
`collect` はそれを1つにまとめる。

- 予想用（既定）: 前営業日 15:00 から予想する日 8:30 までに保存されたもの（`--after`・`--until` で変更）を、
  `output/raw/<前営業日〜予想する日>/` と `output/抽出roid君1号_jpxquote_*.xlsx` から集めて `data/raw/<予想する日>/` にコピーする。
- 同じ名前のファイルが2回の取得にあるときは新しい方を使う（朝の取り直しが勝つ）。時刻はファイル名の `_YYYYMMDD_HHMMSS`、無ければ更新時刻で見る。
- 必須ファイルがそろったら最後に `_READY` を置く。そろわなければ置かずに終了コード1（何度呼び直してもよい）。
- `--judge`: 当日 15:00 以降に保存された jpxquote だけを足す（答え合わせ用。`_READY` はそのまま）。
- `--dry-run`: 何を集めるかを出すだけ。

値幅のマスターは JAX の「全銘柄_デイ」と「全銘柄_ナイト」の両方を読み、jpxquote の終値（＝翌日の基準値段）との一致率が高い方を使う
（夜に取るとナイトが翌日用、朝に取るとデイが翌日用。どちらを使ったかは `run.log` の `limit_master:choose`）。
適時開示は jpxdetail に加えて TDnet の一覧（`tdnet_<YYYYMMDD>.csv`）も読む。前営業日の TDnet があれば、材料の「カバー率不足」の警告は出さない。

## 3. 出力（`out/<日付>/stop_next_day/`）

| ファイル | 中身 |
| --- | --- |
| `predict.json` | 予想20銘柄（erume が読む。形は `schemas/predict.schema.json`） |
| `predict.xlsx` | 7シート（予想記録・提供スペース・集計・ストップ高予想・ストップ安予想・シミュレート結果・説明） |
| `judge.json` / `judge.xlsx` | ◎☆〇×・騰落率・100株損益を付けたもの |
| `run.log` | 使ったファイル名・md5・相場日・universe 件数・各ゲート（✓／⚠／✗）・警告・予想の一覧 |
| `status.json` | 終了コードと原因 |
| `_DONE` / `_JUDGED` | 書き終わりの合図。erume はこれを見てから読む。止まったときは置かない |

答え合わせの結果は `data/history/stop_next_day/records.csv` に貯まり、calibrate の材料になる。
calibrate は `out/calibrate_*.toml`（更新案）と `out/calibrate_*_compare.csv`（更新前後の比較）を出すだけで、設定は書き換えない。

## 4. 主なオプション

- `--raw <フォルダ>`: 入力フォルダを直接指定する。
- `--n 10`: 各方向の銘柄数。
- `--dry-run`: 画面に出すだけでファイルを書かない。
- `--strict`: 警告（日付照合・カバー率不足）も停止扱いにする。
- `--strategy stop_next_day`: 予想パターン（`strategies/<名前>.toml`）。
- `--out <フォルダ>`: 出力先の親フォルダ（既定は `out/`）。
- `backtest --from 2026-12-01 --to 2026-12-31`: 期間を通して検証し、条件別・r帯別の到達率を出す。
- `collect --src <フォルダ> --date <日>`: 抽出roid君1号の出力を集めて `_READY` を置く（2章）。

## 5. 終了コード

| コード | 意味 | `_DONE` | 対応 |
| --- | --- | --- | --- |
| 0 | 正常 | 置く | — |
| 1 | 必須ファイルが無い・壊れている・`_READY` が無い | 置かない | ログの ✗ 行のファイルを取り直す |
| 2 | 日付照合に失敗（別営業日のデータ） | 置かない | 正しい日のファイルに差し替える |
| 3 | 休場日 | 置かない | 何もしなくてよい |
| 4 | 条件該当が10未満（参考で補った20銘柄は出ている） | 置く | 参考の行を確認し、必要なら手動で差し替える |
| 5 | 入力のレイアウト不一致 | 置かない | `status.json` の列名とファイル名を見て `config/layouts/` に別名を足す |

## 6. 設定ファイル（数字はコードに書かず、ここだけで変える）

| ファイル | 中身 | 担当 |
| --- | --- | --- |
| `strategies/stop_next_day.toml` | 条件①〜④・確度・到達率表・業種上限・補助スコアの加点幅・理由文の形・夜間PTS代金の閾値（`[pts]`） | B |
| `config/features.toml` | 入力側の閾値（照合ゲート・材料の時間帯など） | A |
| `config/sources.toml`・`config/layouts/` | 入力ファイルの名前・列名の対応 | A |
| `config/outputs.toml` | 書き出す形式・ファイル名・Excel の列見出し・候補不足でも `_DONE` を置くか | B |
| `plugins/` | 補助スコア（新A・C・D・E）。`[scorers]` の加点幅が 0 なら無効 | B |

## 7. 毎日の自動実行

`scripts/` に、毎日の予想と答え合わせを流すスクリプトがある。予想する日は JST の今日で、休場日は終了コード3で何もしない。
結果と終了コードは `out/daily.log` に追記される。
流すパターンは環境変数 `STRATEGIES`（既定 `stop_next_day hold_1week`）。judge は予想が無いパターン（始めの5営業日の hold_1week など）を飛ばす。

| スクリプト | いつ | 中身 |
| --- | --- | --- |
| `daily_predict.sh` / `.bat` | 平日 6:00 | `data/raw/<今日>/_READY` を最大30分待ってから predict（`WAIT_MIN` で変更）。`EXTRACTOR_OUTPUT` があれば待つ間1分ごとに collect |
| `daily_judge.sh` / `.bat` | 平日 19:00 | judge（当日分の jpxquote が入っていること）。`EXTRACTOR_OUTPUT` があれば先に collect --judge |

環境変数 `EXTRACTOR_OUTPUT` に抽出roid君1号の `output` フォルダを入れておくと、手で zip を作って置く作業が要らなくなる。
答え合わせを 19:00 にしているのは、抽出roid君1号の `batch_stop` の jpxquote（約3,900銘柄）が大引け後に始めても 17時過ぎまでかかるため（夜22時の配信には間に合う）。

Linux / macOS は `scripts/crontab.example` を `crontab -e` に貼り、パスを置き換える（土曜の calibrate も入っている）。
Windows はタスク スケジューラに登録する。コマンド プロンプトで次のように実行する（パスは置き換える）。

```
schtasks /Create /TN "仲良し君 予想" /TR "C:\path\to\nakayoshikun\scripts\daily_predict.bat" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 06:00
schtasks /Create /TN "仲良し君 答え合わせ" /TR "C:\path\to\nakayoshikun\scripts\daily_judge.bat" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 19:00
```

抽出roid君1号の出力を自動で集めるなら、一度だけ `setx EXTRACTOR_OUTPUT "C:\path\to\extractor-droid-no1\output"` を実行しておく
（タスク スケジューラのタスクは、登録し直すかサインインし直すと新しい環境変数を読む）。

初回の較正は、過去の運用の予想記録からもできる:
`python -m stoppred calibrate --records tests/fixtures/records/予想記録.csv --from 2026-10-09`

## 8. テスト

`python -m pytest` で全部を確かめる。`tests/fixtures/records/` の予想記録680件で確度の再現率（90%以上）と
組み合わせ別到達率を、A の合成データ（`tests/synth.py`）で predict → judge の通しを確かめている。
12/07 の実データ（`tests/fixtures/2026-12-07/`）が入ると、提供スペース20行の答え合わせテストも有効になる。
GitHub では main への push とすべての PR で、Python 3.11 と 3.13 の両方でテストが自動で回る（`.github/workflows/test.yml`）。
