# データベース設計（DATABASE）

## 1. 概要

| 項目 | 内容 |
|---|---|
| 種類 | SQLite（Python 標準の sqlite3。サーバー・インストール不要の1ファイル） |
| 場所 | `data/store/nakayoshi.sqlite`（`config/store.toml` の `path`。git に入らない） |
| 作る所 | `stoppred/core/store.py`（files・loads・t_<表>）、`stoppred/ptypes/bars.py`（bars・ptype_meta）、`stoppred/ptypes/runner.py`（ptype_runs・ptype_picks・ptype_results） |
| いつ書くか | predict が入力を読み終えたとき（`store.enabled = true` が既定）、`store import`、画面の左下に落としたとき（`gui.toml drop_store = true` のとき）、`types run/judge` |
| 止め方 | `config/store.toml` の `enabled = false`、または環境変数 `NAKAYOSHI_STORE=0`（テストで使用） |
| 失敗したとき | 予想は止めない（警告に出る） |
| 表の作り方 | `CREATE TABLE IF NOT EXISTS`。t_<表> は列が増えたら `ALTER TABLE … ADD COLUMN` で足す（減らさない） |
| 版の管理 | スキーマの版番号は無い（`ptype_meta` にキーと値を置くだけ）。移行の記録は [MIGRATIONS.md](MIGRATIONS.md) |

このほかに「データベース」と呼べるものは無い（サーバー型の DB・ORM は使っていない）。CSV の台帳は 4章。

## 2. 表

列はコードの `CREATE TABLE` と、今回 12/07 の実データで predict を流して作った SQLite で確かめた。

### files（入力ファイルそのもの）

| 列 | 型 | 意味 |
|---|---|---|
| date | TEXT（PK） | 予想する日 |
| name | TEXT（PK） | ファイル名 |
| md5 | TEXT | 元のファイルの md5（索引 files_md5。同じものは二度入れない） |
| size | INTEGER | 元の大きさ |
| mtime | REAL | 元の更新時刻 |
| stored_size | INTEGER | 圧縮後の大きさ |
| data | BLOB | zlib で圧縮した中身（`compress_level` 既定 6） |
| saved_at | TEXT | 入れた時刻 |

`data/raw/<日付>/` が無いとき、predict は読む前にここから戻す（md5 を確かめる）。`store restore --date D [--dest DIR]` でも戻せる。

### loads（どの日のどの表を何行入れたか）

| 列 | 型 | 意味 |
|---|---|---|
| date | TEXT（PK） | 日 |
| tbl | TEXT（PK） | 表の名前 |
| rows | INTEGER | 行数 |
| source | TEXT | 出どころ |
| saved_at | TEXT | 入れた時刻 |

### t_<表>（読み取った表と特徴量）

- 1つの loaders の表につき1つ。列は先頭が `_date`（その日）で、あとは読み取った表の列がそのまま入る（型の指定は無い）。
- 索引: `<表>_date`（_date）、code 列がある表は `<表>_date_code`。
- 日付ごとに入れ替える（その日の行を消してから入れる）ので、同じ日を何度流しても増えない。
- 今回確かめた表: `t_quote_today`・`t_limit_master`・`t_pts_night`・`t_pts_day`・`t_short_sale`・`t_limit_hits`・`t_disclosure`・`t_jpx_events`・`t_sector_index`・`t_margin`・`t_labels`・`t_features`（予想に使った特徴量 48 列）。
- 列の正本は `stoppred/contracts.py` の `LOADER_TABLES`・`FEATURE_COLUMNS`。

### bars（日足。予想タイプ用）

| 列 | 型 | 意味 |
|---|---|---|
| code | TEXT（PK） | 銘柄コード |
| date | TEXT（PK） | 日 |
| open・high・low・close | REAL | 4本値 |
| volume・value | REAL | 出来高・売買代金 |
| src | TEXT | 出どころ |

`WITHOUT ROWID`、索引 `bars_date`。

### ptype_meta

| 列 | 型 | 意味 |
|---|---|---|
| key | TEXT（PK） | キー |
| value | TEXT | 値 |

### ptype_runs（予想タイプを流した記録）

| 列 | 意味 |
|---|---|
| date・type_id（PK） | 日・タイプ（"1"〜"16"・"L1"〜"L11" など） |
| status | ok（予想した）／no_data（データ不足）／error／off／skipped（今日はもう流した） |
| n・note・ran_at | 件数・メモ・時刻 |

### ptype_picks（タイプごとの予想）

PK（date, type_id, direction, code）。列: rank・name・score・entry_date・entry_px・target_px・horizon・settle_date（索引 ptype_picks_settle）・why・also・created_at・extra。direction は up／down／flat。

### ptype_results（タイプごとの答え合わせ）

PK（date, type_id, direction, code）。列: exit_date・exit_px・open_px・ret・gain・excess・hit・mfe・mae・peak_days・gap・gap_filled・touch・close_reach・no_trade・allocation・mark・judged_at。
決済日から全体の日足が5日進んでもその銘柄の値が無ければ「－」で閉じる（runner.py `NO_RESULT_AFTER = 5`）。

## 3. 大きさの目安

今回の試験（12/07 の predict 1回＋setup の合成データ）で 9.2 MB。日付ごとに入れ替えるが、日数分は増えていく。2026-12-13 から、いらないデータの削除（`cleanup`・メイン画面のオプションボタン）で SQLite の古い日も消せる。`config/control.toml [cleanup] store_keep_days`（設定 → オプション「データベース（SQLite）に残す日数」）を 1 以上にすると、その日数より前の `files`・`loads`・`t_<表>` の行を消し、`VACUUM` でファイルを小さくし直す（押したときだけ動く）。**既定は 0＝消さない**。`bars`・`ptype_*`（予想タイプの日足と記録）は消さない。data/raw より短くすると、消えた日の入力はデータベースからも戻せなくなる。表の形は変えていない（MIGRATIONS 不要）。

## 4. CSV の台帳（データベースではないが、記録として残るもの）

| ファイル | 中身 | 書く所 |
|---|---|---|
| `data/history/<パターン>/records.csv` | 答え合わせの記録。列: date・trade_date・direction・rank・code・name・conditions・confidence・r・hit_rate・pts_session・reference・mark・return・pnl_100・reached・custom_mark | judge |
| `data/history/long_term/tdnet.csv` | TDnet の開示一覧の台帳（同じ日・コード・表題は1行） | predict（long_term） |
| `config/holidays.csv` | 休場日 | calendar |
| `config/stock_reference.csv` | 銘柄の参照表 | tools/build_reference.py |
