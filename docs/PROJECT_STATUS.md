# 現在の開発・稼働状況（PROJECT_STATUS）

調べた時点: 2026-12-13 19〜20 時台（日本時間）。基準: main `91c86e6`（PR #66 まで）。初期管理ベースラインは `4969cd2`（0.1.0）。

## ひとことで

- 予想（翌日S高S安）・答え合わせ・メイン画面・自動読み込み・一括起動/終了までそろっている。バージョンは 0.1.0（今回を初期管理ベースラインとした）。
- 開発は 2026-12-08 に始まり、12-13 までの6日間で PR 64 本がマージされた（#1〜#66 のうち #10・#63 は閉じた。[CHANGELOG.md](CHANGELOG.md)）。
- 動作の確認は Linux の作業環境と GitHub の CI だけ。**Windows 実機での確認の記録は無い**（2026-12-13 の時点。いまは下の表。[TEST_REPORT.md](TEST_REPORT.md)・[KNOWN_ISSUES.md](KNOWN_ISSUES.md) KI-08）。

## いまの状況（2026-12-23）

下の「開発の状況」より後ろは 2026-12-13 の調べの記録として残してある。いまの値はこの表が正。

| 項目 | 状況 |
|---|---|
| 版 | 0.4.0（2026-12-28 配布 `nakayoshikun_latest_20261228_0700.zip`、main `31d5e9a`（PR #111・#108 まで）＋版を上げた PR）。この表のほかの行は 2026-12-23 の調べのまま |
| 基準 | main `9058554`（PR #97 まで）＋ PR #96 |
| 開いている PR | #94（ストップ高・安の検証の資料だけ）と PR #96（2026-12-23 11 時台） |
| CI | 止めてある（2026-12-20・D-29）。全テストは PR ごとに手元で流す |
| コードの量 | stoppred/・plugins/ の Python 約 35,000 行、テスト 64 ファイル |
| 自動テスト | 3.12＋画面: 760 件・3.11 と 3.13: 各 733 件が成功（全部を流して落ちた 1 件はテストを直し、そのファイルだけ流し直した分を含む）。skip は 2・25・25（画面・フォント・Windows が要るもの）（TEST_REPORT 11章 E） |
| Windows 実機 | 利用者の PC で main（PR #97 まで）が動いている。セットアップ・一括起動/終了・二重起動防止・稼働チェック・T_N_E を確認。全テストは 721 passed・1 failed（テスト側。PR #96 で直した）・1 件は終わらず外した（TEST_REPORT 11章 G・W）。PR #96 はまだ入れていない |
| 既知の問題 | KI-01〜43 のうち未対応・判断待ちは KI-08（実機の残り）・10・11・17・22・25・35・36・39・40・42・43。注意として残すもの KI-14 |
| いま困っていること | JAX のサイトがこの PC からの取得を断っていて（HTTP 403）、値幅表が 12/14 を最後に取れていない。そのため 12/23 朝の予想は必須データ不足で終了コード 1（KI-25）。PR #97 で、値幅表が無い日も東証の決まりで計算して予想を出すようにした（利用者の PC の実データのコピーで最後まで出た）。JPX株価が 6 銘柄しか無く候補が少ない（KI-40）。朝の予想が 7:30 に遅れた（KI-39） |

## 開発の状況（2026-12-13 の調べ）

| 項目 | 状況 |
|---|---|
| main の最新 | `91c86e6`（2026-12-13 19:48 JST、PR #66 のマージ。#62・#64 を含む） |
| CI | main `4969cd2` で Python 3.11・3.13 とも success（GitHub Actions、Linux）。main `91c86e6` を取り込んだ PR #65（`47010a9`）でも両方 success |
| 開いている PR | #65（この資料）だけ（2026-12-13 20 時台） |
| 作業中（別の作業） | 見つけた問題（[KNOWN_ISSUES.md](KNOWN_ISSUES.md)）の修正を別の作業で進める（2026-12-13 に決まった）。直ったら [TODO.md](TODO.md) TD-10〜TD-16 のとおり資料を直す |
| 配布物 | 2026-12-28 追記: 最新は `nakayoshikun_latest_20261228_0700.zip`（版 0.4.0、main `31d5e9a`＋版を上げた PR。[RELEASE_NOTES.md](RELEASE_NOTES.md)）。この表のほかの行は 2026-12-13 の調べのまま |
| コードの量 | stoppred/・plugins/ の Python 約 29,000 行（gui/app.py が 3,042 行で最大）、テスト 48 ファイル（test_*.py。ほかに共通部品3本と tests/fixtures/ のデータ73本） |
| 作った人 | コミットの作者は Claude 116・rxo-1-2-3 52・yamadataroudesu432-lang 2（`git log`、main `91c86e6` まで） |

### 0.1.0（初期ベースライン `4969cd2`）の後に main に入ったもの

| PR | 変わったファイル（PR の差分から） | この資料への反映 |
|---|---|---|
| #64・#66（#62 を含む。#63 の中身も入った） | config/collect.toml・control.toml・gui.toml・logs/README.txt・README.md・docs/guide・docs/manual・stoppred/__main__.py・collect.py・extractor.py・imaging.py・tne.py（新）・core/dayfolders.py（新）・gui/app.py・gui/livelog.py（新）・gui/settings.py・gui/state.py・ptypes/runner.py・tests 5本（conftest.py・test_dayfolders.py・test_livelog.py・test_tne.py ほか）。24 ファイル | 2026-12-13 20 時台に、この docs/ の全資料を main `91c86e6` に合わせた（PR #65） |

## 稼働の状況

| 項目 | 状況 |
|---|---|
| 利用者の PC での稼働 | 未確認（この調査からは利用者の PC の out/・logs/ を見られない） |
| 毎日の自動実行 | setup が登録する作り。登録されているかは利用者の PC で `health_check.bat --full` か メイン画面「自動実行の記録」タブで見る |
| 外部アプリ | 抽出ロイド君（入力側）・erume（配信側）。どちらも別のリポジトリで、ここには無い |
| 予想の成績 | 未確認（data/history/<パターン>/records.csv は利用者の PC にある）。設計書・README には、過去の予想記録 680 件と 12/07 の実データでの確認結果が書かれている |

## 品質の状況

- 自動テスト: PR #67（main `7a536c6` を取り込んだもの）で、Linux の Tk 8.6・Tk 9.0（2回）・tkinter なし、GitHub の Linux 3.11・3.13 と Windows 3.12 のすべてで失敗 0（TEST_REPORT 10章）。Windows 実機での BAT・画面の確認はまだ（KI-08）。
- 既知の問題は 19 件（高は無し・中 8・低 11）。PR #67 で 13 件を対応済みにし、残りは 6 件（KI-08 Windows 実機の確認・KI-09 版の管理・KI-10 古い zip・KI-11 閾値・KI-14 pandas 4 の注意・KI-17 見本の画像。どれも利用者の判断・実機・記録待ち）。[KNOWN_ISSUES.md](KNOWN_ISSUES.md)。
- 実データの答え合わせは 12/07 のデータで提供スペース 20/20 一致を自動テストが見ている（README 8章）。
