# データ移行記録（MIGRATIONS）

## 1. 今までの記録

過去のデータ移行（表の作り直し・列の名前の変更・ファイルの置き場所の変更）について、確かめられる記録は Git の履歴と PR の題名だけです。
その中で、保存データの形に関わる変更として確かめられたものを書きます。**移行の手順書や、移行を流した記録（利用者の PC 側）は見つからなかった。**

| 日付（マージ） | PR | 変わったこと | 既存データへの影響（コードから読んだもの） |
|---|---|---|---|
| 2026-12-12 23:49 | #46 | data/history/<パターン>/records.csv に `custom_mark` 列（オリジナルの的中記号） | 次の judge で古い records.csv を読み、新しい行とつないで書き直すときに列が足される（古い行は空）。evaluate/judge.py の append_history をコードで確認（実際の古いファイルでは試していない） |
| 2026-12-13 00:54 | #52 | SQLite（data/store/nakayoshi.sqlite）を新しく作る（files・loads・t_<表>） | 新しく作るだけ。既にある data/raw は `store import` で入れられる |
| 2026-12-13 15:36 | #57 | SQLite に bars・ptype_meta・ptype_runs・ptype_picks・ptype_results を足す | `CREATE TABLE IF NOT EXISTS` なので既存の DB にそのまま足される |
| 2026-12-13 16:48 | #61 | 予想する銘柄数（`config/control.toml [count]`） | 設定だけ。既定 10・10 で今までと同じ |
| 2026-12-13 19:19 | #64 | T_N_E（`config/control.toml [tne]`）。デスクトップの T_N_E に受け渡しのフォルダ | 設定が足されただけ。T_N_E のフォルダが無い PC では何も変わらない（勝手に作らない）。作るのは「セット」か `tne setup` |
| 2026-12-13 19:48 | #66（#62 を含む） | `config/collect.toml [folders]`・`config/gui.toml live_button`・`[tne]` の read_raw・read_in・save_types・save_images。`logs/実行中ログ.log` を新しく書く | 設定が足されただけ。古い `*.local.toml` に無い項目は toml の既定値になる。SQLite・records.csv・predict.json の形は変わらない |

（日付は PR のマージ時刻、日本時間）

- t_<表> は、読み取った表に列が増えると `ALTER TABLE ADD COLUMN` で自動で足す（core/store.py）。列を減らす・名前を変える処理は無い。
- スキーマの版番号は無い。

## 2. 初期ベースライン（2026-12-13）

| 対象 | ベースラインの形 | 正本 |
|---|---|---|
| SQLite | [DATABASE.md](DATABASE.md) の8種類の表＋t_<表> | stoppred/core/store.py・ptypes/bars.py・ptypes/runner.py |
| predict.json | schema_version 1.0 | schemas/predict.schema.json |
| 特徴量・ローダーの列 | CONTRACT_VERSION 1.0 | stoppred/contracts.py |
| records.csv | 17 列（DATABASE.md 4章） | stoppred/evaluate/judge.py |
| 設定 | [CONFIGURATION.md](CONFIGURATION.md) | config/*.toml |
| T_N_E の中のフォルダ名・ファイル名 | [API_REFERENCE.md](API_REFERENCE.md) 3章（main `91c86e6` の時点） | stoppred/tne.py |

## 3. これからの書き方

表・列・ファイルの形・置き場所を変えたら、ここに1行足す（[PROJECT_RULES.md](PROJECT_RULES.md)）。

| 日付 | 版 | PR | 変えたもの | 既存データの扱い（自動で移すか・手で何をするか） | 戻し方 |
|---|---|---|---|---|---|
| （例）YYYY-MM-DD | 0.2.0 | #xx | ptype_results に列 yy を足す | 自動（ADD COLUMN）。古い行は空 | 列を使わないだけで戻せる |
| 2026-12-28 | 未リリース | （この PR） | t_features の short_long_ratio の単位を％から倍に直した（KI-56）。t_margin は前から％で、変えていない | 何もしなくてよい。古い日の行は書き換えず、予想タイプが読むときに t_margin から計算し直す | 前の版に戻しても動く（予想タイプ 11・L10 の読み違いも戻る） |
