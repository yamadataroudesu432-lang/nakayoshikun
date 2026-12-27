# バックアップ・復元（BACKUP_RESTORE）

2026-12-27 から、設定・記録・データベースは自動で控えを取る（下の 0章）。ほかの場所は手で控える。1章から後の手順は、ファイルの置き場所（[ARCHITECTURE.md](ARCHITECTURE.md) 5章）から組み立てたもので、**手の手順で実際に戻す試験はしていない**（0章の「別のフォルダへ戻す」は自動テストがある）。

## 0. 自動の控え（stoppred/backup.py）

| 項目 | 決まり |
|---|---|
| いつ | 毎日の答え合わせ（19:00 の BAT）の最後。1日1回。手で取るときは `python -m stoppred backup` |
| 何を | `config/*.local.toml`・`data/history/`・`data/store/` の SQLite。`data/raw/` と `out/` は入らない |
| どこへ | `backups/<YYYYMMDD-HHMMSS>/`。control.local.toml の `[backup] folder` で変えられる。**同じドライブだと PC の故障には備えられない**ので、できれば別のドライブにする |
| 何世代 | 10（`keep`）。このほかに、いちばん件数の多い控えは消さない |
| 取らない日 | 空きが「控えの大きさ＋2GB」に足りない日。out/daily.log に書く |
| 注意 | 配信先の URL などの設定が入る。人に渡さない。Git には入らない |

戻し方: `python -m stoppred backup --verify`（一時フォルダへ戻して件数と中身を確かめる）→ `python -m stoppred backup --restore-to <空のフォルダ>` → `stop_all.bat` で止める → 今の3か所を別の場所へ写してから、戻したファイルを同じ場所へコピーする。今のデータへ直接は戻さない。

## 1. 何を残すか

| 優先 | 場所 | 中身 | 無くしたとき |
|---|---|---|---|
| 高 | `config/*.local.toml` | この PC の設定（抽出ロイド君の場所・画面で変えた設定・配信先） | 画面で設定し直す。配信先の URL は作り直す |
| 高 | `data/history/` | 答え合わせの記録（records.csv）・長期用の TDnet 台帳 | 作り直せない（較正・成績の材料が消える） |
| 高 | `data/store/nakayoshi.sqlite` | 入力ファイルの圧縮コピー・読んだ表・予想タイプの予想と結果 | 予想タイプの記録は作り直せない。入力は data/raw があれば `store import` で入れ直せる |
| 中 | `data/raw/` | 入力の日付フォルダ | SQLite に入っていれば `store restore` で戻せる（`[cleanup] store_keep_days` を 1 以上にして SQLite の古い日を消したら、その日はもう戻せない。既定 0＝消さない）。抽出ロイド君の output からも collect し直せる |
| 中 | デスクトップの `T_N_E/`（ある場合） | 3つのアプリの受け渡し。`仲良し君out/` は out/ の写し、`仲良し君in/` はほかのツールが送ったデータ | `仲良し君out/` は predict・image・`types run` を流し直せば置き直される。`仲良し君in/` は送ったツールの側にしか無いことがある |
| 中 | `out/` | 予想・答え合わせの出力（erume が読む） | data/raw があれば predict・judge を流し直せる（ただし同じ日の流し直しは [notify] を二度送らない） |
| 中 | `out/<予想日>/<パターン>/versions/`・`evidence.json` | 出し直す前の予想と証拠 | 作り直せない（流し直すと作成時刻が変わる）。out/ と一緒に残す |
| 低 | `config/*.toml`・コード | Git と配布 zip にある | zip を置き直すか `git checkout` |
| 低 | `.venv/`・`assets/fonts/`・`logs/` | 作り直せる | setup.bat・`fonts` |

## 2. バックアップの手順（手で）

1. `stop_all.bat` で止める（SQLite・ログを書いている途中でコピーしないため）。どこから開いたメイン画面も閉じる（2026-12-13 に KI-15 を直した）。
2. 毎日の自動実行（6:00・19:00・土曜 9:00）の時刻を避ける。
3. 次をまとめて別の場所へコピーする: `config\*.local.toml`・`data\`（raw・history・store）・必要なら `out\` とデスクトップの `T_N_E\`。
4. `start_all.bat` で戻す。

## 3. 新しい版への入れ替え

配布 zip には `data/`・`out/`・`logs/`・`config/*.local.toml`・`.venv/` が入っていない。

1. 上のバックアップを取る。
2. `stop_all.bat`。
3. 新しい zip の中身を今のフォルダに上書きする（消すのではなく上書き）。
4. `setup.bat` をもう一度（足りないライブラリだけ入れる・タスクを登録し直す）。
5. `health_check.bat --full` で確かめる。版の行と、メイン画面の題名の「仲良し君 <版>」が新しい版になっているかを見る。

## 4. 復元

| 戻したいもの | 方法 |
|---|---|
| 設定・記録・SQLite | 止めてから、バックアップを同じ場所にコピーし直す |
| ある日の入力フォルダ | `python -m stoppred store restore --date 2026-12-08`（`--dest <フォルダ>` で別の場所へ）。predict は data/raw に日付フォルダが無ければ自動で SQLite から戻す |
| ある日の出力 | data/raw がある状態で `predict --date …`・`judge --date …` を流し直す |
| 休場日カレンダー | `python -m stoppred calendar --refresh` |
| .venv | `.venv` を消して setup.bat |
| 前の版のプログラム | 前の zip を置き直すか、Git で前のコミットに戻す（データは触らない） |
