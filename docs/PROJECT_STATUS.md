# 現在の開発・稼働状況（PROJECT_STATUS）

調べた時点: 2026-12-13 19 時台（日本時間）。基準: main `4969cd2`。

## ひとことで

- 予想（翌日S高S安）・答え合わせ・メイン画面・自動読み込み・一括起動/終了までそろっている。バージョンは 0.1.0（今回を初期管理ベースラインとした）。
- 開発は 2026-12-08 に始まり、12-13 までの6日間で PR 61 本がマージされた（[CHANGELOG.md](CHANGELOG.md)）。
- 動作の確認は Linux の作業環境と GitHub の CI だけ。**Windows 実機での確認の記録は無い**（[TEST_REPORT.md](TEST_REPORT.md)・[KNOWN_ISSUES.md](KNOWN_ISSUES.md) KI-08）。

## 開発の状況

| 項目 | 状況 |
|---|---|
| main の最新 | `4969cd2`（2026-12-13 17:11 JST、PR #58 のマージ。#59〜#61 もこれより前に入っている） |
| CI | main `4969cd2` で Python 3.11・3.13 とも success（GitHub Actions、Linux） |
| 開いている PR | #62（抽出ロイド君の data・output 日付フォルダの取り込み・前日/当日の確認・実行中ログ画面。マージ待ち）、#63（T_N_E フォルダで保存先と受け渡しを統一。#62 の上に積んだもの） |
| 作業中（別の作業） | T_N_E 保存先の作業（PR #63）。PR #63 の本文には「erume が見る画像フォルダの形」「予想タイプ一覧の付記（3・1・no）の意味」をユーザーに確認中と書かれている |
| 配布物 | `nakayoshikun_latest_20261213.zip`（main `4969cd2` と同じ中身） |
| コードの量 | stoppred/・plugins/ の Python 約 27,500 行（gui/app.py が 3,013 行で最大）、テスト 45 ファイル（test_*.py。ほかに共通部品3本と tests/fixtures/ のデータ73本） |
| 作った人 | コミットの作者は Claude 111・rxo-1-2-3 50・yamadataroudesu432-lang 2（`git log`） |

### PR #62・#63 で変わる予定のもの（参考。main には無い）

| PR | 変わるファイル（PR の差分から） | この資料への影響 |
|---|---|---|
| #62 | config/collect.toml・config/gui.toml・docs/guide/index.html・docs/manual/index.html・logs/README.txt・stoppred/__main__.py・collect.py・core/dayfolders.py（新）・extractor.py・gui/app.py・gui/livelog.py（新）・gui/settings.py・gui/state.py・tests 2本 | マージされたら FEATURES・SPECIFICATION・SCREEN_REFERENCE・CONFIGURATION・FILE_REFERENCE・CHANGELOG を直す |
| #63 | config/control.toml・docs/guide/index.html・stoppred/__main__.py・collect.py・control.py・core/dayfolders.py・core/tne.py（新）・gui/settings.py・imaging.py・ptypes/runner.py・tests/conftest.py・tests/test_tne.py（新） | 同上。新しいコマンド `tne`・環境変数 `STOPPRED_TNE_ROOT`・設定 `[tne]` が増える |

## 稼働の状況

| 項目 | 状況 |
|---|---|
| 利用者の PC での稼働 | 未確認（この調査からは利用者の PC の out/・logs/ を見られない） |
| 毎日の自動実行 | setup が登録する作り。登録されているかは利用者の PC で `health_check.bat --full` か メイン画面「自動実行の記録」タブで見る |
| 外部アプリ | 抽出ロイド君（入力側）・erume（配信側）。どちらも別のリポジトリで、ここには無い |
| 予想の成績 | 未確認（data/history/<パターン>/records.csv は利用者の PC にある）。設計書・README には、過去の予想記録 680 件と 12/07 の実データでの確認結果が書かれている |

## 品質の状況

- 自動テスト: Linux（Tk 9.0）で 501 件中 1 件だけ失敗（画面の表示倍率のテスト。環境の差とみている）。計算のテストはすべて通過。
- 既知の問題は 17 件（高は無し・中 6・低 11）。[KNOWN_ISSUES.md](KNOWN_ISSUES.md)。
- 実データの答え合わせは 12/07 のデータで提供スペース 20/20 一致を自動テストが見ている（README 8章）。
