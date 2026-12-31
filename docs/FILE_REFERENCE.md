# 全ファイルの役割一覧（FILE_REFERENCE）

基準: main `e77252d`（PR #73 まで。2026-12-14 に、表に無かった3ファイルを足した。2026-12-23 に main `9058554`（PR #97 まで）＋PR #96 と突き合わせ、2ファイルを足して行数をそろえた。2026-12-28 に、この表に無いファイルが無いことを確かめた）。Git に入っている **404 ファイルすべて**（`git ls-files`）を載せる。今回追加した docs/ の資料は最後の表。

- 「役割」は、Python ファイルはモジュールの説明文（docstring）の1行目、それ以外は中身を読んで書いた。
- 「関係・依存」は Python ファイルの import から機械的に取り出した（内部＝stoppred の中、外部＝pandas などの外部ライブラリと tkinter）。
- 「状態」: 実装済み／実装済み・既定オフ／既存資料 など（[FEATURES.md](FEATURES.md) と同じ言葉）。
- tests/fixtures/ はファイルが多いのでフォルダ単位にした。

## 管理の対象外（Git に入らない・この表に無いもの）

| 場所 | 中身 | 扱い |
|---|---|---|
| `.venv/` | Python の仮想環境 | setup が作る。消しても setup.bat で作り直せる |
| `config/*.local.toml` | この PC だけの設定（collect・outputs・watch・export・gui・marks・control・ai・predict_types・store） | **秘密（Webhook の URL など）が入りうる**。中身を資料・リポジトリに載せない |
| `data/raw/`・`data/history/`・`data/store/` | 入力・答え合わせの記録・SQLite | 利用者のデータ。バックアップの対象（BACKUP_RESTORE.md） |
| `out/` | 出力・ログ・状態 | 生成物 |
| `logs/`（README.txt 以外） | 起動・終了の記録 | 生成物（秘密は書かない作り） |
| デスクトップの `T_N_E/`（リポジトリの外） | 抽出ロイド君・erume との受け渡し（仲良し君in/out・Raw・予想銘柄タイプ別・提供画像） | 利用者のデータ。`python -m stoppred tne setup` で作る。場所は [tne] root か STOPPRED_TNE_ROOT。バックアップの対象（BACKUP_RESTORE.md） |
| `assets/fonts/` | 画像用フォント | `python -m stoppred fonts` で取り直せる |
| `__pycache__/`・`*.egg-info/`・`.pytest_cache/`・`*.tmp` | 一時ファイル | 消してよい |

## ルート（起動・セットアップ・パッケージ定義）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `.gitattributes` | Git の改行規則 | *.bat は CRLF のまま（-text）、*.sh/*.command は LF | BAT の goto/call が壊れないため | 変えると BAT が動かなくなることがある | 実装済み |
| `.github/pull_request_template.md` | PR の本文の雛形（2026-12-19 追加） | ユーザーの「03 改修指示書」の報告の形（変更前・変更後・変更理由・変更ファイル・影響範囲・テスト結果・未確認・版の判定・資料）。GitHub が PR を作るときに本文に入れる | docs/PROJECT_RULES.md 5章・6章 | 欄を消すと tests/test_change_rules.py が落ちる。欄を変えるときは PROJECT_RULES 6章も直す | 実装済み |
| `.github/workflows/test.yml` | CI（GitHub Actions） | main への push と全 PR で pytest（Linux 3.11・3.13、Windows 3.12） | pyproject.toml の [dev] | 2026-12-20 から Actions の設定で無効（D-29）。ファイルは残してあり、設定で戻せば動く | 止めてある |
| `.gitignore` | Git の管理外の指定 | out/・data/raw/・data/history/・data/store/・.venv/・*.local.toml・logs/*・assets/fonts/ を除外 | 秘密・PC ごとの設定・生成物を入れないため | *.local.toml を外すと秘密がコミットされる恐れ | 実装済み |
| `README.md` | 取扱説明書（利用者向けの本体） | 導入・毎日の操作・出力・設定・自動実行・テスト | docs/manual/index.html と内容を合わせる決まり（README 冒頭） | コマンド・設定を変えたら直す | 実装済み |
| `health_check.bat` | Windows 稼働チェック | python -m stoppred.tools.launcher health [--full] | launcher.py（--full で doctor） | UTF-8・CRLF | 実装済み |
| `autopilot.bat` | Windows 統合自動運転 | python -m stoppred autopilot serve [--dry-run] | autopilot.py・config/autopilot.toml | UTF-8・CRLF | 実装済み（Windows 実機は未確認） |
| `logs/README.txt` | logs フォルダの説明 | launcher.log・*.out.log・実行中ログ.log・run/*.json の意味 | launcher.py | logs/ の中身は git に入れない（README.txt だけ） | 実装済み |
| `main.bat` | Windows メイン画面を開く | pythonw -m stoppred gui（無ければ python）。開けない原因を表示 | stoppred.gui | UTF-8・CRLF | 実装済み |
| `monitor.bat` | Windows 3アプリの見守りモニターを開く（`--demo` でデモ） | pythonw -m stoppred appmonitor（無ければ python）。開けない原因を表示。2つ目は開かない | stoppred.appwatch・gui/monitor_window.py | UTF-8・CRLF | 実装済み |
| `main.command` | macOS ダブルクリック用 | main.sh を呼ぶ | main.sh | LF | 実装済み |
| `main.sh` | macOS/Linux メイン画面を開く | tkinter を確かめて python -m stoppred gui | stoppred.gui | LF | 実装済み |
| `pyproject.toml` | パッケージ定義 | 名前 stoppred・version 0.6.3・Python>=3.11・依存（pandas<4・openpyxl・Pillow・xlrd）・任意 [dev] pytest・[dnd] tkinterdnd2 | setup.bat の pip install -e .[dev] | 依存の上限（pandas<4）は .xls を読む xlrd のため | 実装済み |
| `setup.bat` | Windows 初回セットアップ | Python3.11+ 探索（無ければ winget）→ .venv → 足りない時だけ pip → tkinterdnd2（任意）→ python -m stoppred setup | stoppred.tools.launcher deps・stoppred.tools.setup_env | UTF-8・CRLF、1行目 ASCII のまま | 実装済み |
| `setup.command` | macOS ダブルクリック用 | setup.sh を呼ぶ | setup.sh | LF | 実装済み |
| `setup.sh` | macOS/Linux 初回セットアップ | Python探索（tkinter のある物を先に）→.venv→足りないときだけ pip install -e .[dev]（pip も上げない）→ setup | setup_env.py・launcher.py（deps） | LF。setup.bat とふるまいをそろえた（2026-12-13、KI-03） | 実装済み |
| `start_all.bat` | Windows 一括起動 | python -m stoppred.tools.launcher start（確認→抽出ロイド君→watch→gui→erume。[trio] がオンのとき） | launcher.py・logs/ | UTF-8・CRLF | 実装済み |
| `stop_all.bat` | Windows 一括終了 | python -m stoppred.tools.launcher stop（gui→watch の順に終了依頼→15秒後に本体と子だけ強制→一緒に起動した erume・抽出ロイド君） | launcher.py・logs/run/*.json・out/monitor/ | UTF-8・CRLF | 実装済み |
| `logs/run/gui.lock`（実行時にできる） | メイン画面の二重起動を防ぐロック（開いている間だけ画面が持つ。中身は空） | stoppred.gui.app の run → launcher.register_self | logs/run/gui.json | — | 2026-12-13 追加 |

## scripts/（毎日の自動実行）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `scripts/crontab.example` | cron の見本 | 平日 6:00/19:00・土曜 9:00 | scripts/*.sh | ふつうは setup が登録する | 実装済み |
| `scripts/daily_judge.bat` | 夜の答え合わせ（平日 19:00） | collect --for judge（最大 JUDGE_WAIT_MIN=200 分）→ judge --skip-missing → types judge | out/daily.log | erume の夜 22:00〜22:30 の待ちに合わせた時刻 | 実装済み |
| `scripts/daily_judge.sh` | 夜の答え合わせ（cron） | daily_judge.bat と同じ流れ | out/daily.log | LF | 実装済み |
| `scripts/daily_predict.bat` | 毎朝の予想（タスク スケジューラ 平日 6:00） | calendar --quiet → collect（最大 WAIT_MIN=30 分）→ readiness --start-ok 待ち → predict（STRATEGIES 全部）→ types run | out/daily.log | UTF-8・CRLF。環境変数 PYTHON/WAIT_MIN/COLLECT/ALLOW_MISSING/STRATEGIES/TYPES | 実装済み |
| `scripts/daily_predict.sh` | 毎朝の予想（cron） | daily_predict.bat と同じ流れ | out/daily.log | LF | 実装済み |
| `scripts/weekly_calibrate.bat` | 週1回の較正（土曜 9:00） | calibrate（更新案を出すだけ） | out/daily.log |  | 実装済み |
| `scripts/weekly_calibrate.sh` | 週1回の較正（cron） | 同上 | out/daily.log | LF | 実装済み |

## config/（設定）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `config/ai.toml` | ローカルAI（既定オフ）と scout の点数。画面保存は ai.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/autopilot.toml` | 統合自動運転の時刻・やり直し・配信（既定はしない） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/backtest_compose.toml` | バックテスト専用の組み合わせ表（日次の predict は読まない） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/collect.toml` | 抽出ロイド君→data/raw の集め方・時間窓・自動抽出・日付フォルダ [folders]。PC別は collect.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/control.toml` | トリガー・オプションボタン・銘柄数・画像・ファクトチェック・モニター・つながり・T_N_E [tne]。画面保存は control.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/export.toml` | 予想データのダウンロードの既定。画面保存は export.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/features.toml` | 入力側（A）の閾値（照合ゲート・材料の時間帯など） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/gui.toml` | メイン画面の設定（image_dirs・allow_missing・zoom・live_button・scrollbar など）。画面保存は gui.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/holidays.csv` | 東証の休場日（平日分）。calendar コマンドが作る。手で臨時休場を足してよい | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/marks.toml` | オリジナルの的中記号の既定。画面保存は marks.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/material_keywords.toml` | 材料のキーワード辞書 | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/outputs.local.toml.example` | outputs.local.toml の見本（erume 起動＋Discord）。中身に秘密は無い | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/outputs.toml` | 出力形式・列見出し・min_confidence・[notify]（既定オフ）。PC別は outputs.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/predict_types.toml` | 予想タイプ 27 種＋G1〜G11 の定義とオン／オフ。PC別は predict_types.local.toml | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/price_limit_table.csv` | 東証の制限値幅表（マスターに無い銘柄・過去日の計算用） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/setup.toml` | 自動実行の時刻・休場日・ショートカット・抽出ロイド君の探す場所 | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/source_info.toml` | 入力ごとの取得元・代用・重み・信用度の掛け率（判定には使わない） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/sources.toml` | ★ 入力の契約（論理名・ファイル名パターン・必須/推奨・ignore） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/stock_reference.csv` | 銘柄の参照表（コード→名前・市場・33業種）。tools/build_reference.py が作る | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/store.toml` | SQLite 保存の設定（パス・圧縮・入れるもの） | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |
| `config/watch.toml` | 自動読み込みの level・間隔・パターン・予想の締め時刻 | 設定（TOML/CSV） | CONFIGURATION.md | 数字はコードでなくここで変える。*.local.toml が上に重なる | 実装済み |

## config/layouts/（入力ファイルの列の対応）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `config/layouts/alert.toml` | 入力 `alert` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/buyback.toml` | 入力 `buyback` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/delisting.toml` | 入力 `delisting` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/disclosure.toml` | 入力 `disclosure` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/disclosure_tdnet.toml` | 入力 `disclosure_tdnet` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/distribution.toml` | 入力 `distribution` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/ex_rights.toml` | 入力 `ex_rights` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/halt.toml` | 入力 `halt` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/labels_daily.toml` | 入力 `labels_daily` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/lending_restriction.toml` | 入力 `lending_restriction` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/limit_hits.toml` | 入力 `limit_hits` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/limit_master.toml` | 入力 `limit_master` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/listing.toml` | 入力 `listing` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/margin_balance.toml` | 入力 `margin_balance` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/market_change.toml` | 入力 `market_change` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/pts.toml` | 入力 `pts` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/quote_today.toml` | 入力 `quote_today` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/sector_index.toml` | 入力 `sector_index` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/short_sale_jax.toml` | 入力 `short_sale_jax` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |
| `config/layouts/short_sale_jpx.toml` | 入力 `short_sale_jpx` の列名の別名・値の検証（L1〜L7） | 設定（TOML） | stoppred/core/layout.py・loaders/ | 取得元の表が変わったら別名を足す（check-layout で確認） | 実装済み |

## strategies/（予想パターンの閾値）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `strategies/hold_1week.toml` | 1週間保有の点数表（rule_version v0-draft＝検証前） | 設定（TOML） | stoppred/strategies/<名前>/ | 変えたら rule_version と CHANGELOG.md | 実装済み |
| `strategies/long_term.toml` | 長期目線の点数表（rule_version v0-draft＝検証前） | 設定（TOML） | stoppred/strategies/<名前>/ | 変えたら rule_version と CHANGELOG.md | 実装済み |
| `strategies/stop_next_day.toml` | 翌日S高S安の閾値（条件①〜④・確度・到達率表・業種上限・補助スコア）。rule_version v4 | 設定（TOML） | stoppred/strategies/<名前>/ | 変えたら rule_version と CHANGELOG.md | 実装済み |

## schemas/・plugins/

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `plugins/README.md` | 補助スコアの説明 | score(row, direction, params) の決まり | strategies/stop_next_day.toml [scorers] |  | 実装済み |
| `plugins/lending_restricted.py` | 新D 貸株枯渇（設計書 3.3）: 日証金の貸借申込制限に載っている銘柄は S高側に 1。 | 5 行 | 標準ライブラリのみ | 加点幅は strategies/stop_next_day.toml の [scorers]（現在すべて 0＝無効）。例外は加点0で予想は止めない | 実装済み・加点幅 0 で無効 |
| `plugins/prev_stop_follow.py` | 新E 前日S高の翌日（設計書 3.3）: 終値S高で引けた銘柄は続伸寄り、ザラ場タッチだけの銘柄は反落寄り。 | 13 行 | 標準ライブラリのみ | 加点幅は strategies/stop_next_day.toml の [scorers]（現在すべて 0＝無効）。例外は加点0で予想は止めない | 実装済み・加点幅 0 で無効 |
| `plugins/sector_strength.py` | 新A 業種（設計書 3.3）: 33業種の前日比率で上位 top_n（S安は下位 top_n）に入る銘柄に 1。 | 10 行 | 標準ライブラリのみ | 加点幅は strategies/stop_next_day.toml の [scorers]（現在すべて 0＝無効）。例外は加点0で予想は止めない | 実装済み・加点幅 0 で無効 |
| `plugins/short_squeeze.py` | 新C 取組比率（設計書 3.3）: 取組比率（売残÷買残）が高く売残が増えている銘柄は S高側に 1（踏み上げ）。 | 24 行 | 標準ライブラリのみ | 加点幅は strategies/stop_next_day.toml の [scorers]（現在すべて 0＝無効）。例外は加点0で予想は止めない | 実装済み・加点幅 0 で無効 |
| `schemas/predict.schema.json` | predict.json の JSON Schema（★ 約束） | writers/json.py が書く前に検証 | erume（scripts/from_predictor.py）が読む形 | 項目を足すときは schema_version を上げる | 実装済み |
| `schemas/tool-link-1.schema.json` | 4ツールの共通連携仕様 tool-link/1 の受け渡しの記録の JSON Schema（28項目と足せる項目） | tests/test_link.py が検証 | stoppred/link.py が書く形・肥しが読む形 | 項目を消す・意味を変えるときは仕様の版を上げる（肥しも直す） | 実装済み |

## stoppred/（本体）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `stoppred/__init__.py` | stoppred — ストップ高・ストップ安予想ツール | 2 行 | 標準ライブラリのみ | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/__main__.py` | コマンドの入口（B）。設計書 10章。 | 1067 行 | 内部: stoppred・ai・ai.config・api・cleanup・collect・contracts・control… | コマンド名・引数は BAT・scripts/*.bat・画面のボタン・erume の command 設定から呼ばれる。名前を変えない | 実装済み |
| `stoppred/ai/__init__.py` | ローカルAI（任意）。既定はオフ。config/ai.toml の [ai] と、画面で保存した config/ai.local.toml を読む。 | 15 行 | 内部: ai.client・ai.config | 既定オフ。オフのとき一切通信しない決まりを守る（tests/test_scout_ai.py） | 実装済み・既定オフ |
| `stoppred/ai/client.py` | ローカルAIサーバーへの問い合わせ（標準の urllib だけ）。 | 136 行 | 内部: ai.config | 既定オフ。オフのとき一切通信しない決まりを守る（tests/test_scout_ai.py） | 実装済み・既定オフ |
| `stoppred/ai/config.py` | ローカルAIの設定の読み書き。config/ai.toml（既定）に config/ai.local.toml（この PC だけ・画面で保存）を重ねる。 | 78 行 | 標準ライブラリのみ | 既定オフ。オフのとき一切通信しない決まりを守る（tests/test_scout_ai.py） | 実装済み・既定オフ |
| `stoppred/api.py` | 他のプログラムから呼ぶ入口（B）。設計書 9章・11.3。 | 208 行 | 内部: contracts・control・core.calendar・core.datefmt・core.diagnose・core.ready・core.store・evaluate.judge… | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/cleanup.py` | いらないデータの削除。 | 199 行 | 内部: control・core.datefmt | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/collect.py` | 抽出ロイド君の取得記録から予想日のフォルダを作る（python -m stoppred collect）。 | 722 行 | 内部: stoppred・api・contracts・core・core.calendar・core.datefmt・core.dayfolders・core.discover… | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/contracts.py` | ★ 二人の約束（設計書 15.1・15.2）。 | 331 行 | 外部: pandas | ★ ローダー→特徴量→パターンの約束（列定義・終了コード・例外）。変えると全体に影響。CONTRACT_VERSION と schema_version を確認 | 実装済み |
| `stoppred/control.py` | トリガー（予想をいつ始めるか）とオプション機能の設定（config/control.toml ＋ config/control.local.toml）。 | 462 行 | 標準ライブラリのみ | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/core/__init__.py` | （モジュールの説明なし） | 0 行 | 標準ライブラリのみ | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/calendar.py` | 営業日・休場日の判定（設計書 E15）。外部ライブラリに頼らず config/holidays.csv を読む。 | 120 行 | 内部: contracts | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/autosub.py` | 取り込んだファイルの中身（先頭の見出し・シート名）を自動で調べて、足りない入力の代わりを探す。見た結果のキャッシュ（入力フォルダの .autosub.json）と、代用の記録（out/<予想日>/substitutes.json・out/substitute/代用の記録.csv）。名前・シート名の日付で別の日のものを取り違えない（取得日とデータの日を分ける）。pandas を読まない | 507 行 | 内部: control・core.io_utils<br>外部: openpyxl・xlrd（あれば） | 入力の読み方・記録の形が変わる。loaders/__init__.py の _auto・ptypes/runner.py と合わせ、tests/test_autosub.py で確かめる | 実装済み |
| `stoppred/core/check_layout.py` | check-layout（設計書 14.3）: 抽出roid君1号の新しい出力を本番の前に検査する。 | 103 行 | 内部: contracts・core.calendar・core.discover・core.layout・loaders | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/datefmt.py` | フォルダ名・ファイル名の日付をどんな書き方でも読む（data/raw/<日付>/ を見つける土台）。 | 180 行 | 内部: core.store・core.unzip | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/dayfolders.py` | 抽出ロイド君のフォルダの中の日付フォルダ（data・output）から、予想用のデータを読む・確かめる。 | 371 行 | 内部: collect・core.calendar・core.datefmt・core.discover・core.readiness・extractor・tne | 予想日 T には前営業日 D と T のフォルダだけ、T は 8:30 までの保存だけを使う（答えが混ざらない）決まりを守る。抽出ロイド君のフォルダに書かない | 実装済み |
| `stoppred/core/diagnose.py` | 入力ファイルの中身の判定と、別の AI に貼れば直せる「修復プロンプト」の書き出し。 | 848 行 | 内部: core.calendar・core.datefmt・core.discover・core.io_utils・core.layout<br>外部: pandas | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/discover.py` | 入力フォルダの探索: 読んでよいかの確認（集め終わったか・書き終わったかの自動判定）、論理名ごとのファイル選択、md5 重複排除（E09）。 | 261 行 | 内部: contracts・core.io_utils・core.ready・core.unzip | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/inputspec.py` | 予想に使うファイル名とシート名の指定（config/inputs.local.toml）の読み書き・名前の照合・シートの選択・抽出ロイド君にあるファイルの一覧・`inputs` コマンド。2026-12-29 | 317 行 | 内部: core.discover・collect | 変えたら tests/test_inputspec.py を流す |
| `stoppred/core/freshness.py` | 予想に使うデータが古い・無いことを、予想に書く文（「データの注意」）にする。 | 79 行 | 内部: loaders が残す日付・core.readiness の結果<br>外部: pandas | 注意が出ない・余計に出る元になる。予想の選び方には関わらない。変えたら test_freshness を流す | 実装済み |
| `stoppred/core/gates.py` | 照合ゲート（設計書 4章・6章 E01 E02 E05 E20）。 | 90 行 | 内部: contracts・core.price_limit<br>外部: numpy・pandas | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/intake.py` | メイン画面の左下に落とした（ドラッグ＆ドロップ）ファイルを、入力フォルダ data/raw に入れる。 | 233 行 | 内部: core.datefmt・core.unzip | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/io_utils.py` | 読み込みの土台: 文字コード判定・空行除去・証券コード正規化・数値/日付変換・md5。 | 258 行 | 外部: openpyxl・pandas・xlrd | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/jp_calendar.py` | 東証の休場日カレンダーを Python で作る（config/holidays.csv の自動入れ込み）。 | 392 行 | 内部: core.calendar | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/layout.py` | レイアウト検証（設計書 14.1 の L1〜L7）。 | 348 行 | 内部: contracts・core.io_utils<br>外部: numpy・pandas | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/marks.py` | オリジナルの的中記号（ユーザーが記号と式を決める）。 | 276 行 | 標準ライブラリのみ | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/mask.py` | 鍵・トークン・Webhook の URL を伏せる（gui/livelog.py から移した。中身は同じ）。2026-12-26 | 18 行 | 標準ライブラリのみ | 画面のログと link.py が使う。tkinter を使わない | 実装済み |
| `stoppred/core/price_limit.py` | 制限値幅とストップ値段（設計書 3.1、E03・E04）。 | 72 行 | 外部: numpy・pandas | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/readiness.py` | 入力データの集まり具合と、今のデータで予想したときの信用度（目安）。 | 332 行 | 内部: core.discover・loaders._pts | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/ready.py` | 入力フォルダを読んでよいかの自動判定（合図のファイルは使わない）。 | 128 行 | 内部: core.unzip | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/reference.py` | 銘柄の参照表（コード → 市場区分・33業種・銘柄名）。 | 108 行 | 内部: core.io_utils<br>外部: pandas | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/ticks.py` | 東証の呼値の刻みと「終値がストップ値段か」の判定（KI-36）。 | 45 行 | 標準ライブラリだけ | strategies/stop_next_day/label.py・factcheck.py・core/marks.py が使う。呼値の決め方が 2027-03-01 に変わる予定 | 実装済み |
| `stoppred/core/runlock.py` | 同じ予想日・同じパターンの予想と答え合わせを1度に1つだけにする鍵。 | 約 45 行 | 内部: control・watch | api.run_predict・evaluate.judge.run_judge が使う | 実装済み |
| `stoppred/core/runticket.py` | 統合運転の札（T_N_E/連携/運転の札.json）を読む。 | 約 85 行 | 内部: tne・control・core.datefmt | 形は抽出ロイド君・erume・統合コントローラーと同じ（tool-link/1）。変えるなら全部そろえる | 実装済み |
| `stoppred/core/store.py` | 読み込んだデータを SQLite（data/store/nakayoshi.sqlite）に圧縮してしまっておく。 | 344 行 | 内部: core.calendar・core.datefmt・core.ready・features<br>外部: pandas | SQLite の files / loads / t_<表> を作る。表の形を変えたら DATABASE.md・MIGRATIONS.md | 実装済み |
| `stoppred/core/universe.py` | 対象銘柄の絞り込み（設計書 2.4・v3.2・v3.5）。 | 62 行 | 内部: core.calendar・core.io_utils<br>外部: pandas | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/core/versions.py` | 予想の前の版（versions/）と証拠（evidence.json・universe.csv）、答え合わせに使う版の選び方。 | 約 180 行 | 標準ライブラリだけ | evidence.json の項目は統合コントローラーが読む | 実装済み |
| `stoppred/core/unzip.py` | zip で届いた入力を展開する（自動読み込み・手で置いたときの両方）。 | 358 行 | 内部: core.datefmt・core.ready | predict・judge・watch・画面から共通に使う土台。変えたら全テストを流す | 実装済み |
| `stoppred/errorcodes.py` | エラーコードの一覧（意味・原因・対処）。メイン画面の「エラーコード」タブと `python -m stoppred codes` が読む。 | 173 行 | 標準ライブラリのみ | コードを足したらここにも1行。抜けは tests/test_intake_dock_codes.py が見張る（docstring も 2026-12-13 に直した。KI-05） | 実装済み |
| `stoppred/evaluate/__init__.py` | （モジュールの説明なし） | 0 行 | 標準ライブラリのみ | 答え合わせ・較正の結果が変わる。calibrate は設定を書き換えない決まりを守る | 実装済み |
| `stoppred/evaluate/backtest.py` | バックテスト（設計書 8章 工程6）: 日付別フォルダを順に流し、前日情報 → 翌日結果で到達率を集計。 | 311 行 | 内部: contracts・core.calendar・core.datefmt・core.discover・core.gates・core.io_utils・core.layout・core.price_limit…<br>外部: pandas | 答え合わせ・較正の結果が変わる。calibrate は設定を書き換えない決まりを守る | 実装済み |
| `stoppred/evaluate/calibrate.py` | 較正（B）。設計書 2.1・8章 工程7・10.3。 | 267 行 | 内部: core.io_utils・evaluate.judge・strategies.registry<br>外部: pandas | 答え合わせ・較正の結果が変わる。calibrate は設定を書き換えない決まりを守る | 実装済み |
| `stoppred/evaluate/judge.py` | 答え合わせ（B）。設計書 2.1・3.6・11.2。 | 167 行 | 内部: api・contracts・core・core.calendar・core.gates・core.io_utils・features・ptypes.runner…<br>外部: pandas | 答え合わせ・較正の結果が変わる。calibrate は設定を書き換えない決まりを守る | 実装済み |
| `stoppred/evaluate/metrics.py` | 9つの評価指標（judge.json の metrics）。 | 約 110 行 | 外部: pandas | 定義は SPECIFICATION 3章が正 | 実装済み |
| `stoppred/export.py` | 予想で使ったデータのダウンロード（項目別・一括、Excel / CSV）。 | 555 行 | 内部: stoppred・contracts・core.calendar・core.io_utils・core.store・features・ptypes・strategies.registry…<br>外部: openpyxl・pandas | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/extractor.py` | 抽出ロイド君（extractor-droid-no1）とのつながり: PC の中から探す・出力を調べる・使うかどうかの設定。 | 759 行 | 内部: collect・core.discover・tne・tools.setup_env | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/gapfill.py` | 予想・答え合わせに足りないデータだけを抽出ロイド君に取らせる（足りない入力→一括のうちその取得、取得中なら待つ、.gapfill.json に記録）。2026-12-20 | 約 210 行 | 内部: extractor・trio・appwatch | [gapfill.parts] の取得の名前は抽出ロイド君の core/settings.py の batch_modes に合わせる。tests/test_gapfill.py | 実装済み |
| `stoppred/handoff.py` | 肥しの受け渡しファイル（tamete_handoff.sqlite）から、予想タイプの足りない過去の日足だけを補う。 | 約 150 行 | 内部: tne・control・ptypes.bars<br>外部: なし | 形式の正本は rxo-1-2-3/tamete の docs/HANDOFF_FORMAT.md | 実装済み（既定オフ） |
| `stoppred/koyashi.py` | 肥し（貯めて溜めて肥し）の窓口から、取得記録とファイルを受け取る。collect の「どこから読むか」（FileSource・KoyashiSource）、中身の確認、受け取り場所の片付け、つながるかの確認。2026-12-26 | 約 300 行 | 標準ライブラリだけ。内部: collect | 窓口の約束（tamete-mado/1）は rxo-1-2-3/tamete の docs/API_REFERENCE.md。鍵をログ・記録に出さない。tests/test_koyashi.py | 実装済み |
| `stoppred/extract_plan.py` | 「抽出ロイド君で抽出」のあと、どの日に集めるか（時計だけで決める）・結果を 0／4／1 のどれで知らせるか。2026-12-22 | 約 140 行 | 内部: collect・gapfill・core.calendar・core.layout | 変えたら SPECIFICATION 1章・トリガーとオプション機能.md | 本体 |
| `stoppred/release_times.py` | ☆（一時ストップ）の解除時刻。☆の銘柄だけ抽出ロイド君に1分足を取らせ、数えて material の前に足す。2026-12-27 | 約 280 行 | 内部: features.news・extractor・collect。抽出ロイド君の `cli.py minute --result-json`・取得記録・原本 `Yahoo1分足_<日付>_<コード>` | 文の形を変えたら has_release と imaging.spec_remark も。長さは erume の備考に収める（news.WIDTH）。tests/test_release_times.py | 実装済み |
| `stoppred/factcheck.py` | 結果配信のファクトチェック。erume が配信する前に、答え合わせ（judge.json）の数字が正しいかを確かめる。 | 223 行 | 内部: core.calendar・features | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/features/__init__.py` | A → B の入口。data/raw/<target_date>/ を読み、特徴量の表（contracts.FEATURE_COLUMNS）を作る。 | 157 行 | 内部: contracts・core.calendar・core.datefmt・core.discover・core.layout・core.readiness・core.universe・features.material…<br>外部: pandas | 特徴量の列は contracts.FEATURE_COLUMNS が正。列を足すときは contracts.py と tests/test_contracts.py も | 実装済み |
| `stoppred/features/material.py` | 材料の特徴量（条件③・v3.2）: 適時開示と JPX の出来事をキーワード辞書で分類（設計書 4章）。 | 92 行 | 内部: core.calendar・core.io_utils<br>外部: pandas | 特徴量の列は contracts.FEATURE_COLUMNS が正。列を足すときは contracts.py と tests/test_contracts.py も | 実装済み |
| `stoppred/features/news.py` | ニュース（適時開示の表題）の要約。predict.json・judge.json の material と、画像の備考に入れる文。 | 89 行 | 内部: なし<br>外部: なし | 長さの上限 WIDTH は erume の備考（2行）に合わせてある | 実装済み |
| `stoppred/features/price.py` | 価格の特徴量: 当日のストップ到達・翌日の値幅・PTS と r（設計書 3.1・3.2・v3.3・v3.4、E14）。 | 90 行 | 内部: core.price_limit<br>外部: numpy・pandas | 特徴量の列は contracts.FEATURE_COLUMNS が正。列を足すときは contracts.py と tests/test_contracts.py も | 実装済み |
| `stoppred/features/sector.py` | 業種の特徴量（新A）: 33業種指数の前日比率と順位。 | 46 行 | 内部: core.io_utils・core.reference<br>外部: numpy・pandas | 特徴量の列は contracts.FEATURE_COLUMNS が正。列を足すときは contracts.py と tests/test_contracts.py も | 実装済み |
| `stoppred/features/supply.py` | 需給の特徴量: 空売り価格規制（条件④）・取組比率（新C。％から倍に直すのはここ）・貸借申込制限（新D）。 | 53 行 | 外部: numpy・pandas | 特徴量の列は contracts.FEATURE_COLUMNS が正。列を足すときは contracts.py と tests/test_contracts.py も | 実装済み |
| `stoppred/fonts.py` | 提供スペース画像のフォント（仕様: 英数字 Libre Baskerville Bold・日本語 Noto Sans JP Bold／Black）。 | 112 行 | 標準ライブラリのみ | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/gui/__init__.py` | メイン画面（python -m stoppred gui）。Windows は main.bat をダブルクリックすると開く。 | 20 行 | 内部: gui.app | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/ai_settings.py` | ローカルAIの設定ウィンドウ（ツール → ローカルAIの設定…）。 | 153 行 | 内部: ai・ai.config<br>外部: tkinter | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み・既定オフ |
| `stoppred/gui/app.py` | メイン画面そのもの（tkinter）。中身を集めるのは state.py、ここは並べて描くだけ。 | 3420 行 | 内部: stoppred・api・cleanup・core・core.store・extractor・gui・gui.ai_settings…<br>外部: tkinter | 画面本体（いちばん大きいファイル）。ボタンは python -m stoppred … を別プロセスで流すだけ。別スレッドは queue に結果を置くだけで tkinter を触らない（2026-12-13 に KI-18 を直した。新しく別スレッドを足すときも同じにする）。どこから開いても logs/run/gui.lock・gui.json を持つ（KI-15）。変えたら SCREEN_REFERENCE.md・docs/guide も | 実装済み |
| `stoppred/gui/calendar_page.py` | 予想と結果をカレンダーの形で見る HTML（out/calendar/index.html）。ネットにつながなくても開ける。 | 375 行 | 内部: core・gui | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/dock.py` | メイン画面の下の欄（タブ: 提供スペース・実行ログ・run.log …）を、ブラウザのタブのように扱う。 | 373 行 | 外部: tkinter | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/dropzone.py` | メイン画面の左下の「ここにファイルを落とす」受け口（ドラッグ＆ドロップ）。 | 171 行 | 内部: core<br>外部: tkinter・tkinterdnd2 | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/livelog.py` | 「実行中ログ」の画面: いま何をしているかを、時刻つきの日本語で流す（メイン画面の右の縦のボタンで切り替える）。 | 276 行 | 内部: gui.app<br>外部: tkinter | 人が読む日本語だけを出し、秘密らしい文字（token・password など）は伏せる。logs/実行中ログ.log は 1 MB×3 世代 | 実装済み |
| `stoppred/gui/monitor_window.py` | 3アプリの見守りモニターの窓: ロボットのアニメ（歩く・走る・あわてる・エラー・眠る・跳ねる）・進み具合と残り時間・吹き出し・今の設定・デモ。 | 558 行 | 内部: appwatch・watch（ロック）<br>外部: tkinter | 図形は1回だけ作り、こまごとに座標と色だけ変える。別スレッドから tkinter に触らない（queue）。隠れている間は止める | 実装済み |
| `stoppred/gui/marks_dialog.py` | 「的中記号の設定」ウィンドウ（tkinter）。オリジナルの記号と、その記号を付ける式を決める（core/marks.py）。 | 280 行 | 内部: core・evaluate.judge<br>外部: tkinter | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/nakayoshi.ico` | アイコン（Windows ショートカット・窓） | — | setup_env.py・gui/app.py | pyproject の package-data に入っている | 実装済み |
| `stoppred/gui/nakayoshi.png` | アイコン（窓） | — | gui/app.py | 同上 | 実装済み |
| `stoppred/gui/settings.py` | メイン画面の「設定」ウィンドウ（tkinter）。 | 1466 行 | 内部: stoppred・collect・core.dayfolders・imaging<br>外部: PIL・tkinter | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/inputs_tab.py` | 設定ウィンドウの「使うファイル」タブ。2026-12-29 | 229 行 | 内部: core.inputspec<br>外部: tkinter | tests/test_inputspec.py |
| `stoppred/gui/state.py` | メイン画面に出す中身を集める（tkinter を使わない）。 | 1296 行 | 内部: collect・control・core.calendar・core.datefmt・core.discover・core.readiness・export・imaging… | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/stats.py` | 期間別の成績（直近1週間・1カ月・1年）。メイン画面の上の帯と、カレンダーの HTML が使う。 | 173 行 | 標準ライブラリのみ | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/types_window.py` | 「予想タイプの一覧」ウィンドウ（管理側が見る画面。tkinter）。 | 309 行 | 内部: stoppred・ptypes.report<br>外部: tkinter | 画面を変えたら SCREEN_REFERENCE.md・USER_MANUAL.md・docs/guide/index.html も直す。tests/test_gui.py は画面（DISPLAY）が無いと一部 skip | 実装済み |
| `stoppred/gui/vscroll.py` | メイン画面の右の縦スクロールバー（画面に収まらないときだけ出す。中身を Canvas の上の枠に置き、要る高さを計り直すのは窓の大きさ・倍率・表示の切り替えのときだけ）。 | 約 120 行 | 外部: tkinter | tkinter はメインのスレッドからだけ触る（KI-18）。要る高さは gui/app.py の _need_height が決める | 実装済み |
| `stoppred/gui/zoom.py` | 画面の表示倍率（メイン画面の「−」「100%」「＋」、Ctrl+＋ / Ctrl+− / Ctrl+0）。 | 211 行 | 外部: tkinter | モジュールの先頭で tkinter を import する（tests/test_zoom.py は tkinter の無い Python では飛ばす。2026-12-13 に KI-01 を直した） | 実装済み |
| `stoppred/imaging.py` | 提供スペースの画像を PNG に書き出す（上昇・下落をまとめて1枚／別々の2枚／上昇だけ／下落だけ）。 | 712 行 | 内部: control・fonts・gui・sheet・tne<br>外部: PIL | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/links.py` | 抽出ロイド君・erume とのつながり（いま動いていて、つながっているか・in と out のどちら向きか）。 | 583 行 | 内部: stoppred・collect・control・gui.state・tools.launcher・writers | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/erume_deliver.py` | erume に配信予約を頼む: erume のフォルダで `node scripts/deliver.mjs` を1回流す（承認は erume の画面）・`erume` コマンド。 | 402 行 | 内部: links・trio | erume の中身は変えない。配信登録は erume の承認があるときだけ | 実装済み |
| `stoppred/autopilot.py` | 統合自動運転: 抽出ロイド君 → 肥し → 仲良し君 → 肥し → erume → 肥し を工程の順に流す。運転モード・配信モード・続きから・やり直し・配信の確かめ・送信の確認・運転の札・`autopilot` コマンド | 約 1200 行 | 内部: collect・extractor・erume_deliver・gapfill・monitor・watch・link・spool・flightcheck・flightreport | 配信は自動でやり直さない決まりを崩さない（tests/test_autopilot.py） | 実装済み |
| `stoppred/spool.py` | 肥しに入れる前の写し（実体コピー・版・状態）と、肥しの返事との一致の確かめ | 約 180 行 | 内部: autopilot | 一致を確かめていない写しを消さない | 実装済み |
| `stoppred/flightcheck.py` | 始める前の点検・配信へ進む7つの証拠・整合性15項目・肥しからの再供給の比較 | 約 300 行 | 内部: autopilot・link・collect | 証拠を減らさない。分からないものは OK にせず「不明」 | 実装済み |
| `stoppred/flightreport.py` | 知らせ・報告・計画の表示・読むだけの画面 | 約 280 行 | 内部: autopilot・flightcheck・link・spool | 画面に操作のボタンを付けない。127.0.0.1 だけ | 実装済み |
| `stoppred/link.py` | 受け渡しの記録（tool-link/1）と運転の札を書く・確かめる。autopilot の状態を共通の14状態に置き換え、表に無い移り方を見つける | 約 540 行 | 内部: autopilot・control・core.mask | 各ツールのファイルは読むだけ。書けなくても取得と予想は止めない（配信へは進まない） | 実装済み・既定で書く（[link] enabled） |
| `stoppred/trio.py` | 3アプリを一緒に起動: 抽出ロイド君・erume を相手自身の入口で起動・応答の確認・一緒に起動したものだけ止める・自動読み込みの中の見張り（Follower）・`trio` コマンド。 | 729 行 | 内部: control・links・tools.launcher・watch | 相手のアプリの中身は変えない。ポート番号だけで止めない | 実装済み |
| `stoppred/version_info.py` | 動いている版と、近くに置いてある新しい版・古い版のまま動いているものを調べる（画面・ログ・launcher が使う）。2026-12-28 | 76 行 | 標準ライブラリだけ | 読むだけ。版の書き方（`__version__`）を変えたら直す | 実装済み |
| `stoppred/loaders/__init__.py` | ローダーの共通部分と一括読み込み（設計書 11.1）。無い・読めない入力は未使用のファイルの中身から代わりを探す（_auto）。 | 576 行 | 内部: contracts・core.autosub・core.calendar・core.discover・core.io_utils・core.layout・core.readiness・loaders.substitute<br>外部: odf・pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/_pts.py` | Japannext PTS（夜間・日中）の共通処理。 | 66 行 | 内部: contracts<br>外部: numpy・pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/day_ref.py` | 日付の無い入力が何日のものかを、日付入りの JPXクオート・銘柄ディレクトリと比べて決める。相場情報_夜 から夜間PTS を作る。 | 207 行 | 内部: core.gates・core.io_utils・loaders._pts・loaders.substitute<br>外部: numpy・pandas | 別の日のファイルを使う・正しい日を止める元になる。tests/test_day_ref.py と過去の日付フォルダで確かめる | 実装済み |
| `stoppred/loaders/disclosure.py` | 適時開示（JPX詳細_適時開示）。分類 2101〜2106（ETF）は捨てる。 | 42 行 | 内部: contracts・core.io_utils<br>外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/disclosure_tdnet.py` | 適時開示（TDnet の一覧）。抽出ロイド君の原本 tdnet_<公開日YYYYMMDD>.csv。 | 51 行 | 内部: contracts・core.datefmt・loaders.disclosure<br>外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/jpx_events.py` | JPX の出来事: 売買停止・自己株式立会外買付・立会外分売・注意喚起・新規上場・ | 111 行 | 内部: core.io_utils・core.layout<br>外部: numpy・pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/jpx_json.py` | JPX株価_<コード>.json（抽出ロイド君が JPX の株価照会 API から1銘柄ずつ保存した原本）をまとめる。 | 70 行 | 外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/labels.py` | 答え合わせ用の4本値（jpx 日報_株式相場表）。 | 82 行 | 内部: contracts・core.datefmt・core.gates<br>外部: numpy・pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/limit_master.py` | jax 全銘柄_デイ／ナイト: 翌営業日の基準値段・ストップ値段・貸借区分（設計書 3.1）。 | 165 行 | 内部: contracts・core.gates・core.layout・loaders.jpx_json・loaders.labels<br>外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/limit_calc.py` | JAX の値幅表が無い日に、当日の終値と東証の決まりで翌営業日の値幅を計算する（基準値段・拡大4倍・計算できない銘柄の除外・記録）。 | 178 行 | 内部: contracts・core.gates・core.io_utils・core.layout・core.price_limit・control・loaders.labels<br>外部: numpy・pandas | 値幅が変わると r 値と20銘柄が変わる。tests/test_limit_calc.py（過去9日の JAX との突き合わせ）で確かめる | 実装済み |
| `stoppred/loaders/margin.py` | 信用残（取組比率・売残前日比、新C）と日証金の貸借申込制限（新D）。取組比率は JPX の表のままの％。 | 45 行 | 内部: core.io_utils<br>外部: numpy・pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/pts_day.py` | Japannext 日中 PTS（v3.4: 夜間代金が閾値未満の銘柄の代わり）。 | 2 行 | 内部: loaders._pts | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/pts_night.py` | Japannext 夜間 PTS（FSA四本値_夜 または 売買代金別）。 | 2 行 | 内部: loaders._pts | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/quote_today.py` | 抽出roid君1号_jpxquote［JPX株価_現在値］（2分割を結合）と JPX株価_<コード>.json（jpx_json.py でまとめる）。 | 229 行 | 内部: contracts・core.gates・core.reference・loaders.jpx_json・loaders.labels<br>外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/sector_index.py` | jindex 市場指数の 33業種（区分 IndustryType）の前日比率（新A）。 | 36 行 | 内部: core.io_utils・core.reference<br>外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/short_sale.py` | 空売り価格規制のトリガー抵触（条件④）。JAX ナイト・JAX デイ・JPX を同じ形にする。 | 54 行 | 内部: core.io_utils<br>外部: pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/loaders/substitute.py` | 代用して予想する（predict --allow-missing）ときの、当日の4本値（quote_today）の作り方。 | 319 行 | 内部: core.reference・loaders.limit_master<br>外部: numpy・pandas | 入力の読み方が変わる。config/sources.toml・config/layouts/ と合わせ、tests/test_real_1207.py・test_layout.py で確かめる。SQLite の t_<表> の列も変わる（DATABASE.md） | 実装済み |
| `stoppred/monitor.py` | 状況モニター（拡張機能の「現在の状況ビュワー」用）。out/monitor/ に今の状態と出来事を書く。 | 138 行 | 内部: control | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/appwatch.py` | 3アプリの見守りモニターの中身: 抽出ロイド君（run/server.json と 127.0.0.1 の読むだけの問い合わせ）・仲良し君（out/monitor）・erume（logs/daily のログ）の様子と設定を読む。デモの模擬データ。`appmonitor` コマンド。 | 764 行 | 内部: control・links・tools.launcher・errorcodes・watch | 相手のアプリは読むだけ（書かない・命令しない）。鍵などの秘密は出さない | 実装済み |
| `stoppred/backup.py` | 記録と設定の自動の控え（1日1回・10 世代）と、別のフォルダへ戻して確かめる命令。 | 約 290 行 | 内部: control・core.store・watch | 控えの形は manifest.json（nakayoshi-backup/1） | 実装済み |
| `stoppred/ptypes/__init__.py` | 予想タイプの一覧（config/predict_types.toml）と、そのオン／オフ・データの有無の判定。 | 276 行 | 内部: core.datefmt・core.store | 画面からも読むので ptypes/__init__.py に pandas を持ち込まない（軽さの決まり）。SQLite の ptype_* 表（DATABASE.md） | 実装済み |
| `stoppred/ptypes/bars.py` | 日足（1銘柄1日1行）を SQLite の bars に貯める。予想タイプの日足の計算と答え合わせに使う。 | 187 行 | 内部: loaders.jpx_json・strategies.long_term<br>外部: pandas | SQLite の bars / ptype_meta を作る | 実装済み |
| `stoppred/ptypes/report.py` | 管理側が見る、予想タイプの全項目のデータ（集計と明細）。 | 276 行 | 内部: stoppred・core.store<br>外部: numpy・pandas | 画面からも読むので ptypes/__init__.py に pandas を持ち込まない（軽さの決まり）。SQLite の ptype_* 表（DATABASE.md） | 実装済み |
| `stoppred/ptypes/rules.py` | 予想タイプごとの銘柄の選び方（決まった計算だけ。AI・機械学習は使わない）。 | 416 行 | 内部: ptypes・strategies.registry・writers.json<br>外部: numpy・pandas | 画面からも読むので ptypes/__init__.py に pandas を持ち込まない（軽さの決まり）。SQLite の ptype_* 表（DATABASE.md） | 実装済み |
| `stoppred/ptypes/runner.py` | 予想タイプを全部流して、予想と答え合わせを SQLite に残す（python -m stoppred types run / judge / stats）。 | 717 行 | 内部: stoppred・contracts・core.calendar・core.datefmt・core.io_utils・core.store・features・ptypes…<br>外部: pandas | SQLite の ptype_runs / ptype_picks / ptype_results を作る。表の形を変えたら DATABASE.md・MIGRATIONS.md | 実装済み |
| `stoppred/scout.py` | 新しい銘柄を探す（python -m stoppred scout）。 | 323 行 | 内部: ai・ai.client・core.calendar・features<br>外部: pandas | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/sheet.py` | 提供スペースの表（メイン画面の見本・画像の書き出し）の中身と、行・セルの手直し。 | 213 行 | 内部: imaging | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/strategies/__init__.py` | （モジュールの説明なし） | 0 行 | 標準ライブラリのみ | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/base.py` | ★ 予想パターンの共通の型（設計書 13.2）。 | 94 行 | 外部: pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/hold_1week/__init__.py` | 1週間保有パターン（B）。設計書 13章。 | 221 行 | 内部: strategies.base<br>外部: numpy・pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み（閾値は検証前の仮置き v0-draft） |
| `stoppred/strategies/long_term/__init__.py` | 長期目線パターン（B）。設計書 13章。 | 256 行 | 内部: strategies.base・strategies.hold_1week・strategies.long_term<br>外部: numpy・pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み（閾値は検証前の仮置き v0-draft） |
| `stoppred/strategies/long_term/history.py` | 長期目線パターン用: JPX株価_<コード>.json から1年分の日足と投資指標を読む（B）。 | 147 行 | 内部: loaders.jpx_json<br>外部: numpy・pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/long_term/tdnet_log.py` | 長期目線パターン用: TDnet の開示一覧を毎日貯める（B）。 | 131 行 | 内部: core.io_utils<br>外部: pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/registry.py` | 予想パターンの登録（B）。設計書 13章。 | 78 行 | 内部: strategies.base | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/stop_next_day/__init__.py` | 翌日ストップ高・ストップ安パターン（B）。設計書 3章・13章。 | 59 行 | 内部: strategies.base・strategies.stop_next_day<br>外部: pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/stop_next_day/label.py` | ◎☆〇× の定義（B）。設計書 3.6。 | 58 行 | 内部: strategies.base<br>外部: numpy・pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/stop_next_day/rank.py` | 到達率見積り・補助スコア・業種上限・参考の補充（B）。設計書 3.5。 | 151 行 | 外部: pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/stop_next_day/reason.py` | 定型の理由文（B）。設計書 4章-11・1章。 | 47 行 | 外部: pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/strategies/stop_next_day/rules.py` | 条件①〜④・確度・細則 v3.2〜v3.5（B）。設計書 3.3・3.4。 | 172 行 | 外部: pandas | 予想の結果が変わる。閾値は strategies/*.toml に置き、コードに数字を書かない。rule_version を上げ、CHANGELOG.md に残す | 実装済み |
| `stoppred/tne.py` | T_N_E（3つのツールで共通に使う受け渡しフォルダ）。 | 532 行 | 内部: stoppred・control・core.io_utils・tools.setup_env<br>外部: pandas | T_N_E の受け渡しの決まり（2026-12-13 ユーザー指定）。erume が読む画像の名前（提供画像/予想画像・結果画像/<予想日>.png）を変えるときは erume の scripts/lib/tne.py と合わせる。T_N_E が無い PC では何もしない決まりを守る | 実装済み |
| `stoppred/tools/__init__.py` | （モジュールの説明なし） | 0 行 | 標準ライブラリのみ | 運用の入口（BAT・setup）から呼ばれる。Windows 実機で動作確認してからリリースする | 実装済み |
| `stoppred/tools/build_reference.py` | config/stock_reference.csv を作り直す。 | 26 行 | 内部: core.io_utils・core.reference・features | 運用の入口（BAT・setup）から呼ばれる。Windows 実機で動作確認してからリリースする | 実装済み |
| `stoppred/tools/doctor.py` | 運用チェック（python -m stoppred doctor）。毎日の流れがこの PC で本当に回っているかを1回で確かめる。 | 526 行 | 内部: collect・core.calendar・core.discover・gui.state・writers | 運用の入口（BAT・setup）から呼ばれる。Windows 実機で動作確認してからリリースする | 実装済み |
| `stoppred/tools/extract_only.py` | 抽出ロイド君の一括のうち選んだ取得だけを流す（gapfill.py が抽出ロイド君の Python・本体のフォルダで動かす）。2026-12-20 | 約 60 行 | 抽出ロイド君の cli._run_and_print・core.store・core.settings（MODES） | 抽出ロイド君の中を使うので、抽出ロイド君の cli.py・core が変わったら確かめる（読めないと終了コード 9 で、仲良し君は一括を丸ごと流す。抽出ロイド君が取得中で始めないときの 3（fetchlock.BUSY_EXIT）はそのまま返し、仲良し君は流し直さない） | 実装済み |
| `stoppred/tools/launcher.py` | 一括起動・一括終了・稼働チェック（start_all.bat / stop_all.bat / health_check.bat / setup.bat から呼ぶ）。 | 880 行 | 内部: stoppred・ai・ai.config・watch<br>外部: tkinter | start_all/stop_all/health_check.bat の中身。止めるのは記録（PID＋作成時刻）で確かめた自分のプロセスだけ、の決まりを崩さない | 実装済み |
| `stoppred/tools/measure_confidence.py` | 信用度の掛け率（config/source_info.toml の keep）を過去の日で測る。 | 229 行 | 内部: contracts・core.calendar・core.discover・evaluate.backtest・features・strategies.registry | 運用の入口（BAT・setup）から呼ばれる。Windows 実機で動作確認してからリリースする | 実装済み |
| `stoppred/tools/plan_compose.py` | バックテスト用の組み合わせ表（config/backtest_compose.toml）を、届いた zip フォルダの中身から作る。 | 204 行 | 内部: core.calendar・core.discover・core.io_utils・evaluate.calibrate・features<br>外部: pandas・xlrd | 運用の入口（BAT・setup）から呼ばれる。Windows 実機で動作確認してからリリースする | 実装済み |
| `stoppred/tools/setup_env.py` | 一括セットアップ（python -m stoppred setup）。setup.bat / setup.command / setup.sh から呼ばれる。 | 1020 行 | 内部: stoppred・api・collect・core.calendar・core.jp_calendar・extractor・tools.launcher・watch | タスク スケジューラ・crontab・デスクトップのショートカットを作る。何度流しても同じ結果（冪等）を保つ | 実装済み |
| `stoppred/urls.py` | 取得できなかった URL の一括解析・一括抽出。 | 249 行 | 内部: stoppred・collect・core.calendar・core.datefmt・core.readiness | 変えたら関係する資料（PROJECT_RULES.md の対応表）を確認する | 実装済み |
| `stoppred/watch.py` | 自動読み込み（python -m stoppred watch）。data/raw にファイルが入ったら動く。 | 634 行 | 内部: stoppred・core.calendar・core.datefmt・core.ready・core.unzip・monitor・ptypes | 常駐する見張り役。pandas を読まない・30秒ごと・重い処理は低優先度の別プロセス、の軽さの決まりを守る | 実装済み |
| `stoppred/writers/__init__.py` | 書き出し（B）。設計書 2.3・11.2。形式ごとに1ファイル（json / xlsx / status / log）。 | 86 行 | 内部: strategies.base<br>外部: pandas | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み |
| `stoppred/writers/factcheck.py` | 答え合わせのたびの結果配信のファクトチェック（stoppred/factcheck.py の 1〜4。入力は読み直さないので軽い）。 | 35 行 | 内部: control・factcheck・writers.json | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み |
| `stoppred/writers/image.py` | 予想・答え合わせのたびに提供スペースの画像（PNG）を書く（stoppred/imaging.py）。 | 43 行 | 内部: control・imaging・writers.json | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み・既定オフ（[image] auto=false） |
| `stoppred/writers/json.py` | predict.json / judge.json（B）。設計書 11.2。 | 235 行 | 内部: control・imaging・strategies.base<br>外部: pandas | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み |
| `stoppred/writers/log.py` | run.log（B）。設計書 10.5。 | 66 行 | 標準ライブラリのみ | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み |
| `stoppred/writers/notify.py` | 予想が出たらすぐ配信（B）。status が _DONE / _JUDGED を置いた直後に動く。 | 289 行 | 内部: writers.json・writers.status | URL・トークンをリポジトリに書かない（url_env か outputs.local.toml）。送れなくても予想・_DONE・終了コードを変えない | 実装済み・既定オフ（[notify] enabled=false） |
| `stoppred/writers/status.py` | status.json と終わりの合図 _DONE / _JUDGED（B）。設計書 11.2・14.2。 | 115 行 | 内部: contracts | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み |
| `stoppred/writers/xlsx.py` | 7シートの Excel（B）。設計書 2.3。列は名前で固定する（並びは config/outputs.toml の [columns] の順）。 | 215 行 | 内部: writers.json<br>外部: openpyxl・pandas | erume が読む出力の形に関わる。predict.json は schemas/predict.schema.json に通ること。_DONE/_JUDGED は最後に置く順序を崩さない | 実装済み |

## docs/（既存の資料。今回追加した資料は下の別表）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `docs/guide/index.html` | 操作ガイド（非技術者向け HTML） | <section data-title> を足すと目次も増える | メイン画面 ヘルプ→操作ガイド・tests/test_guide.py | 機能を足したら章を1つ足す | 既存資料 |
| `docs/manual/index.html` | 開発者向け取扱説明書（HTML、1ファイル） | 概要・ガイド・リファレンス・仕様・サポート | README と合わせる決まり | README を変えたら一緒に直す | 既存資料 |
| `docs/データ棚卸し_2026-12-08.md` | 入力データの棚卸し（実ファイルの時刻・列） | — | config/sources.toml・layouts | 最後の章が最新 | 既存資料 |
| `docs/HANDOFF_A.md` | 入力側（A）から判定・出力側（B）への引き継ぎメモ（2026-12-08 時点の履歴資料） | B が呼ぶ関数（`stoppred.features` の `build`・`load_labels`）と契約の版 | stoppred/contracts.py・stoppred/features | 履歴資料。今の使い方は README.md を見る | 既存資料 |
| `docs/トリガーとオプション機能.md` | トリガー・オプション・画像の列・ファクトチェック・状況モニターの仕様 | — | config/control.toml・stoppred/control.py・monitor.py |  | 既存資料 |
| `docs/抽出ロイド君1号_取得一覧_2026-12-15.md` | 抽出ロイド君1号の取得一覧（ファイル名・シート名・列）2026-12-15 版。利用者が渡したもの。正とする | — | config/sources.toml・layouts・tests/test_extractor_list_1215.py | 新しい版が来たら別の名前で足す | 既存資料 |
| `docs/取得一覧の差分_2026-12-15.md` | 12/14 版との差分と、仲良し君の読み方・直したこと | — | 同上 |  | 既存資料 |
| `docs/抽出ロイド君1号_取得一覧_2026-12-16.md` | 抽出ロイド君1号の取得一覧 2026-12-16 版（main 56a382b）。利用者が渡したファイルの「取得一覧（最新）」の部分。正とする | — | config/sources.toml・layouts・predict_types.toml・tests/test_extractor_list_1216.py |  | 既存資料 |
| `docs/取得一覧の差分_2026-12-16.md` | 12/15 版との差分、仲良し君の読み方、代用と予想タイプの取り違えを直したこと | — | 同上 |  | 既存資料 |
| `docs/抽出ロイド君1号_取得一覧_2026-12-17.md` | 抽出ロイド君1号の取得一覧 2026-12-17 版（main 9da79ad、59 モード）。利用者が渡したファイルの「取得一覧（最新）」の部分。正とする | — | config/sources.toml・predict_types.toml・tests/test_extractor_list_1217.py |  | 既存資料 |
| `docs/取得一覧の差分_2026-12-17.md` | 12/16 版との差分（EDINET・e-Stat・Hyperliquid の3モード、JPX詳細_基本情報の列）と仲良し君の読み方。コードの変更なし | — | 同上 |  | 既存資料 |
| `docs/使えていないデータ_2026-12-26.md` | 抽出ロイド君が取れるのに、仲良し君がまだ予想に使っていないデータの一覧と使い道の案。コードの変更なし | — | 同上 |  | 既存資料 |
| `docs/GENERATED_FILES.md` | 3つのアプリが動いたときに作る・書き換えるファイルとフォルダの定義（名前の決まり・場所・中身・いつ何が作るか・設定での切り替え・確かめ方） | — | writers/・tne.py・imaging.py・export.py・watch.py・monitor.py・launcher.py など出力を書く所全部 | 出力の名前・場所を変えたら直す（PROJECT_RULES） | 既存資料 |
| `docs/予想タイプ一覧.md` | 予想タイプ（短期1〜16・L1〜L11・G1〜G11）の説明 | — | config/predict_types.toml・stoppred/ptypes/ |  | 既存資料 |
| `docs/ストップ高安の検証_2026-12.md` | ストップ高・安の予想の検証結果（第1〜4回、2026-12-18〜12-24。採用候補・棄却・保留した条件） | — | tests/fixtures/records/予想記録.csv・backtest_days | 再検証したら章を足す | 既存資料 |
| `docs/提供スペース画像の仕様.md` | 提供スペース画像の寸法・フォント・色の仕様 | — | stoppred/imaging.py・config/control.toml [image]/[image_style] |  | 既存資料 |
| `docs/設計書.md` | 設計書（目的・仕様・規格・ルール・想定エラー E01〜E21・工程・担当） | — | README の元（第10章） | 既存の正本。今回は変更していない | 既存資料 |

## tests/（テストコード）

| パス | 役割 | 主な処理・中身 | 関係・依存 | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `tests/b_sample.py` | B の見本の特徴量表（設計書 15.4 段階1）。A の features が無くても B のテストが動くようにする。 | 92 行 | 内部: contracts<br>外部: numpy・pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/conftest.py` | （モジュールの説明なし） | 47 行 | 内部: features<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/synth.py` | テスト用の合成データ（実データではない）。 | 173 行 | 内部: core.price_limit<br>外部: numpy・pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_backtest.py` | バックテストの骨組み（A）。パターンは見本の簡易版（B の stop_next_day ができたら差し替え）。 | 137 行 | 内部: contracts・core.calendar・core.check_layout・evaluate.backtest・strategies.base<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_backtest_days.py` | 過去8日の実データ（日報とJAXマスターだけ、使う列に絞ったもの）で入力側を回帰テストする。 | 44 行 | 内部: core.discover・core.price_limit・loaders<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_broken_inputs.py` | 壊れた・読めない入力、設定や引数の誤り、式の暴走、伏せ字、Excel の式、大きい CSV の速さ（2026-12-23 の総合テストで見つけた不具合の再発防止）。 | 236 行 | 内部: __main__・api・core・loaders・writers・gui.livelog<br>外部: openpyxl・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直す | 実装済み |
| `tests/test_autosub.py` | 名前の違うファイルを中身で見つけて代用する・記録が残る・取り違えない（名前の手がかり・別の日）・そろっている日は読まない・設定オフ・キャッシュ・代用で出せた予想タイプと新しいタイプの候補。 | 259 行 | 内部: api・control・core.autosub・ptypes.runner・（tests の）synth<br>外部: openpyxl・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_calendar_discover.py` | 工程1: 休場日・営業日・入力探索（設計書 8章 工程1の完了条件）。 | 84 行 | 内部: contracts・core.calendar・core.discover・features<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_calendar_stats.py` | 期間別の成績（stoppred/gui/stats.py）と、予想と結果のカレンダー HTML（stoppred/gui/calendar_page.py）。 | 175 行 | 内部: __main__・core・gui・gui.app<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_calibrate.py` | 較正（B）。履歴から到達率表の更新案を作り、設定ファイルは書き換えないこと。 | 96 行 | 内部: evaluate.calibrate<br>外部: pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_collect.py` | collect（抽出ロイド君の取得記録 → data/raw/<予想日>/）。 | 319 行 | 内部: __main__・api・collect・contracts・core.discover・evaluate.judge・features<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_contracts.py` | 特徴量の表が contracts.py の列定義どおりか（A → B の約束）＋合成データでの中身。 | 77 行 | 内部: contracts・features<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_backup.py` | 記録と設定の自動の控え。 | 約 160 行 | 内部: backup・core.store<br>外部: pytest | テストを消す・飛ばして緑にするのは禁止（DEVELOPMENT 2章） | 実装済み |
| `tests/test_custom_marks.py` | オリジナルの的中記号（stoppred/core/marks.py）と、その設定ウィンドウ・答え合わせ・成績への反映。 | 140 行 | 内部: stoppred・core・evaluate.judge・gui・gui.marks_dialog<br>外部: pandas・pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_collect_board.py` | 朝の 相場情報_夜 を collect が集め、夜間PTS の確定分が無い朝の代わりに使うこと（KI-65）。 | 約80 行 | 内部: collect・api・loaders.day_ref・tests.test_collect・tests.test_day_ref<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。 |
| `tests/test_day_ref.py` | 1日古いファイルを使わない・代用する・確かめられなければ止める・正しい日は止めない。 | 212 行 | 内部: api・core.price_limit・core.readiness・loaders.day_ref・tests.synth<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_datefmt.py` | フォルダ名・ファイル名の日付をどの書き方でも読む（stoppred/core/datefmt.py）。 | 81 行 | 内部: core.datefmt<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_dayfolders.py` | 抽出ロイド君の data・output の日付フォルダから読む（core/dayfolders.py）・予想の前の確認（daycheck）。 | 160 行 | 内部: stoppred・collect・core<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_diagnose.py` | 入力ファイルの中身の判定と修復プロンプト（core/diagnose.py）。壊した見本で「何が・どこが」悪いかを言えること。 | 156 行 | 内部: api・core.diagnose<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_doctor.py` | 運用チェック（python -m stoppred doctor）。 | 191 行 | 内部: __main__・gui・tools<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_encoding.py` | 文字化け対策: 書き出す CSV は UTF-8 BOM付き、Windows のバッチは UTF-8・CRLF・chcp 65001、ログは UTF-8。 | 96 行 | 内部: __main__・core.io_utils<br>外部: pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_erume_contract.py` | erume との取り決め（2026-12-26 R）: ファイルの形と _DONE は変えない・備考にニュースの内容・同じ銘柄は1回だけ。 | 128 行 | 内部: api・evaluate・features・imaging・strategies<br>外部: pandas・pytest | 項目の一覧を書きかえるのは、ユーザーに知らせた後だけ | 実装済み |
| `tests/test_erume_settings.py` | erume の配信設定を仲良し君から変える（erume_deliver.py・設定タブ）。にせの erume の setup.py で確かめる。 | 236 行 | 内部: __main__・erume_deliver・gui.settings<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直す | 実装済み |
| `tests/test_export.py` | 予想で使ったデータのダウンロード（stoppred/export.py・python -m stoppred export）。 | 131 行 | 内部: stoppred・__main__・api・evaluate.judge・features・gui<br>外部: openpyxl・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_extractor_link.py` | 抽出ロイド君とのつながり（stoppred/extractor.py）: 探す・調べる・設定の保存・collect の使わない設定・足りない分の自動抽出。 | 264 行 | 内部: stoppred・__main__・collect・gui.settings・tools.setup_env<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_gapfill.py` | 足りないデータだけ抽出（plan・collect から流す・前の版の抽出ロイド君で丸ごとに戻る・本体が無いとき・自動抽出が切のとき記録だけ・取得中を待つ・extract_only.py を偽の抽出ロイド君で）。 | 約 260 行 | 内部: collect・extractor・gapfill・test_extractor_link | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_inputspec.py` | 使うファイルとシートの指定（読み書き・優先・シート・別の日は使わない・collect で持ってくる・取らせる・コマンド・画面）。 | 230 行 | 内部: stoppred | — |
| `tests/test_release_times.py` | ☆の解除時刻（1分足の数え方・文の長さ・☆だけ1回取る・時間外・失敗しても答え合わせは止まらない・judge.json の項目が同じ）。 | 約 210 行 | 内部: release_times・extractor・evaluate.judge | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_koyashi.py` | 肥しから受け取る collect（ファイルから集めたときと同じ名前・中身・時刻、使えないときに戻る、肥しだけ、受け取り場所の外に書かない、設定とコマンド）。窓口のまねのサーバーを立てる。 | 約 280 行 | 内部: collect・extractor・koyashi・test_collect | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_extract_plan.py` | 「抽出ロイド君で抽出」の集める日・終了コード（にせの cli.py を起動して通す）と、入力の検査の JPX株価 JSON。2026-12-22 | 約 190 行 | 内部: stoppred・__main__・extract_plan・core.check_layout | テストを変えたら TEST_REPORT | テスト |
| `tests/test_gates.py` | 照合ゲート（E01 別日混入・E02 2倍帯・E05 コード破損・E20 同日測定）。 | 80 行 | 内部: contracts・core.gates・core.price_limit・features<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_gui.py` | メイン画面（stoppred/gui）。中身を集める state.py は tkinter なしで確かめる。 | 633 行 | 内部: stoppred・__main__・core.readiness・gui・gui.app・tools.setup_env<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_change_rules.py` | 改修の決まり（PROJECT_RULES 5章・6章）と PR の雛形がそろっていること（指示書03の全項目・報告の6欄・未確認の欄）。 | 61 行 | 外部: 標準ライブラリだけ | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_guide.py` | 操作ガイド（docs/guide/index.html）がメニューから開けて、章の形がそろっていること。 | 22 行 | 標準ライブラリのみ | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_handoff.py` | 肥しの受け渡しファイルから足りない過去の日足を補う。 | 約 180 行 | 内部: handoff・ptypes・core.calendar<br>外部: pandas・pytest | テストを消す・飛ばして緑にするのは禁止（DEVELOPMENT 2章） | 実装済み |
| `tests/test_hold_1week.py` | 1週間保有パターン（B）。設計書 13章。見本の特徴量（b_sample）と合成データで確かめる。 | 117 行 | 内部: stoppred・strategies.base・strategies.hold_1week・strategies.registry<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_image_style.py` | 画像の文字と色（[image_style]・「設定」→「画像の文字と色」）。 | 170 行 | 内部: stoppred・gui.settings<br>外部: PIL・pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_intake_dock_codes.py` | ドラッグ＆ドロップで入れる（core/intake.py）・下の欄の配置（gui/dock.py）・エラーコードの一覧（errorcodes.py）。 | 142 行 | 内部: stoppred・__main__・core・gui・gui.dock<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_jp_calendar.py` | 休場日カレンダーを Python で作る（core/jp_calendar.py・python -m stoppred calendar）。 | 193 行 | 内部: __main__・core.calendar・core.jp_calendar<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_jpx_json.py` | JPX株価_<コード>.json（12/09 から raw に入る1銘柄1ファイル）を jpxquote の表にまとめる。 | 64 行 | 内部: core.discover・loaders.jpx_json<br>外部: pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_extractor_list_1215.py` | 抽出ロイド君1号の取得一覧 2026-12-15 版と sources.toml の突き合わせ（原本の名前が1つの入力にだけ当たる・整えた版は読まない）。 | 97 行 | 内部: core.discover | 台帳を差し替えたら EXPECTED を見直す | 実装済み |
| `tests/test_extractor_list_1216.py` | 抽出ロイド君1号の取得一覧 2026-12-16 版との突き合わせ（原本の名前・必須の列・代用で別の表を取り違えない・予想タイプの要るデータを似た名前の別の表で満たさない）。 | 227 行 | 内部: core.autosub・core.discover・core.layout・ptypes | 台帳を差し替えたら EXPECTED と当たってよい代用を見直す |
| `tests/test_extractor_list_1217.py` | 抽出ロイド君1号の取得一覧 2026-12-17 版との突き合わせ（12/16 版の確かめ方を 12/17 版の台帳で流す・増えた3モードがどの入力にも当たらない・EDINET は大量保有報告の要るデータにだけ当たる）。 | 74 行 | 内部: core.discover・（tests の）test_extractor_list_1216 | 台帳を差し替えたら見直す | 実装済み |
| `tests/test_freshness.py` | 古い・無いデータが予想（警告・説明シート・画面）に書かれ、選ぶ銘柄と predict.json の項目が変わらない。 | 88 行 | 内部: api・core.freshness・features・gui.state・tests.synth<br>外部: openpyxl・pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に書く | 実装済み |
| `tests/test_jpxquote_split.py` | 抽出ロイド君の「分割保存」で届く jpxquote（抽出roid君1号_jpxquote_分割01_<日時>.xlsx …＋最後の残り）。 | 128 行 | 内部: core.diagnose・core.discover・（tests の）test_quote_substitute<br>外部: pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_judge.py` | 答え合わせ（B）。設計書 3.6・工程5。 | 109 行 | 内部: stoppred・core.price_limit・evaluate.judge・strategies.registry<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_launcher.py` | 一括起動・一括終了（stoppred/tools/launcher.py）と「閉じて」の頼み（control.quit_*）。 | 192 行 | 内部: stoppred・tools・watch<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_layout.py` | 工程2: レイアウト検証（設計書 14章）。崩れた見本で必ず止まること。 | 104 行 | 内部: contracts・core.discover・core.io_utils・core.layout<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_limit_master_choice.py` | 値幅マスターのデイ／ナイト選択（jpxquote の終値と基準値段の一致率で翌日用を選ぶ）。 | 76 行 | 内部: core.discover・core.price_limit・features<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_limit_calc.py` | JAX の値幅表が無い日の計算（過去9日の JAX との突き合わせ・4倍は片側だけ・分割の除外・別の日の停止・設定オフ）。 | 169 行 | 内部: core.price_limit・loaders.limit_calc・tests.synth<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_links.py` | 抽出ロイド君（in）・erume（out）とのつながり（stoppred/links.py）。 | 257 行 | 内部: stoppred・__main__・gui.app・monitor<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_bulk_boxes.py` | メイン画面の一括ボックス「予想を出す」「結果を出す」（予想の種類・工程・止める・保存）と erume_deliver（偽の node）。 | 270 行 | 内部: gui.state・gui.app・erume_deliver・ptypes<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない | 実装済み |
| `tests/test_trial_out.py` | 出力先を変えた試しの予想・答え合わせと setup の動作確認が、データベース・T_N_E・台帳に触らない（KI-37・KI-38）。 | 91 行 | 内部: api・evaluate.judge・tne・tools.setup_env<br>外部: PIL・pytest | テストを消す・飛ばして緑にしない | 実装済み |
| `tests/test_ticks.py` | 呼値の切り上げを見た ◎ の判定（KI-36）。答え合わせ・ファクトチェック・的中記号が同じ答えになること。 | 56 行 | 内部: core.ticks・core.marks・factcheck・strategies.registry<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない | 実装済み |
| `tests/test_autopilot.py` | 統合自動運転: 順番・締め切り・古いデータ・やり直し・続きから・二重配信の防止・緊急停止・肥しへの入れ直し（各ツールは偽物）。 | 420 行 | 内部: autopilot・__main__<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT に書く | 実装済み |
| `tests/test_link.py` | 受け渡しの記録: 形の検証・状態の移り方・版・場所・運転の札・伏せ字。 | 約 240 行 | 内部: autopilot・link・tests.test_autopilot<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT に書く | 実装済み |
| `tests/test_flight.py` | 写し・始める前の点検・7つの証拠・15項目・知らせ・報告・読むだけの画面・再供給の比較。 | 約 470 行 | 内部: autopilot・spool・flightcheck・flightreport・tests.test_autopilot<br>外部: pytest | 同じ | 実装済み |
| `tests/test_tvquote.py` | TradingView の当日の4本値（tvquote）と JPX株価 JSON を1つの表にする・日付違いを混ぜない・指標は直近の全銘柄の日の分。 | 118 行 | 内部: loaders・core.discover・extract_plan・long_term.history・ptypes.runner |
| `tests/test_trio.py` | 3アプリを一緒に起動（stoppred/trio.py）: 設定・Windows の入口の選び方・見張りは動き出したときだけ・偽の抽出ロイド君と erume（node）で起動 → 二重起動しない → 一緒に起動したものだけ止める。 | 345 行 | 内部: trio・control・tools.launcher・__main__・gui.settings<br>外部: pytest・node（無ければ1件 skip） | テストを消す・飛ばして緑にしない | 実装済み |
| `tests/test_appmonitor.py` | 3アプリの見守りモニター（appwatch.py・gui/monitor_window.py）: 偽の抽出ロイド君（HTTP）・erume のログ・out/monitor で状態の決まり方・秘密を出さない・設定・コマンド・画面・メニュー。 | 485 行 | 内部: appwatch・gui.monitor_window・gui.app・__main__<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_livelog.py` | 「実行中ログ」の画面（stoppred/gui/livelog.py）: 右の縦のボタンで切り替え・日本語の行・ファイルに残す。 | 91 行 | 内部: gui.app・gui.livelog<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_long_term.py` | 長期目線パターン（B）。実物の JSON（tests/fixtures/jpx_json）と合成の JSON・TDnet で確かめる。 | 216 行 | 内部: stoppred・contracts・features・strategies.base・strategies.long_term・strategies.registry<br>外部: numpy・pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_margin_ratio.py` | 取組比率の単位（KI-60）。本物の 2026-12-07 の表で、％を倍に直すこと・1週間保有の点の向き・前の版が貯めた行を確かめる。 | 94 行 | 内部: features・loaders・ptypes・strategies<br>外部: pytest・pandas | 単位を変えると落ちる | — |
| `tests/test_notify.py` | 予想が出たらすぐ配信（B、writers/notify.py）。手元に小さな HTTP サーバーを立てて受け取りを確かめる。 | 149 行 | 内部: stoppred・writers<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_pick_counts.py` | 予想する銘柄数（上昇・下落それぞれ 0〜10。config/control.toml の [count]、設定 → 銘柄数）。 | 154 行 | 内部: stoppred・core.datefmt・strategies.base・strategies.registry<br>外部: PIL・pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_price_limit.py` | 制限値幅（設計書 3.1、E03・E04）。全段・床打ち・マスター優先。 | 63 行 | 内部: core.price_limit<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_ptypes.py` | 予想タイプの一覧・全部流す・答え合わせ（stoppred/ptypes）。 | 342 行 | 内部: stoppred・__main__・api・core.calendar・features・gui・gui.types_window・ptypes…<br>外部: pandas・pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_peer_dirs_version.py` | 受け渡しフォルダが設定されていてもアプリ本体を見つけるか・版の知らせ・別の日の空売り規制・画像を置くときのやり直し。 | 182 行 | 内部: extractor・links・tne・trio・collect・version_info・tools.launcher | テストを消す・飛ばして緑にしない | 実装済み |
| `tests/test_quote_substitute.py` | 当日の4本値が無いとき、手元の別のデータ（途中までの JPX株価・JPX株価の日足・JPXクオート）で代わりを作る | 164 行 | 内部: contracts・core.calendar・core.discover・core.readiness・features・gui・loaders・loaders.substitute<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_readiness.py` | データの集まり具合・信用度（core/readiness.py）と、足りなくても代用して予想する（predict --allow-missing）。 | 218 行 | 内部: stoppred・__main__・core.calendar・core.discover・core.readiness・tools.measure_confidence<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_run_once.py` | 1度に1つ（runlock）と統合運転の札（runticket）。 | 約 190 行 | 内部: api・control・core・evaluate・watch<br>外部: pytest | テストを消す・飛ばして緑にするのは禁止（DEVELOPMENT 2章） | 実装済み |
| `tests/test_wait_limit.py` | 朝の取り込みの待ちの合計の上限（KI-39）。 | 約 90 行 | 内部: collect・extractor・gapfill<br>外部: pytest | テストを消す・飛ばして緑にするのは禁止（DEVELOPMENT 2章） | 実装済み |
| `tests/test_real_1207.py` | 12/07 の実データ（抽出roid君1号の 2026-12-07 フォルダ）で入力側を確かめる。 | 141 行 | 内部: contracts・core.discover・core.io_utils・core.price_limit・features・loaders・strategies.registry<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_reference.py` | 銘柄参照表と33業種の書き方（実データで見つけた日報の業種ずれ・jpxquote の略し方）。 | 27 行 | 内部: core.reference<br>外部: pandas | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_scout_ai.py` | 新しい銘柄を探す（scout）とローカルAI（任意）。AI は偽のサーバーで確かめる（本物の AI は要らない）。 | 181 行 | 内部: __main__・ai・ai.client・scout<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_scripts.py` | 毎日の自動実行のスクリプト（B）。合成データで predict → judge が通り、終了コードが stoppred のものになる。 | 33 行 | 外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_setup.py` | 一括セットアップ（python -m stoppred setup）。タスク スケジューラ・crontab はコマンドを横取りして確かめる。 | 380 行 | 内部: __main__・collect・core.jp_calendar・tools.setup_env<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_stop_next_day.py` | 翌日S高S安パターン（B）。見本の特徴量表（tests/b_sample.py）と A の合成データで確かめる。 | 347 行 | 内部: strategies.base・strategies.registry・strategies.stop_next_day・strategies.stop_next_day.reason・strategies.stop_next_day.rules<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_store.py` | 読み込んだデータを SQLite にしまう（stoppred/core/store.py）。 | 110 行 | 内部: stoppred・core・core.datefmt<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_tne.py` | T_N_E（3つのツールの受け渡しフォルダ。stoppred/tne.py）。 | 412 行 | 内部: stoppred・collect・control・extractor・ptypes.runner<br>外部: pandas・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_triggers_options.py` | 予想のトリガーとオプション機能（docs/トリガーとオプション機能.md）。 | 661 行 | 内部: stoppred・__main__・cleanup・core.datefmt・evaluate.judge・factcheck・gui・gui.app…<br>外部: PIL・pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_unzip.py` | zip で届いた入力を展開して読む（stoppred/core/unzip.py）と、細部まで読む（タブ区切り・UTF-16・空のファイル）。 | 175 行 | 内部: core.datefmt・core.discover・core.io_utils・core.ready・core.unzip<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_versions_metrics.py` | 予想の前の版・証拠・9つの指標。 | 約 230 行 | 内部: api・core.versions・evaluate<br>外部: pandas・pytest | テストを消す・飛ばして緑にするのは禁止（DEVELOPMENT 2章） | 実装済み |
| `tests/test_watch.py` | 自動読み込み（python -m stoppred watch）: 書き終わったら分析→予想→erume。 | 196 行 | 内部: stoppred・core.datefmt・core.discover・watch<br>外部: pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_writers.py` | 書き出し・CLI・api（B）。A の合成データ（tests/synth.py）を通して out/ に書くところまで確かめる。 | 113 行 | 内部: stoppred・__main__・contracts・writers<br>外部: openpyxl・pytest | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |
| `tests/test_zoom.py` | 画面の表示倍率（stoppred/gui/zoom.py と、メイン画面の「−」「100%」「＋」・Ctrl+＋/−/0）。 | 143 行 | 内部: gui・gui.app・gui.zoom<br>外部: pytest・tkinter | テストを消す・飛ばして緑にしない。仕様を変えたときだけ期待値を直し、TEST_REPORT.md に残す | 実装済み |

## tests/fixtures/（テスト用データ。実データの抜粋・壊した見本）

中身は取得元（JPX・JAX・Japannext・TDnet など）の公開データの抜粋で、秘密情報は含まない。ファイルが多いのでフォルダ単位で記録する（ファイル名は `git ls-files tests/fixtures` で全件見られる）。

| フォルダ | 本数 | 役割 | 使うテスト | 変更時の注意 |
|---|---|---|---|---|
| `tests/fixtures/2026-12-07/` | 30 | 12/07 予想の実データ（12/04 相場）。README.md あり | test_real_1207.py・test_diagnose.py・test_unzip.py ほか | 読み取り専用として扱う。差し替えると期待値が変わる |
| `tests/fixtures/backtest_days/` | 24 | 過去8日の日報と JAX マスター（使う列だけ） | test_backtest_days.py | 読み取り専用として扱う。差し替えると期待値が変わる |
| `tests/fixtures/jpx_json/` | 4 | 12/09 の JPX株価_<コード>.json 実物 | test_jpx_json.py・test_long_term.py | 読み取り専用として扱う。差し替えると期待値が変わる |
| `tests/fixtures/layouts/` | 13 | 壊した値幅マスターの見本（ヘッダ無し・列入れ替え・cp932 など）。README.md あり | test_layout.py | 読み取り専用として扱う。差し替えると期待値が変わる |
| `tests/fixtures/records/` | 2 | 過去の運用の予想記録 680 件 | test_calibrate.py・test_judge.py | 読み取り専用として扱う。差し替えると期待値が変わる |


## 今回追加した資料（docs/、2026-12-13）

| パス | 役割 |
|---|---|
| `docs/README.md` | 管理資料の入口・概要・資料の一覧 |
| `docs/VERSION` | 現在のバージョン（0.6.3） |
| `docs/CHANGELOG.md` | 変更履歴 |
| `docs/RELEASE_NOTES.md` | リリース情報 |
| `docs/PROJECT_STATUS.md` | 開発・稼働状況 |
| `docs/FEATURES.md` | 機能一覧 |
| `docs/ROADMAP.md` | 改善計画 |
| `docs/TODO.md` | 未完了事項 |
| `docs/USER_MANUAL.md` | 操作説明書 |
| `docs/FAQ.md` | よくある質問 |
| `docs/TROUBLESHOOTING.md` | トラブル対応 |
| `docs/SCREEN_REFERENCE.md` | 画面・ボタン・入力項目 |
| `docs/SPECIFICATION.md` | 機能仕様 |
| `docs/ARCHITECTURE.md` | システム構成 |
| `docs/TECHNICAL_REFERENCE.md` | 技術リファレンス |
| `docs/API_REFERENCE.md` | API 仕様 |
| `docs/DATABASE.md` | データベース設計 |
| `docs/CONFIGURATION.md` | 設定説明書 |
| `docs/DEPENDENCIES.md` | 依存ライブラリ |
| `docs/FILE_REFERENCE.md` | この資料 |
| `docs/DEVELOPMENT.md` | 開発・保守手順 |
| `docs/TEST_REPORT.md` | 動作検証結果 |
| `docs/KNOWN_ISSUES.md` | 既知の問題 |
| `docs/SECURITY.md` | セキュリティ |
| `docs/BACKUP_RESTORE.md` | バックアップ・復元 |
| `docs/MIGRATIONS.md` | データ移行記録 |
| `docs/CHANGE_IMPACT.md` | 変更影響管理 |
| `docs/DECISIONS.md` | 設計判断記録 |
| `docs/RELEASE_CHECKLIST.md` | リリース前チェック |
| `docs/PROJECT_RULES.md` | 資料更新のルール |
