# 仲良し君 管理資料（docs/）の入口

この docs/ フォルダは、**2026-12-13 時点の main（コミット `91c86e6`、PR #66 まで）を調べて書いた管理資料**です。そのあとの変更は PR ごとに足していて、最後に全体を実装と突き合わせたのは 2026-12-23（main `5eb5f8f`、PR #95 まで＋PR #96。[TEST_REPORT.md](TEST_REPORT.md) 11章）です。
過去の構想ではなく、実際にリポジトリにあるコードと設定を正としています。確かめられなかったことは「未確認」と書いています。

- 利用者向けの詳しい説明の正本は、ルートの [README.md](../README.md)（取扱説明書）です。この資料はそれを置き換えず、要点と参照先をまとめます。
- 現在のバージョン: [VERSION](VERSION)（`0.3.0`、2026-12-22 配布。初期管理ベースラインは 2026-12-13 の `0.1.0`。詳しくは [CHANGELOG.md](CHANGELOG.md)）

## プロジェクトの概要

仲良し君（Python パッケージ名 `stoppred`）は、東証の銘柄から **翌営業日にストップ高になりそうな10銘柄・ストップ安になりそうな10銘柄** を、
AI を使わない決まった計算だけで出す Windows 向けのツールです（macOS・Linux でも動く作り）。同じ入力からは同じ結果が出ます。

- 入力: 別アプリ「抽出ロイド君（extractor-droid-no1）」が取ったファイル（JPX・JAX・Japannext PTS・TDnet など）を `data/raw/<日付>/` に集める。
- 出力: `out/<日付>/<パターン>/` に `predict.json`・`predict.xlsx`・`run.log`・`status.json`・終わりの合図 `_DONE`。答え合わせは `judge.json`・`_JUDGED`。
- 配信: 別アプリ「erume」が out フォルダを読んで配信する（仲良し君からは任意で `[notify]` で知らせる）。
- アプリどうしはファイルだけでつながり、仲良し君は Web サーバーを持たない（使うポートは無い）。

## 導入（Windows）

1. フォルダの `setup.bat` をダブルクリック（Python 3.11 以上を探し、無ければ winget で 3.12 を入れる → `.venv` → 足りないライブラリだけ入れる → `python -m stoppred setup`）。
2. 次からは デスクトップの「仲良し君」か `main.bat`（メイン画面だけ）、または `start_all.bat`（自動読み込み＋メイン画面）。
3. 止めるときは `stop_all.bat`、様子を見るときは `health_check.bat`。

macOS は `setup.command` / `main.command`、Linux は `bash setup.sh` / `bash main.sh`。手順の詳細は [USER_MANUAL.md](USER_MANUAL.md) と [README.md 1章](../README.md)。

## 資料の一覧

| 種類 | 資料 | 中身 |
|---|---|---|
| 基本 | [VERSION](VERSION) | 現在のバージョン |
| 基本 | [CHANGELOG.md](CHANGELOG.md) | 変更履歴（Git と PR #1〜#66 から確認できた分だけ） |
| 基本 | [RELEASE_NOTES.md](RELEASE_NOTES.md) | リリース情報（配布 zip） |
| 基本 | [PROJECT_STATUS.md](PROJECT_STATUS.md) | 現在の開発・稼働状況 |
| 基本 | [FEATURES.md](FEATURES.md) | 機能一覧（実装済み・一部・既定オフ・未実装） |
| 基本 | [ROADMAP.md](ROADMAP.md) | 根拠のある今後の改善候補 |
| 基本 | [TODO.md](TODO.md) | 未完了事項 |
| 利用者 | [USER_MANUAL.md](USER_MANUAL.md) | 操作説明書（起動・終了・毎日の流れ） |
| 利用者 | [FAQ.md](FAQ.md) | よくある質問 |
| 利用者 | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | トラブル対応 |
| 利用者 | [SCREEN_REFERENCE.md](SCREEN_REFERENCE.md) | 画面・ボタン・入力項目 |
| 技術 | [SPECIFICATION.md](SPECIFICATION.md) | 現在の機能仕様 |
| 技術 | [ARCHITECTURE.md](ARCHITECTURE.md) | システム構成図 |
| 技術 | [TECHNICAL_REFERENCE.md](TECHNICAL_REFERENCE.md) | コマンド・終了コード・ファイルの形・内部の流れ |
| 技術 | [API_REFERENCE.md](API_REFERENCE.md) | Python API・ファイルでの受け渡し（HTTP API は無い） |
| 技術 | [DATABASE.md](DATABASE.md) | SQLite（data/store/nakayoshi.sqlite）の表 |
| 技術 | [CONFIGURATION.md](CONFIGURATION.md) | 設定ファイルと項目 |
| 技術 | [DEPENDENCIES.md](DEPENDENCIES.md) | 依存ライブラリ・外部サービス |
| 技術 | [FILE_REFERENCE.md](FILE_REFERENCE.md) | 全ファイルの役割一覧 |
| 技術 | [GENERATED_FILES.md](GENERATED_FILES.md) | 動いたときに作る・書き換えるファイルの定義（名前の決まり・場所・中身・いつ・切り替え。抽出ロイド君・erume の分も） |
| 技術 | [DEVELOPMENT.md](DEVELOPMENT.md) | 開発・保守手順 |
| 品質・安全 | [TEST_REPORT.md](TEST_REPORT.md) | 動作検証結果（最新は 11章＝2026-12-23 の総合テスト。PASS / FAIL / NOT TESTED / BLOCKED） |
| 品質・安全 | [KNOWN_ISSUES.md](KNOWN_ISSUES.md) | 既知の問題（直したものは「対応済み」と日付） |
| 品質・安全 | [SECURITY.md](SECURITY.md) | 秘密情報・通信・権限 |
| 品質・安全 | [BACKUP_RESTORE.md](BACKUP_RESTORE.md) | バックアップ・復元 |
| 品質・安全 | [MIGRATIONS.md](MIGRATIONS.md) | データ移行記録 |
| 品質・安全 | [CHANGE_IMPACT.md](CHANGE_IMPACT.md) | 変更したときに影響する場所 |
| 品質・安全 | [DECISIONS.md](DECISIONS.md) | 設計判断の記録 |
| 品質・安全 | [ストップ高安の検証_2026-12.md](ストップ高安の検証_2026-12.md) | ストップ高・安の予想の検証結果（採用候補・棄却・保留した条件。プログラムは変えていない） |
| 品質・安全 | [使えていないデータ_2026-12-26.md](使えていないデータ_2026-12-26.md) | 抽出ロイド君が取れるのに、まだ予想に使っていないデータの一覧（プログラムは変えていない） |
| 品質・安全 | [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) | リリース前チェック |
| ルール | [PROJECT_RULES.md](PROJECT_RULES.md) | 変更のたびにどの資料を直すか |

## 前からある資料（今回は中身を変えていない）

| 資料 | 対象 | 中身 |
|---|---|---|
| [../README.md](../README.md) | 利用者・開発者 | 取扱説明書の正本（導入・毎日の操作・出力・設定・自動実行・テスト） |
| [manual/index.html](manual/index.html) | 開発者 | README を HTML にした取扱説明書（ブラウザで開く。検索つき） |
| [guide/index.html](guide/index.html) | 非技術者 | 操作ガイド（メイン画面の ヘルプ → 操作ガイド） |
| [設計書.md](設計書.md) | 開発者 | 目的・仕様・計算の定義・ルール・想定エラー E01〜E21・工程・担当 |
| [トリガーとオプション機能.md](トリガーとオプション機能.md) | 開発者 | 予想のトリガー・オプションボタン・画像の列・ファクトチェック・状況モニター |
| [提供スペース画像の仕様.md](提供スペース画像の仕様.md) | 開発者 | 配信画像の寸法・フォント・色 |
| [予想タイプ一覧.md](予想タイプ一覧.md) | 開発者 | 予想タイプ（短期1〜16・L1〜L11・G1〜G11） |
| [データ棚卸し_2026-12-08.md](データ棚卸し_2026-12-08.md) | 開発者 | 入力ファイルの実物の時刻・列（最後の章が最新） |
| [HANDOFF_A.md](HANDOFF_A.md) | 開発者 | 2026-12-08 の A→B 引き継ぎメモ（履歴資料） |

## この資料の前提

- 基準: main `91c86e6`（2026-12-13 19:48 JST、「Merge pull request #66」）。PR #66 まで（#62・#64 を含む）入っている。初期管理ベースライン（版 0.1.0）は、その前の `4969cd2`（PR #61 まで）。
- まだ main に入っていない作業: この資料（PR #65）のほかには無い（2026-12-13 20 時台）。0.1.0 の後に入った日付フォルダの取り込み・実行中ログ・T_N_E は、各資料に入れてある。
- 調べた環境は Linux（クラウドの作業環境）。Windows の実機では何も動かしていない。Windows でしか確かめられない項目は BLOCKED（[TEST_REPORT.md](TEST_REPORT.md)）。（これは 2026-12-13 の調査のときの前提。2026-12-22〜23 に利用者の PC で確かめた分は TEST_REPORT 11章 G）
