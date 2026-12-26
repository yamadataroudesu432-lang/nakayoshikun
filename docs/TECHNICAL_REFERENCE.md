# 技術リファレンス（TECHNICAL_REFERENCE）

基準: main `91c86e6`（PR #66 まで）。コマンドの一覧は `stoppred/__main__.py` の argparse から機械的に取り出した（2026-12-13）。

## 1. コマンド（`python -m stoppred <コマンド>`）

共通の引数: `--strategy <パターン>`（既定 `stop_next_day`。`hold_1week`・`long_term`）、`--out <出力の親フォルダ>`（既定 `out/`。`out/` 以外にすると試しとみなし、`predict`・`judge` はデータベース・T_N_E・答え合わせの台帳に書かない。`types run` は T_N_E に置かない）。`--root <フォルダ>` で別の仲良し君のフォルダを指せる（テスト用）。日付の引数は `2026-12-08` のほか `2026/12/8`・`20261208` でもよく、読めない書き方は終了コード 1（2026-12-23）。
Windows では `.venv\Scripts\python -m stoppred …`。

| コマンド | 引数 | 中身 | 書くもの |
|---|---|---|---|
| `predict` | `--date` `--raw` `--n` `--dry-run` `--notify` `--force` `--strict` `--allow-missing` | 予想を作る | out/<日付>/<パターン>/・SQLite・out/errors/ |
| `readiness` | `--date` `--raw` `--json` `--start-ok` | 集まり具合と信用度（終了コード 0 予想できる／4 代用すれば／1 できない）。`--start-ok` は朝の自動実行用で、collect が集め終わっていれば必須が欠けていても 0 | なし |
| `judge` | `--date` `--raw` `--dry-run` `--skip-missing` | 答え合わせ | judge.*・_JUDGED・records.csv |
| `backtest` | `--from` `--to` `--raw` | 期間の検証 | out/ |
| `calibrate` | `--from` `--to` `--min-n` `--records` `--backtest-rows` | 到達率表の更新案（設定は書き換えない） | out/calibrate_*.toml・*_compare.csv |
| `collect` | `--date` `--for predict\|judge` `--extractor-out` `--raw` `--wait-min` `--dry-run` `--force` `--auto-extract` `--no-auto-extract` | 抽出ロイド君の取得記録（T_N_E/抽出ロイド君out があればそこ）と、data・output・T_N_E の日付フォルダ（D と T だけ）から日付フォルダ | data/raw/<日付>/・collect.json |
| `daycheck` | `--date`（必須） `--raw` | 予想の前の前日/当日確認（足りないと 1）。predict の前にも自動で流れる（`[folders] daycheck`） | なし（標準出力だけ） |
| `tne` | `status\|show\|setup\|set\|root` `[場所]` `--path` | T_N_E の場所と使っているかを見る／フォルダを作る（足りない分だけ、既存は消さない・上書きしない）／場所を変える（`""` で既定） | setup: T_N_E/ の中のフォルダ。root: config/control.local.toml |
| `extractor` | `show\|find\|inspect\|on\|off\|auto-on\|auto-off\|set\|run` `--mode` `--date` `--no-collect` `--path` `--deep` `--time-limit` `--all` `--save` `--days` `--json` | 抽出ロイド君を探す・調べる・設定・抽出 | config/collect.local.toml |
| `links` | `--json` | つながりを1回調べる | なし |
| `appmonitor` | `--demo` `--once` `--json` | 3アプリの見守りモニターを開く（2つ目は開かない）。`--once`／`--json` は画面を開かず1回だけ読んで出す | なし（設定を変えたときだけ config/control.local.toml） |
| `calendar` | `--years` `--refresh` `--check` `--source auto\|cao\|rules` `--quiet` | 休場日カレンダー | config/holidays.csv |
| `setup` | `--extractor-out` `--no-schedule` `--unschedule` `--test` `--dry-run` `--no-open` | 初回の準備 | 多数（out/setup.log・タスク・ショートカット） |
| `gui` | `--date` | メイン画面 | out/gui.log など |
| `calendar-html` | `--force` `--open` | 予想と結果のカレンダー | out/calendar/index.html |
| `doctor` | `--date` `--days` `--json` `--no-schedule` | 運用チェック（✗ があれば 1） | out/doctor.log |
| `watch` | `--level` `--once` `--interval` | 自動読み込み | out/watch.log・out/monitor/・out/<日付>/watch.json |
| `export` | `--date` `--items` `--all` `--format xlsx,csv` `--raw` `--dest` `--list` | 予想データのダウンロード | out/<日付>/<パターン>/export/ |
| `stop` | — | 分析の中断 | out/monitor/ の依頼ファイル |
| `cleanup` | `--yes` | いらないデータの削除（`--yes` が無ければ一覧だけ） | 消す |
| `urls` | `list\|analyze\|extract` `--date` `--for` `--raw` | 取得できなかった URL | out/<日付>/urls.json・urls.md |
| `factcheck` | `--date` `--no-cross` `--raw` | 結果配信のファクトチェック | factcheck.json |
| `image` | `--date` `--kind predict\|judge` `--split both\|separate\|up\|down` | 提供スペースの PNG | out/<日付>/<パターン>/*.png |
| `fonts` | `--check` `--root` | 画像用フォントを取る | assets/fonts/ |
| `scout` | `--date` `--raw` `--ai` `--no-ai` `--dry-run` | 新しい銘柄を探す | out/<日付>/scout/ |
| `ai` | `--check` `--enable` `--disable` `--provider` `--endpoint` `--model` | ローカルAI の設定 | config/ai.local.toml |
| `store` | `import\|stats\|restore` `--from` `--to` `--date` `--dest` | SQLite | data/store/・data/raw/ |
| `types` | `list\|run\|judge\|stats\|data` `--date` `--raw` `--only` `--force` `--no-low-priority` | 予想タイプ | SQLite の ptype_* |
| `codes` | `[言葉かコード]` | エラーコードの一覧 | なし |
| `check-layout` | `--raw` `--date` | 入力の検査 | out/errors/ |
| `diagnose` | `--raw` `--file` `--logical` `--date` `--only` | 修復プロンプト（悪いファイルがあれば 5） | out/errors/<日付>/ |
| `erume` | `--kind morning\|result` `--date`（どちらも必須） `--mode register\|draft\|check` `--timing` `--test` | erume に配信予約を頼む（承認は erume の画面） | erume の側 |
| `erume-settings` | `show\|set`（くわしい引数は [API_REFERENCE.md](API_REFERENCE.md)） | erume の配信設定を見る・変える | erume の config.json・tags.json（erume が書く） |
| `trio` | `start\|stop\|status` `--from` `--no-wait` | 3アプリを一緒に起動・一緒に起動したものだけ止める・状態 | logs/run/trio.json |
| `autopilot` | `status\|run\|serve\|plan\|dashboard\|compare\|pause\|stop\|resume\|retry\|resolve` `--slot morning\|close` `--date` `--mode full\|semi\|dryrun\|extract\|predict\|judge\|prepare\|deliver\|store\|reimport\|maintenance` `--dry-run` `--step` `--result sent\|unsent` `--port` `--json` | 統合自動運転: 様子・1回流す・見張り続ける・何をするか見るだけ・読むだけの画面・肥しからの再供給の比較・一時停止・緊急停止・再開・やり直し・配信したか不明のときの判断（0=うまくいった／待っている・1=止まっている・3=休場日） | out/autopilot/・T_N_E/連携/ |

ほかのモジュールの入口:

| 入口 | 中身 |
|---|---|
| `python -m stoppred.tools.launcher start\|stop\|status\|health\|deps\|note` | 一括起動・終了・稼働チェック（`--only watch\|gui`、`health --full`） |
| `python -m stoppred.tools.measure_confidence --raw-root <親> [--write]` | 信用度の掛け率を測り直す |
| `python -m stoppred.tools.plan_compose <raw_root> [--write]` | バックテストの組み合わせ表を作る |
| `python -m stoppred.tools.build_reference <xlsx…>` | config/stock_reference.csv を作り直す |

## 2. 終了コード

| コード | 意味 |
|---|---|
| 0 | 正常 |
| 1 | 必須ファイルが無い・壊れている・まだ集め終わっていない・引数の誤り・想定外のエラー（`__main__.py` は想定外の例外も 1 で返す。読み取り専用・空き容量なし・設定の書き方の誤りは対処も出す） |
| 2 | 日付照合に失敗 |
| 3 | 休場日 |
| 4 | 候補不足（出力はされる）／readiness では「代用すれば予想できる」 |
| 5 | 入力のレイアウト不一致／diagnose・check-layout で悪いファイルあり |
| -1・127 | メイン画面のボタンで流したときの画面側の記録（起動できなかった等） |

想定エラー E01〜E21・入力の診断 D-・起動の B- は `python -m stoppred codes` と [設計書.md](設計書.md) 6章。

## 3. 環境変数

| 名前 | 使う所 | 意味 |
|---|---|---|
| `PYTHONUTF8=1` | BAT・scripts | 出力を UTF-8 に |
| `PYTHON` | scripts/*.bat・*.sh | 使う Python（既定は .venv） |
| `STRATEGIES` | scripts | 流すパターン（既定 `stop_next_day hold_1week long_term`） |
| `WAIT_MIN` | daily_predict | collect の待ち（既定 30 分） |
| `JUDGE_WAIT_MIN` | daily_judge | 答え合わせの待ち（既定 200 分） |
| `COLLECT=0` | scripts | collect を飛ばす（手で置く運用） |
| `ALLOW_MISSING=1` | daily_predict | 代用して予想する |
| `TYPES=0` | scripts | 予想タイプを流さない |
| `STOPPRED_EXTRACTOR_OUT` | collect.py | 抽出ロイド君の output の場所 |
| `NAKAYOSHI_NOTIFY=0` | writers/notify.py | すぐ配信を一時的に止める |
| `NAKAYOSHI_STORE=0` | core/store.py | SQLite に保存しない（テストで使う） |
| `NAKAYOSHI_TNE=0` | tne.py | T_N_E を読みも書きもしない（テストで使う。tests/conftest.py） |
| `STOPPRED_TNE_ROOT` | tne.py | 設定の `[tne] root` が空のときの T_N_E の場所（テスト・一時的な切り替え用） |
| `NAKAYOSHI_NO_GUI` | tools/setup_env.py | setup の最後にメイン画面を開かない |
| `url_env` で指定した名前（例 `NAKAYOSHI_DISCORD_WEBHOOK`） | writers/notify.py | 配信先の URL（秘密。ファイルに書かない） |

## 4. 出力ファイル

| ファイル | 中身 |
|---|---|
| `out/<日付>/<パターン>/predict.json` | 予想（schemas/predict.schema.json。stop_high・stop_low・warnings・data_quality など） |
| `…/predict.xlsx` | 7シート（予想記録・提供スペース・集計・ストップ高予想・ストップ安予想・シミュレート結果・説明） |
| `…/judge.json`・`judge.xlsx` | 答え合わせ（◎☆〇×・騰落率・100株損益・4本値） |
| `…/run.log` | 使ったファイル・md5・相場日・ゲート ✓⚠✗・警告・一覧 |
| `…/status.json` | 終了コードと原因（held＝提供を止めた理由） |
| `…/_DONE`・`_JUDGED` | 書き終わりの合図 |
| `…/notify.json`・`factcheck.json`・`image_*.png`・`image_edits.json`・`export/` | 配信結果・ファクトチェック・画像・シートの手直し・ダウンロード |
| `out/<日付>/watch.json`・`urls.json`・`scout/` | 自動読み込みの様子・URL の解析・scout |
| `out/errors/<日付>/` | 一覧.md・修復プロンプト_<ファイル名>.md |
| `out/monitor/` | gui.json・watch.json・events.jsonl・quit_<名前>.request |
| `out/calendar/index.html` | カレンダー |
| `out/daily.log`・`setup.log`・`gui.log`・`gui_error.log`・`watch.log`・`doctor.log` | 各ログ |
| `logs/launcher.log`（1 MB×5世代）・`logs/<名前>.out.log`・`logs/run/<名前>.json` | 起動・終了の記録 |
| `logs/実行中ログ.log`（1 MB×3世代） | メイン画面の「実行中ログ」に出した日本語の行（秘密らしい文字は伏せる） |
| `T_N_E/仲良し君out/提供画像/予想画像・結果画像/<予想日>.png`・`<予想日>_<HHMM>.png` | 提供画像の写し（erume が読む。T_N_E があるときだけ） |
| `T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/` | 予想.csv・予想.json・使った値.csv・使用データ/・使用データ.json・メモ.txt |
| `data/history/<パターン>/records.csv` | 答え合わせの記録（UTF-8 BOM） |
| `data/history/long_term/tdnet.csv` | 長期用の TDnet 台帳 |

## 5. 文字コード・改行

- 書く CSV は UTF-8（BOM 付き）。書き出しは `core/io_utils.py` の `write_csv` の1か所（tests/test_encoding.py）。
- ログは UTF-8。`__main__.py` は標準出力を UTF-8 にする（タスク スケジューラからのリダイレクト対策）。
- `.bat` は UTF-8・CRLF、1行目は ASCII。1〜7行目で `chcp 65001` にしてから同じファイルを新しい cmd で読み直す（日本語の Windows はコード ページ 932 で始まり、途中で切り替えると cmd が日本語の行を読み違えて「コマンドとして認識されていません」を出すため。終了コードはそのまま返す。tests/test_encoding.py）。`.sh`・`.command` は LF（.gitattributes）。
- 入力は文字コードを自動判定（cp932・UTF-8・UTF-16）。証券コードは文字列（285A のような英字入り）。

## 6. 軽さのための決まり（コードで確かめたもの）

- watch は pandas を読まず、30 秒ごとに一覧と大きさ・時刻だけ見る。重い処理は別プロセス・低い優先度。
- launcher は起動・終了・チェックのときだけ動き常駐しない。
- `ptypes/__init__.py`・`core/ready.py`・`gui/state.py` は pandas を読まない（画面から呼ぶため）。
- PC の中を探すのはボタン・`extractor find` のときだけ。
- 日付フォルダの探索（core/dayfolders.py）はフォルダの一覧だけを見て、日付と読めたフォルダの中には潜らない。中身を読むのは D・T の2つだけ。コピーは大きさと更新時刻が同じなら飛ばす（md5 を毎回取らない）。
- T_N_E への写しは同じドライブならハードリンク（`os.link`）でディスクを増やさない。
- 見守りモニター（appwatch.py・gui/monitor_window.py）は図形を開いたときに1回だけ作り、こまごとに座標と色だけ変える（既定 8 こま／秒）。相手の様子は別スレッドで 2 秒ごと、大きさ・更新時刻が変わったファイルだけ読む（プロセス一覧は取らず、PID を1つずつ聞くだけ）。窓が隠れている間は止まる。
- 実行中ログの画面は起動時に1つ作るだけ。行は最大 3,000 行、ファイルは1行ずつ追記し、大きさは覚えた数で比べる（毎回 stat しない）。
- 画像は自動では書かない（`[image] auto = false`）。ローカルAI は既定オフで、使っても問い合わせは方向ごとに1回、終わればモデルを降ろす（`keep_alive = "0"`）。
