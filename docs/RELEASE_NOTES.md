# リリース情報（RELEASE_NOTES）

## 配布のしかた（今わかっていること）

- このリポジトリには、GitHub の Release やタグは無い（今回 `git tag` は空、Release も見つからない）。
- 配布物として確かめられたのは、プロジェクトの共有フォルダ `release/` に置かれた zip の2本だけ。

| 配布物 | 置かれた日時 | 中身 | 今回の確認 |
|---|---|---|---|
| `nakayoshikun_latest_20261212.zip` | 2026-12-12（ファイルの更新時刻 15:51 UTC） | 286 ファイル。PR #40〜#48 を統合した PR #49 のころの main | main `4969cd2` と比べると 47 ファイルが違い、PR #52 以降のファイル（store.py・errorcodes.py など）が無い。古い版 |
| `nakayoshikun_latest_20261213.zip` | 2026-12-13（同 08:18 UTC） | 311 ファイル | **全 311 ファイルが main `4969cd2` と同じ中身**（md5 で照合）。今の main `91c86e6`（PR #66 まで）より古く、日付フォルダの取り込み・実行中ログ・T_N_E は入っていない |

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

詳しくは [CHANGELOG.md](CHANGELOG.md) の「未リリース」。版の番号（0.2.0 など）と配布の日は未定。配布物を作るときは、前の版から設定（`[folders]`・`[tne]`・`live_button`）が増えたことを使う人に知らせる（古い `*.local.toml` はそのまま使える）。リリースするときは [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) を通し、ここに1節足す。
