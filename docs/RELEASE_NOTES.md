# リリース情報（RELEASE_NOTES）

## 配布のしかた（今わかっていること）

- このリポジトリには、GitHub の Release やタグは無い（今回 `git tag` は空、Release も見つからない）。
- 配布物として確かめられたのは、プロジェクトの共有フォルダ `release/` に置かれた zip の2本だけ。

| 配布物 | 置かれた日時 | 中身 | 今回の確認 |
|---|---|---|---|
| `nakayoshikun_latest_20261212.zip` | 2026-12-12（ファイルの更新時刻 15:51 UTC） | 286 ファイル。PR #40〜#48 を統合した PR #49 のころの main | main `4969cd2` と比べると 47 ファイルが違い、PR #52 以降のファイル（store.py・errorcodes.py など）が無い。古い版 |
| `nakayoshikun_latest_20261213.zip` | 2026-12-13（同 08:18 UTC） | 311 ファイル | **全 311 ファイルが main `4969cd2` と同じ中身**（md5 で照合）。今の main `91c86e6`（PR #66 まで）より古く、日付フォルダの取り込み・実行中ログ・T_N_E は入っていない |

## 0.7.0（2027-01-01）

- 配布物: `nakayoshikun_latest_20270101_0300.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `62f5749`（PR #134 まで）にその PR を足したもの）。`git archive` で作るので、中身は Git で追跡しているファイルだけ。
- 版の判定: 副。0.6.3 との違い: #132 予想に使うファイル名とシート名を指定できる（設定 → 使うファイル）。#133 Yahoo 1分足を空売り規制と取り違えるのを直した（KI-67）。#134 抽出ロイド君が TradingView でまとめて取った当日の4本値（`tvquote_日本株_<日付>.csv`）を読む。
- 抽出ロイド君は `extractor-droid-no1_latest_20270101_0300.zip` と組で使う。**入れ替えは仲良し君を先に**する。古い仲良し君は `tvquote` を読めず、数十銘柄の JPX の分だけを見て代わりのデータを使う。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.7.0。**Windows の実機では確かめていない**（この版を作った時点）。
- 指定したファイルの保存先は config/inputs.local.toml（使わなければ作られない）。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。

## 0.6.3（2026-12-28）

- 配布物: `nakayoshikun_latest_20261228_1215.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `d607cb7`（PR #130 まで）にその PR を足したもの）。`git archive` で作るので、中身は Git で追跡しているファイルだけ。
- 版の判定: 修正。0.6.2 との違いは #130 だけ: メイン画面の状態カードの幅が行き来して、画面が固まることがあるのを直した。
- 抽出ロイド君は 0.6.2 のときと同じ `extractor-droid-no1_latest_20261228_1100.zip`。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.6.3。Windows の実機では、#130 の修正と画面のテスト（tests/test_gui.py）が合格（PR #130 の記録）。**Windows の実機での全テストは確認中**（この版を作った時点）。
- 設定の項目は増えていない。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。

## 0.6.2（2026-12-28）

- 配布物: `nakayoshikun_latest_20261228_1100.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `9716d1f`（PR #128 まで）にその PR を足したもの）。`git archive` で作るので、中身は Git で追跡しているファイルだけ。
- 版の判定: 修正。0.6.1 との違いは2つ: 朝、夜間PTS の確定分がまだ無いとき、同じ朝に取った 相場情報_夜 で代用する（#128）・信用残の取組比率を％として正しく読む（#122。予想タイプ 11・L10、1週間保有、AI の候補探しで選ばれる銘柄が変わる日がある。翌日のストップ高・安の計算は同じ）。
- 抽出ロイド君は `extractor-droid-no1_latest_20261228_1100.zip`（main `d33b390`、PR #177・#178・#182 まで）と組で使う。#128 が働くのは、抽出ロイド君の PR #178 が入った版が朝の一括（batch_stop_pre）を取ったとき。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.6.2。**Windows の実機では検証していない**（KI-08）。
- 設定の項目は増えていない。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。

## 0.6.1（2026-12-28）

- 配布物: `nakayoshikun_latest_20261228_0930.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `92969fc`（PR #126 まで）にその PR を足したもの）。`git archive` で作るので、中身は Git で追跡しているファイルだけ。
- 版の判定: 修正。0.6.0 との違いは #126 だけ: 一括終了（stop_all.bat）が、erume の操作画面の記録が無い・壊れているときに、配信の途中の erume を強制で止めていたのを直した。確かめられないときは止めずに知らせる。
- 抽出ロイド君は 0.6.0 のときと同じ `extractor-droid-no1_latest_20261228_0855.zip`。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.6.1。**Windows の実機では検証していない**（KI-08）。
- 設定の項目は増えていない。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。

## 0.6.0（2026-12-28）

- 配布物: `nakayoshikun_latest_20261228_0915.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `6fe26a0`（PR #116 まで）にその PR を足したもの）。`git archive` で作るので、中身は Git で追跡しているファイルだけ。
- 版の判定: 副。変更の一覧は [CHANGELOG.md](CHANGELOG.md) の「0.6.0」。
- 主に入ったもの: 答え合わせの◎の数え漏れの修正（#118）・朝の予想の待ちを合計30分で打ち切る（#117）・抽出ロイド君の「取得中」の取り違えの修正（#119）・一括終了で配信の途中の erume を強制で止めない（#116）・同じ予想を1度に1つだけにする（#114）・1日1回の自動の控え（#120、`backups/` に10世代。既定は入）・統合自動運転（#104）。
- **統合自動運転（autopilot.bat）は、自分で起動しなければ動かない**。setup・start_all・画面・毎日の自動実行からは起動しない。配信は既定で「配信禁止」（config/autopilot.toml `[deliver] mode = "forbid"`）。
- 抽出ロイド君は `extractor-droid-no1_latest_20261228_0855.zip`（main `38465bf`、PR #176・#179〜#181 まで）と組で使う。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.6.0。**Windows の実機では検証していない**（KI-08）。
- 設定の項目が増えた（control.toml の `[link]`・`[backup]`、collect.toml の `reserve_min`、autopilot.toml）。古い `*.local.toml` はそのまま使える。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。

## 0.5.0（2026-12-28）

- 配布物: `nakayoshikun_latest_20261228_0830.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `8c13987`（PR #112・#113 まで）にその PR を足したもの）。`git archive` で作るので、中身は Git で追跡しているファイルだけ。
- 版の判定: 副。変更の一覧は [CHANGELOG.md](CHANGELOG.md) の「0.5.0」。
- 主に入ったもの: 「一緒に起動」が受け渡しフォルダの設定でも動く・別の日の空売り規制を「そろった」としない・画像を置くときのやり直し・動いている版の表示・予想ごとの版と証拠（#112）。
- 抽出ロイド君は 0.4.0 のときと同じ `extractor-droid-no1_latest_20261228_0700.zip`（変えていない）。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.5.0。**Windows の実機では検証していない**（KI-08）。
- 設定の項目は増えていない。古い `*.local.toml` はそのまま使える。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。入れ替わったかは、メイン画面の題名の「仲良し君 0.5.0」で確かめる。

## 0.4.0（2026-12-28）

- 配布物: `nakayoshikun_latest_20261228_0700.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `31d5e9a`（PR #111・#108 まで）にその PR を足したもの。main にマージすると同じ中身になる）。`git archive` で作ったので、中身は Git で追跡しているファイルだけ（data/・out/・logs/ の中身・.venv/・`*.local.toml` は入らない）。
- 版の判定: 副（機能と設定の項目を足した。predict.json の schema_version 1.0・SQLite の表の形は 0.3.0 と同じ）。変更の一覧は [CHANGELOG.md](CHANGELOG.md) の「0.4.0」。
- 主に入ったもの: 1日前の相場で翌日の予想を出す不具合の修正（#100）・空売り規制の一覧に外国株が1つあるだけで予想が止まる不具合の修正（#108）・備考にニュースの内容、同じ銘柄を2回載せない（#101）・古い／無いデータを「データの注意」に書く（#102）・☆の解除時刻を備考に（#111）・JAX の値幅表が無い日の値幅の計算（#97）・`_READY` の廃止（#95）・総合テストで見つけた不具合の修正（#96）・抽出の打ち切り 240 分（#93）・「抽出ロイド君で抽出」の終わり方（#92）・肥しの窓口からの受け取り（#103、既定は使わない）。
- **抽出ロイド君も一緒に入れ替える**: ☆の解除時刻（#111）は、抽出ロイド君の `cli.py minute`（抽出ロイド君の PR #175、main `ba5deb2`）が要る。同じ日に `extractor-droid-no1_latest_20261228_0700.zip` を置いた。古い抽出ロイド君のままでも、備考に時刻が入らないだけでほかは動く。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.4.0（Linux の作業環境の全テストと zip の中身）。**この版は Windows の実機では検証していない**（KI-08）。
- 前の版から設定が増えた（collect.toml の [release_times]・[koyashi]、control.toml の `[substitute] jax_missing`）。古い `*.local.toml` はそのまま使える（足りない項目は既定で動く。`ready_mode`・`ready_marker` が残っていても無視する）。入れ替えの手順は [BACKUP_RESTORE.md](BACKUP_RESTORE.md) 3章。

## 0.3.0（2026-12-22）

- 配布物: `nakayoshikun_latest_20261222_1640.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: 版を上げた PR のブランチの先頭（main `e6a6b99`（PR #89・#90 まで）にその PR を足したもの。main にマージすると同じ中身になる）。`git archive` で作ったので、中身は Git で追跡しているファイルだけ（data/・out/・logs/ の中身・.venv/・`*.local.toml` は入らない）。
- 版の判定: 副（機能と設定の項目を足した。predict.json の schema_version 1.0・rule_version v4・SQLite の表は 0.2.0 と同じ）。変更の一覧は [CHANGELOG.md](CHANGELOG.md) の「0.3.0」。
- 主に入ったもの: 予想に足りないデータだけを抽出ロイド君に取らせる（#89、[gapfill]）・ストップ高・安の予想の検証結果の資料（#90、プログラムは変えていない）。実際に取りに行くのは「設定 → 抽出ロイド君」の「集めても足りないデータがあれば、抽出ロイド君に自動で取らせてから集め直す」（[auto_extract].enabled、既定は切）を入にしたときだけ。切のままなら何を取ればよいかの警告と data/raw/<日>/.gapfill.json だけ。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.3.0（Linux の作業環境の全テストと zip の中身）。**Windows の実機では検証していない**（KI-08）。
- 前の版から設定が増えた（collect.toml の [gapfill]。古い `*.local.toml` はそのまま使える。足りない項目は既定で動く）。上書きで更新したら `setup.bat` をもう一度流す（足りないものだけ入れる）。
- 2026-12-21 の `nakayoshikun_latest_20261221_1848.zip` は版を上げずに配った「0.2.0＋未リリース」で、プログラムは 0.3.0 と同じ。

## 0.2.0（2026-12-20）

- 配布物: `nakayoshikun_latest_20261220_1835.zip`（プロジェクトの共有フォルダ release/）。対応するコミット: PR #88 のブランチ `claude/project-thread-d8tt0g` の先頭（main `dfc19ba` に PR #87 と #88 を足したもの。main にマージすると同じ中身になる）。`git archive` で作ったので、中身は Git で追跡しているファイルだけ（data/・out/・logs/ の中身・.venv/・`*.local.toml` は入らない）。
- 版の判定: 副（機能と設定の項目を足した。predict.json の schema_version 1.0・rule_version v4・SQLite の表は 0.1.0 と同じ）。変更の一覧は [CHANGELOG.md](CHANGELOG.md) の「0.2.0」。
- 主に入ったもの: 抽出ロイド君の日付フォルダの取り込み・実行中ログ・T_N_E での受け渡し（#62〜#66・#69）・既知の問題の修正（#67）・erume の9列画像（#68）・縦スクロールバー（#71）・4本値の代用と自動の代用（#72・#76）・3アプリの見守りモニターと一緒に起動（#77・#79）・予想する日（#78）・メイン画面の一括ボックス「予想を出す」「結果を出す」・erume の配信設定を仲良し君から変える（#87）・取得一覧 12/15〜12/17 版との突き合わせ。
- 検証: [TEST_REPORT.md](TEST_REPORT.md) の TEST-REL-0.2.0（Linux の作業環境の全テストと zip の中身）。**Windows の実機では検証していない**（[RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) 3章は NOT TESTED。KI-08）。
- 前の版から設定が増えた（古い `*.local.toml`・gui.local.toml はそのまま使える。足りない項目は既定で動く。[MIGRATIONS.md](MIGRATIONS.md)）。上書きで更新したら `setup.bat` をもう一度流す（足りないものだけ入れる）。
- 0.1.0 の後に版を上げずに配った zip（`nakayoshikun_latest_20261213_2100.zip`〜`nakayoshikun_latest_20261216_1624.zip`）は「0.1.0＋未リリースの途中まで」で、どれも 0.2.0 より古い。消してはいない（KI-10・TD-23）。

## 0.1.0（初期管理ベースライン、2026-12-13）

- 対応するコミット: main `4969cd2`（PR #61 まで）。対応する配布物: `nakayoshikun_latest_20261213.zip`。
- 中身: [FEATURES.md](FEATURES.md) の「実装済み」すべて。変更の一覧は [CHANGELOG.md](CHANGELOG.md)。
- 検証: Linux の作業環境での自動テスト・コマンドの実行は [TEST_REPORT.md](TEST_REPORT.md)。**Windows の実機では検証していない**（BLOCKED）。
- 既知の問題: [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

### 使う人への注意

- 初めて使う PC は `setup.bat` を1回ダブルクリックする。前の版を使っていた PC でも、もう一度 `setup.bat` を流すと足りない分だけ足す（入っているライブラリはアップグレードしない）。
- `config/*.local.toml`・`data/`・`out/`・`logs/` は zip に入っていない。上書きで更新しても、PC ごとの設定とデータは残る（[BACKUP_RESTORE.md](BACKUP_RESTORE.md)）。
- 予想の閾値（`strategies/stop_next_day.toml`）は `rule_version = "v4"`。1週間保有・長期目線は `v0-draft`（検証前の仮置き）。

## 次のリリースで入るもの（main に入っていて、まだ配布していない）

- PR #62（#66 でマージ）: 抽出ロイド君の data・output 日付フォルダからの取り込み・前日/当日の確認（`daycheck`）・実行中ログ画面
- PR #64・#66: T_N_E フォルダでの受け渡し（取りに行く・提供画像と予想タイプ別の結果を置く・セット）。#63 の中身も #66 に入った
- PR #65: この docs/ の管理資料（プログラムは変えていない）

（2026-12-20 追記: ここに書いたものは、ほかの変更と一緒に 0.2.0 で配布した。上の「0.2.0」の節。）詳しくは [CHANGELOG.md](CHANGELOG.md) の「0.2.0」。配布物を作るときは、前の版から設定（`[folders]`・`[tne]`・`live_button`）が増えたことを使う人に知らせる（古い `*.local.toml` はそのまま使える）。リリースするときは [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) を通し、ここに1節足す。
