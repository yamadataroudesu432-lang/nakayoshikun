# 変更影響管理（CHANGE_IMPACT）

何かを変えるとき、ほかにどこが動くかの早見表。コードの import と、設定・ファイルの読み書きから作った（基準 main `91c86e6`、PR #66 まで）。
変更を出すときは、下の「変更の記録」に1行足す。

## 1. 影響の大きい場所

| 変えるもの | 影響する所 | 一緒に確かめるテスト | 直す資料 |
|---|---|---|---|
| `stoppred/contracts.py`（★） | loaders・features・strategies・writers・SQLite の t_<表>・api | 全テスト | SPECIFICATION・API_REFERENCE・DATABASE・MIGRATIONS |
| `schemas/predict.schema.json`・`writers/json.py`（★） | **erume**（predict.json を読む）・メイン画面・export・imaging | test_writers・test_contracts | API_REFERENCE・CHANGELOG（schema_version） |
| `writers/status.py`（_DONE・_JUDGED） | **erume**（合図を待つ）・watch・doctor・メイン画面 | test_writers・test_watch | SPECIFICATION 7章 |
| `config/sources.toml`（論理名★）・`config/layouts/` | loaders・collect・readiness・diagnose・source_info.toml・export | test_real_1207・test_layout・test_collect | CONFIGURATION・SPECIFICATION |
| `strategies/stop_next_day.toml`・`stoppred/strategies/stop_next_day/` | 予想の結果・到達率・calibrate・scout | test_stop_next_day・test_real_1207・test_calibrate | SPECIFICATION 2章・CHANGELOG（rule_version） |
| `stoppred/__main__.py` のコマンド名・引数 | **BAT・scripts/*.bat・メイン画面のボタン・setup が登録するタスク・erume の [notify] command** | test_scripts・test_gui・test_setup | TECHNICAL_REFERENCE・USER_MANUAL・SCREEN_REFERENCE |
| `stoppred/tools/launcher.py` | start_all / stop_all / health_check / setup.bat | test_launcher | USER_MANUAL 3章・TROUBLESHOOTING・TEST_REPORT |
| `stoppred/tools/setup_env.py` | Windows のタスク スケジューラ・ショートカット・crontab | test_setup | USER_MANUAL 2章・RELEASE_CHECKLIST（Windows 実機） |
| `*.bat` | Windows の起動・自動実行（CRLF・UTF-8・1行目 ASCII が崩れると動かない） | test_encoding・test_scripts | USER_MANUAL・TECHNICAL_REFERENCE |
| `stoppred/watch.py` | 常駐の重さ・ログオン時のタスク・状況モニター | test_watch・test_triggers_options | SPECIFICATION 6章 |
| `stoppred/core/store.py`・`ptypes/runner.py`・`ptypes/bars.py` | data/store/nakayoshi.sqlite の表 | test_store・test_ptypes | DATABASE・MIGRATIONS |
| `stoppred/evaluate/judge.py`（records.csv） | 較正・期間別の成績・カレンダー・doctor | test_judge・test_calendar_stats | DATABASE 4章・MIGRATIONS |
| `stoppred/gui/*` | 画面・ツールチップ（state.HELP） | test_gui（xvfb）・test_zoom | SCREEN_REFERENCE・USER_MANUAL・docs/guide |
| `config/*.toml` の既定値 | その機能の既定のふるまい（*.local.toml がある PC では上書きされている） | その機能のテスト | CONFIGURATION |
| `pyproject.toml` の依存 | setup.bat の `launcher deps`・CI・配布 | CI | DEPENDENCIES・VERSION |
| `stoppred/tne.py`（T_N_E のフォルダ名・画像の名前） | **erume**（`提供画像/予想画像・結果画像/<予想日>.png` を読む。erume の scripts/lib/tne.py）・**抽出ロイド君**（`抽出ロイド君out/` に書く）・collect・imaging・ptypes/runner・設定画面 | test_tne・test_collect・test_ptypes | API_REFERENCE 3章・SPECIFICATION 1・7章・CONFIGURATION・MIGRATIONS |
| `stoppred/core/dayfolders.py`・`config/collect.toml [folders]` | collect・predict の前の確認（daycheck）・設定画面の抽出ロイド君タブ | test_dayfolders・test_collect | SPECIFICATION 1章・CONFIGURATION |
| `stoppred/gui/livelog.py` | メイン画面の右側・F9・logs/実行中ログ.log | test_livelog・test_gui | SCREEN_REFERENCE・USER_MANUAL |
| `stoppred/errorcodes.py` | 画面のタブ「エラーコード」・`codes` | test_intake_dock_codes | TROUBLESHOOTING |

外のアプリ（太字）に影響する変更は、erume・抽出ロイド君の側の確認が要る。

## 2. 変更の記録

変更ごとに1行。「直した資料」に、直さなかった資料とその理由も書く（[PROJECT_RULES.md](PROJECT_RULES.md)）。

| 日付 | PR | 変えたもの | 影響を確かめた所 | 直した資料（直さなかった理由） |
|---|---|---|---|---|
| 2026-12-14 | #76（代用の自動探索） | core/autosub.py（新規）・loaders/__init__.py（_auto・substitute に how・keep・元ファイル）・core/readiness.py（data_quality の source_file・rows・auto、assess の「代用する」）・features/__init__.py（meta.substitutes）・api.py（記録を書く）・writers/log.py（run.log の代用の行）・ptypes/__init__.py（DataProbe が見出しと代用した表も見る）・ptypes/runner.py（代用で出せたタイプ・新しいタイプの候補）・control.py・gui/settings.py・config/control.toml・core/layout.py（説明だけ）・tests/test_autosub.py | test_autosub・test_quote_substitute・test_readiness・test_ptypes・test_watch・全テスト | CHANGELOG・FEATURES・SPECIFICATION（5.1・5.2）・CONFIGURATION・API_REFERENCE・DECISIONS（D-25・D-26）・FILE_REFERENCE・ARCHITECTURE・USER_MANUAL・TEST_REPORT・TODO（TD-20）・docs/guide。直さない: DATABASE（SQLite の表は変えていない）・SCREEN_REFERENCE（タブ・ボタンの数は同じで、オプション機能のタブにチェックが2つ増えただけ。USER_MANUAL と guide に書いた）・トリガーとオプション機能.md（[substitute] はもともと載っていない。CONFIGURATION にまとめた）・VERSION（配布時に上げる決まり） |
| 2026-12-14 | #78（予想する日） | control.py（`[target]`・predict_target・judge_day）・gui/state.py（default_target・judge_date・build_job の答え合わせの日）・gui/app.py（開いたとき・今日・日付の横の説明・設定を変えたら日付も）・gui/settings.py（オプション機能に「予想する日」）・watch.py（時刻トリガーの日）・__main__.py（types run・extractor run の既定の日）・config/control.toml・tests | test_gui・test_triggers_options・test_watch・全テスト（環境A Linux 3.13・xlrd あり、541 passed）。12/14 19:00 を再現して predict・image・evening のコマンドを実際に流した | CHANGELOG・SPECIFICATION・CONFIGURATION・DECISIONS（D-23）・FEATURES・USER_MANUAL・SCREEN_REFERENCE・TEST_REPORT・トリガーとオプション機能.md・README.md・docs/guide。API_REFERENCE: Python API・predict.json・コマンドの引数は変えていない（--date を省いたときの既定だけ）ので不要。DATABASE・MIGRATIONS: データの形は変えない（`[target]` は無くても既定 auto で動く）ので不要。FILE_REFERENCE・ARCHITECTURE: ファイルを足していないので不要 |
| 2026-12-14 | #77 見守りモニター | stoppred/appwatch.py（新規）・stoppred/gui/monitor_window.py（新規）・monitor.bat（新規）・gui/app.py（表示メニューに3項目・一緒に開く・閉じるときに閉じる）・__main__.py（appmonitor）・control.py と config/control.toml（[appmonitor]）・tools/launcher.py（health に1段）・tests/test_appmonitor.py（新規）・tests/test_encoding.py（monitor.bat も確かめる） | 全テスト（環境B 3.12・Xvfb）576 passed。本物の抽出ロイド君（release の zip）と erume の daily.mjs のログで読み取り。予想・答え合わせ・out/monitor の書き方・links は変えていない（読むだけ） | FEATURES・SCREEN_REFERENCE・USER_MANUAL 3章・SPECIFICATION 9b章・CONFIGURATION・TECHNICAL_REFERENCE・API_REFERENCE 6章・SECURITY 2章・ARCHITECTURE・FILE_REFERENCE・TROUBLESHOOTING・README・docs/guide に1章・CHANGELOG・DECISIONS（D-24）・TODO（TD-19）・TEST_REPORT（TEST-MON）。直さなかった: DATABASE・MIGRATIONS（SQLite・records.csv は変えていない。設定は足しただけで無くても既定で動く）・DEPENDENCIES（標準ライブラリだけ）・VERSION・RELEASE_NOTES（版は上げない決まり）・KNOWN_ISSUES（新しい問題は無い。Windows 実機は KI-08・TD-19）・BACKUP_RESTORE（新しく残すデータは無い） |
| 2026-12-13 | （この PR） | gui/vscroll.py（新規）・gui/app.py（中身をスクロールする枠に置く・_need_height・_fit_top・表示メニュー）・gui/livelog.py（切り替えのあとに計り直す）・config/gui.toml（scrollbar）・tests/test_gui.py | test_gui・test_livelog・全テスト（環境B 3.12・Xvfb）。1366×728 と 1920×1040、倍率 100・150・200% で画面を撮って確かめた | CHANGELOG・SCREEN_REFERENCE・FEATURES・CONFIGURATION・FILE_REFERENCE・TEST_REPORT・docs/guide。USER_MANUAL: 手順は変わらないので不要。DATABASE・MIGRATIONS: データは変えないので不要（gui.toml の項目は無くても既定 true で動く） |
| 2026-12-13 | #70 | loaders/__init__.py（dropped にわけ）・core/readiness.py（data_quality の dropped）・features/__init__.py・gui/state.py（level_view の unused・estimate）・gui/app.py（上の帯・足りないデータのタブ・show_missing）・gui/dock.py（ensure_visible）・tests/test_readiness.py | test_readiness・test_gui・全テスト。Xvfb で実データの見本を予想して画面の表示を確かめた | CHANGELOG・KNOWN_ISSUES（KI-21）・API_REFERENCE（data_quality の dropped）・TEST_REPORT。USER_MANUAL・SCREEN_REFERENCE・guide: ボタン・タブ・列は同じで、出る文が増えただけなので不要。CONFIGURATION: 設定は増えないので不要。DATABASE・MIGRATIONS: SQLite・records.csv は変えていないので不要（predict.json に項目が足されるだけで、schema は追加の項目を許す） |
| 2026-12-13 | #68 | stoppred/imaging.py（T_N_E の結果画像を erume の9列で書く・当日終値の列幅 402px）・tests/test_tne.py | test_tne・test_image_style・全テスト | CHANGELOG・KNOWN_ISSUES（KI-20）・TEST_REPORT（U-11）・FEATURES。USER_MANUAL・SCREEN_REFERENCE・guide: 画面・操作は変わらないので不要。CONFIGURATION: 設定の項目は増えないので不要。API_REFERENCE: predict.json・コマンドは変わらないので不要。FILE_REFERENCE: out に image_judge_erume.png が増えるだけでソースのファイルは増えないので不要 |
| 2026-12-13 | #67 | launcher.py（gui の自己登録）・gui/app.py（二重起動・別スレッド）・gui/types_window.py・gui/settings.py・control.py・cleanup.py・core/store.py（prune）・core/unzip.py・writers/image.py・tne.py・tools/setup_env.py（desktop_dir）・setup.sh・setup.bat と health_check.bat の説明・config/control.toml・pyproject.toml（[ods]）・CI・テスト | test_launcher・test_store・test_tne・test_unzip・test_setup・test_livelog・test_zoom・test_gui を足した／直したうえで全テスト（Linux Tk 8.6・Tk 9.0・tkinter なし、GitHub の Linux・Windows）。BAT の中身（コマンド）は変えていない | KNOWN_ISSUES・CHANGELOG・TEST_REPORT・TODO・CHANGE_IMPACT・PROJECT_STATUS・FEATURES・SPECIFICATION 9章・CONFIGURATION・DATABASE・BACKUP_RESTORE・USER_MANUAL 3章・TROUBLESHOOTING・FAQ・ARCHITECTURE・FILE_REFERENCE・DEPENDENCIES・DEVELOPMENT・API_REFERENCE（raise_gui.request）・ROADMAP・RELEASE_CHECKLIST・README・docs/guide に1章。直さなかった: VERSION・RELEASE_NOTES（配布していない）・MIGRATIONS（SQLite の表・records.csv の列は変えていない。設定は足しただけ）・SECURITY（秘密・通信・権限は変えていない）・SCREEN_REFERENCE（設定の項目が2つ増えただけで画面の構成は同じ。項目は CONFIGURATION と guide に書いた）・TECHNICAL_REFERENCE（コマンド・引数は変えていない）・DECISIONS（決まりは変えていない） |
| 2026-12-13 | #65（この資料） | docs/ に管理資料30本を追加、README.md に入口への1行 | プログラム・設定・BAT・テストは変えていない（`git diff origin/main --stat` で docs/ の30本と README.md の1行だけ） | 全資料を新規作成。PR #66（#62・#64 を含む）がマージされた後の main `91c86e6` に合わせて直した。既存の docs/*.md・manual・guide は変えていない（それぞれの PR で直されているため） |
| 2026-12-13 | （この PR）当日の4本値の代用 | loaders/substitute.py（build_quote・daybars・jquote）・loaders/__init__.py・loaders/quote_today.py（途中までの分を残す）・core/readiness.py（status substitute・keep の上書き）・control.py・gui/settings.py・gui/app.py・gui/state.py・config/control.toml・config/source_info.toml・tests/test_quote_substitute.py・tests/test_ptypes.py（合成データに本物の JSON を混ぜるので代用を切る） | test_quote_substitute・test_readiness・test_ptypes・全テスト | CHANGELOG・CONFIGURATION・API_REFERENCE・FEATURES・DECISIONS（D-22）・TEST_REPORT・docs/guide。直さない: SPECIFICATION（予想の計算は変えていない）・DATABASE（表は変えていない） |
