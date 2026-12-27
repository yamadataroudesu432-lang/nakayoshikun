# API 仕様（API_REFERENCE）

**仲良し君には HTTP API・Web サーバーは無い**（ポートを開かない。`stoppred/tools/launcher.py` の説明と、コード中に HTTP サーバーの実装が無いことを確かめた）。
外から使う入口は次の4つ。

1. コマンド（`python -m stoppred …`）… [TECHNICAL_REFERENCE.md](TECHNICAL_REFERENCE.md) 1章
2. Python から呼ぶ関数（`stoppred.api` ほか）… この資料の1章
3. ファイルでの受け渡し（predict.json・_DONE・out/monitor/・T_N_E など）… 2〜4章
4. 仲良し君から外へ出す通知（`[notify]`）・外への問い合わせ … 5〜6章

## 1. Python API

### stoppred.api

```python
from stoppred import api
d = api.predict("2026-12-08")                 # predict.json と同じ形の dict（ファイルは書かない）
d = api.predict("2026-12-08", write=True)    # out/2026-12-08/stop_next_day/ にも書く
j = api.judge("2026-12-08")                  # judge.json と同じ形の dict
```

| 関数 | 引数 | 返り値 | 失敗したとき |
|---|---|---|---|
| `predict(target_date, strategy="stop_next_day", raw_dir=None, *, write=False, **kw)` | 日付（`date` か `"YYYY-MM-DD"`）・パターン・入力フォルダ | dict（predict.json の形） | `contracts.StopPredError`（`exit_code` つき） |
| `judge(target_date, strategy="stop_next_day", raw_dir=None, *, write=False, **kw)` | 同上 | dict（judge.json の形） | 同上 |
| `run_predict(...)` | 同上 | 結果オブジェクト（payload・exit_code・context） | 例外にせず exit_code で返す（CLI が使う）。`n` に 1 未満を渡したときは `StopPredError` |

### 入力側（A）の関数（docs/HANDOFF_A.md）

| 関数 | 中身 |
|---|---|
| `stoppred.features.build(date, raw_dir=None, history_dir=None)` | 特徴量の表（`contracts.FEATURE_COLUMNS`）・警告・meta |
| `stoppred.features.load_labels(date)` | 答え合わせ用の4本値 |
| `stoppred.evaluate.backtest.run_backtest(...)` | バックテスト |
| `stoppred.core.check_layout.check_layout(...)` | 入力の検査 |

例外 `StopPredError` の子クラスと終了コード: `MissingInputError`=1、`UnreadableFileError`=1（ファイルを開けない。`LayoutError` の子なので、推奨の入力なら使わずに続く。2026-12-23）、`DateGateError`=2、`HolidayError`=3、`LayoutError`=5（候補不足 4 は例外にしない）。定義は `stoppred/contracts.py`（`CONTRACT_VERSION = "1.0"`）。

終了コード 7（`EXIT_BUSY`、2026-12-27）: 同じ予想日・同じパターンがほかで動いている。例外ではなく `RunResult(7, None, …)` で返り、何も書かない。`python -m stoppred ticket` は 0（今までどおり動く）か 7（統合運転の札があるので予約を見送る）を返す。札の形は core/runticket.py の先頭。

### 補助スコアのプラグイン

`plugins/<名前>.py` に `score(row, direction, params) -> float`。`row` は候補の1行、`direction` は `"up"`/`"down"`、`params` は `strategies/stop_next_day.toml` の `[scorer_params.<名前>]`。加点 = score × `[scorers]` の加点幅（[plugins/README.md](../plugins/README.md)）。

### 予想パターン

`strategies/<名前>.toml` と `stoppred/strategies/<名前>/` を置く。持つ関数は `stoppred/strategies/base.py` の型どおり（設計書 13.2）。

## 2. predict.json（★ erume との約束）

- 形の正本: `schemas/predict.schema.json`（`schema_version` "1.0"。書く前に検証する）。項目を足すときは schema_version を上げる。
- 必須の項目: `schema_version`・`strategy`・`target_date`・`generated_at`・`rule_version`・`warnings`・`stop_high`・`stop_low`（ほかに `trade_date`・`data_quality`・`image` などが入る。追加の項目は許可されている）。
- `data_quality.items[].status`: `substituted`（必須を代用）・`dropped`（推奨のファイルはあるが、別の日・読めないので使わなかった。`reason` にわけ）・`fallback`・`missing`。`data_quality.dropped` は dropped の論理名の一覧（KI-21 で追加）。当日の4本値を別のデータで作ったときは quote_today の item の `how` に使った元と銘柄数、`keep` に信用度の掛け率が入る（2026-12-13 追加）。中身を調べて自動で見つけたファイルで代用したときは、その item に `auto`=true・`source_file`（元ファイル名）・`rows`（件数）も入る（2026-12-14 追加）。
- `out/<予想日>/substitutes.json`（2026-12-14 追加）: `{target_date, trade_date, inputs: [...], types: [...], updated_at}`。inputs は予想が書く（その回の代用。無ければ空の一覧で上書き）、types は予想タイプの実行が書く（代用で出せたタイプ・新しい予想タイプの候補）。各要素は `kind`・`logical`・`label`・`how`・`file`・`rows`・`keep`・`reason`。
- `out/substitute/代用の記録.csv`（2026-12-14 追加、UTF-8 BOM、足していくだけ）: 記録日時・予想日・相場日・種類・項目・項目名・代用元・元ファイル・銘柄数（件数）・信用度の掛け率・わけ。
- `stop_high`・`stop_low` の1行の必須項目: `rank`・`code`・`name`・`base`・`stop`・`pts`・`pts_value`・`r`・`conditions`・`confidence`・`hit_rate`・`material`・`sector`・`reference`・`reason`。
- `material` は備考に使える文（2026-12-26 から表題入り。例「好材料: 通期連結業績予想の修正(上方修正)」。全角34文字まで。無ければ空）。同じ `code` は `stop_high`・`stop_low` を通して1回だけ。
- **predict.json・judge.json の形と `_DONE` は、変える前にユーザーに知らせる**（2026-12-26 の決まり。tests/test_erume_contract.py が項目を見張る）。
- judge.json に足した項目（統合自動運転の準備、今までの項目は同じ）: `prediction`（`version`・`generated_at`・`timing`・`sha256`）と `metrics`（schema nakayoshi-metrics/1。中身は [SPECIFICATION.md](SPECIFICATION.md) 3章）。
- `evidence.json`（schema nakayoshi-evidence/1）で、配信に使った predict.json の SHA-256 から版が分かる。前の版は `versions/*/predict.json`。貯めて溜めて肥しは `versions/` を予想として数えない（tamete 0.9.31 の仕分けで確かめた）。
- 時刻は `+09:00`（outputs.toml `[json] timezone`）。
- 読む側: erume の `scripts/from_predictor.py`（README 3章。erume のリポジトリは今回見ていない＝未確認）。

## 3. 終わりの合図と状態

| ファイル | 意味 | 読む側 |
|---|---|---|
| `out/<日付>/<パターン>/_DONE` | 予想を書き終えた（止まった日・信用度が基準未満の日は置かない） | erume（最大30分待つ） |
| `…/_JUDGED` | 答え合わせを書き終えた | erume（夜 22:00〜22:30） |
| `…/status.json` | 終了コード・原因・held | メイン画面・erume |
| `data/raw/<日付>/collect.json` の `state` | `collecting` 集めている途中・`waiting` 必要な取得がまだ無い・`done` 集め終えた（先頭の項目。無ければ前の版の記録で `done` と同じ。`waiting` のときは `seen` にその時点のファイル名） | predict・watch |

### T_N_E での受け渡し（stoppred/tne.py、T_N_E のフォルダがあるときだけ）

決まり（2026-12-13 ユーザー指定）: デスクトップの `T_N_E/` に「ツール名in」「ツール名out」を置き、データを渡すときは in、取りに行くときは out を使う。

| 場所 | 向き | 中身 | 相手 |
|---|---|---|---|
| `T_N_E/抽出ロイド君out/manifest/` | 読む | 抽出ロイド君の取得記録。あれば collect はここを抽出ロイド君の出力として読む | 抽出ロイド君 |
| `T_N_E/抽出ロイド君out/Raw/<日付>原本`・`<日付>加工` | 読む | 日付フォルダとして読む（前営業日と当日だけ。`read_raw`） | 抽出ロイド君 |
| `T_N_E/仲良し君in/<日付>/` | 読む | ほかのツールが仲良し君に送ったデータ（`read_in`） | どのツールでも |
| `T_N_E/仲良し君out/提供画像/予想画像/<予想日>.png`・`結果画像/<予想日>.png` | 置く | 提供スペース画像。同じ場所に `<予想日>_<HHMM>.png` も。stop_next_day 以外は `_<パターン>`、上昇・下落を分けた画像は `_上昇`／`_下落` が付く | erume（erume の scripts/lib/tne.py が `<予想日>.png` を読む。erume のリポジトリは見ていない＝未確認） |
| `T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/` | 置く | 予想.csv・予想.json・使った値.csv・使用データ/・使用データ.json・メモ.txt | 人・ほかのツール |

置くのは写し（out/ の中身は残る）。既存のファイルは消さない・上書きしない。置けなくても予想は止めない。

## 4. 状況モニター（out/monitor/）

拡張機能などが「仲良し君に問い合わせずに」今の状態を知るためのファイル（`stoppred/monitor.py`、仕様は [トリガーとオプション機能.md](トリガーとオプション機能.md)）。

| ファイル | 中身 |
|---|---|
| `out/monitor/<出どころ>.json` | gui／watch／cli ごとの今の状態（schema `nakayoshi-monitor/1`）。.tmp に書いてから置き換える |
| `out/monitor/events.jsonl` | 出来事を1行1つの JSON（大きくなると events.1.jsonl へ。上限は `[monitor] events_max_kb`） |
| `out/monitor/quit_<名前>.request` | 一括終了の「閉じて」の依頼（launcher が書き、watch・gui が読んで閉じる） |
| `out/monitor/raise_gui.request` | 2つ目のメイン画面を開こうとしたときの「前に出て」の依頼（2つ目が書き、開いている画面が1秒以内に消して前に出る。3秒消えなければ2つ目が理由を表示。2026-12-13） |

`config/control.toml [monitor] enabled = false` なら何も書かない。

## 5. 外へ出す通知（`config/outputs.toml [notify]`、既定オフ）

| type | 送るもの |
|---|---|
| `discord` | Discord の Webhook に上位の銘柄（方向ごとに `top` 件）を文字で |
| `slack` | Slack の Incoming Webhook に同じ文字を |
| `webhook` | 任意の URL に JSON（`text` と predict.json の中身 `payload`） |
| `command` | 任意のコマンドを起動。置き換わる文字: `{date}` `{strategy}` `{kind}` `{erume_kind}`（predict→morning／judge→result）`{out_dir}` `{json}` `{exit_code}` `{root}` |

URL は `url_env`（環境変数の名前）か git に入らない `config/outputs.local.toml` に書く。結果は `…/notify.json`。見本は `config/outputs.local.toml.example`。

## 6. 仲良し君から外への問い合わせ

| 相手 | いつ | 中身 |
|---|---|---|
| 内閣府の祝日 CSV（`https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv`） | `calendar`（setup・毎朝） | 取れなければ祝日法の計算で作る |
| Google Fonts（fonts.googleapis.com・fonts.gstatic.com） | `fonts`（setup） | 画像用フォント3本 |
| ローカルAI（`http://127.0.0.1:11434` Ollama／`http://127.0.0.1:1234/v1` LM Studio など OpenAI 互換） | scout の解説（オンのときだけ） | プロキシを通さない |
| source_info.toml の取得元 URL | `urls analyze`（押したときだけ） | 最初の 1 バイトだけ取りに行く（Range: bytes=0-0） |
| [notify] の送り先 | 予想・答え合わせの直後（オンのときだけ） | 上の5章 |
| PyPI・winget | setup.bat（足りないときだけ） | ライブラリ・Python |
| 抽出ロイド君（`http://127.0.0.1:<run/server.json の port>`） | 見守りモニターが開いて見えている間だけ（2 秒ごと。待機中の `/api/jobs` は 10 秒に1回） | GET `/api/jobs/active`・`/api/status/<id>?log_offset=n`・`/api/jobs` だけ（読むだけ。書き込み・停止の API は呼ばない）。プロキシを通さず 1 秒で諦める |

見守りモニターが読むファイル（書かない）: `<抽出ロイド君>/run/server.json`・`settings.json`（決まった項目だけ）、`<erume>/config/config.json`（schedule だけ）・`logs/daily/<日付>_<種類>.log`、仲良し君の `out/monitor/*.json`。`python -m stoppred appmonitor --json` は3つの様子を `{"extractor"|"nakayoshi"|"erume": {state, label, pct, done, total, eta, elapsed, step, message, error, detail, settings, where}}` で出す。

## 3アプリを一緒に起動（stoppred/trio.py、2026-12-15）

- コマンド: `python -m stoppred trio start [--from extractor|erume|nakayoshi] [--no-wait]`（きっかけのアプリ以外を起動。0=うまくいった・1=起動できないものがあった）・`trio stop`（一緒に起動したものだけ止める）・`trio status`。`python -m stoppred.tools.launcher start|stop` に `--no-trio`（仲良し君だけ）。
- 記録: `logs/run/trio.json`（`last_start`・`origin`・`started.{extractor|erume}` に `at`・`how`・`dir`・`pid`・`create_time`、抽出ロイド君は `server_pid`・`port`、erume は `ui`＝操作画面の PID と開始時刻）・`logs/run/trio_start.json`・`logs/run/trio.lock`・`logs/trio.out.log`（別のプロセスで流したときの出力）・`logs/trio_<名前>.out.log`（Mac/Linux の相手の出力）。
- 相手に使うもの: 抽出ロイド君 `run/server.json`（読むだけ）・GET `/api/jobs`（起動の確認）・`.venv` の python で `tools/launcher.py stop --port N`（止める。取得中なら相手が止めない）。erume 127.0.0.1:`erume_port` への接続・GET `/api/status`。プロキシは通さない。
- 環境変数 `NAKAYOSHI_TRIO=1`: これが付いて開いたメイン画面は一緒に起動を流さない（start_all.bat・一緒に起動から開いたとき）。

## 統合自動運転（stoppred/autopilot.py、2026-12-26）

- コマンド: `python -m stoppred autopilot`（TECHNICAL_REFERENCE）。見るだけなら `plan`・`dashboard`。常駐は `serve`、タスク スケジューラなどから1回ずつなら `run --slot morning|close`。
- 工程: `check` → `extract` → `collect` → `store_raw` → `predict` → `store_predict` → `prepare` → `deliver` → `store_delivery`。
- 相手に流すもの: 抽出ロイド君 `cli.py run --mode batch_stop_pre|batch_stop`、肥し `-m app.ops start --no-browser`・`-m app.cli import-source extractor_files|extractor|nakayoshikun|erume … --since`、erume `scripts/import_images.py`・`plan_delivery.py`（`node scripts/py.mjs` 経由）と `python -m stoppred erume`。
- 相手から読むもの: 抽出ロイド君 `output/manifest/*.json`、erume の `output/manifest.json`・`registered.json`（配信登録したかは registered.json で決める）。
- 記録 `out/autopilot/<日付>/<slot>.json`（`schema: nakayoshi-autopilot/1`）: `steps.<工程>.{state,attempts,why,at}`・`versions`・`seal`（予想と画像の sha256）・`spool`（肥しに入れ直す工程）。state は pending・running・done・waiting・retry・failed・held・confirm（配信したか不明）・off・spooled。
- `steps.<工程>.code` は異常の番号、`partial` は「進めてよいが、できなかったものがある」（どちらも当てはまるときだけ付く）。
- `remake`: 人が predict 以前からのやり直しを選んだ印。予想・答え合わせが出来たら消える。寄り前は `deliver_until` を過ぎると、出来ている予想は作り直さず前のまま続け、書き換わっていれば止める（まだ1回も出していない予想は出す）。

### 受け渡しの記録 tool-link/1（stoppred/link.py、2026-12-27）

- 場所は `T_N_E/連携/<対象日>/<run_id>/`（T_N_E を使わない設定なら `out/autopilot/link/`）。工程ごとに `<番号>_<工程>.json`、運転全体が `run.json`。形は [schemas/tool-link-1.schema.json](../schemas/tool-link-1.schema.json)。書く前に自分で検証する。
- `run_id` は `<YYYYMMDD>-morning|night-<2桁の番号>`。`off` だった工程を後から流すと番号が1つ上がる。
- `revision` は中身が変わったときに1つ上がり、前の版は `<番号>_<工程>.r<版>.json` に残る。`file_path` は各ツールのフォルダからの場所（PC の絶対パスは書かない）。
- `run.json` の `wrong_moves` は、表に無い状態の移り方をした回数の記録（普段は空）。
- 書けないとき・検証に合わないときも、取得と予想は止めない。ただし配信へは進まない（配信の証拠がそろわない）。

| processing_status | いつ |
|---|---|
| PENDING・QUEUED・RUNNING・VALIDATING | まだ・順番待ち・実行中・中身の確かめ中 |
| WAITING_DATA・WAITING_APPROVAL | データ待ち・erume の画面の承認待ち |
| RETRYING・PAUSED | やり直し待ち（肥しへの入れ直しも）・一時停止と緊急停止 |
| SUCCESS・PARTIAL_SUCCESS | できた・一部だけできた |
| FAILED・BLOCKED・UNKNOWN・CANCELLED | 失敗・止めた・結果が不明・流さない設定 |

| 番号 | 意味 | 自動でやり直すか |
|---|---|---|
| E101・E102・E103 | ツールが見つからない・異常終了・時間切れ | 配信以外はする |
| E201・E202・E203 | 通信の失敗・取得元の拒否・まだ公表されていない | E202 はしない |
| E301〜E305 | 必須データの不足・日付違いか古い・形式の変化・ハッシュの不一致・件数の異常 | E303・E305 はしない |
| E401・E402 | 予想の失敗・答え合わせの失敗 | 締切まで |
| E501〜E505 | 画像の不足・承認なし・配信先の画面かログイン・配信の結果が不明・二重配信のおそれ | 画像の作り直しだけ |
| E601 | 肥しへの保存の失敗 | する |
| E701・E702・E703 | 空き容量・時計・締切 | しない |

### 運転の札・写し・整合性（2026-12-27）

- 運転の札 `T_N_E/連携/運転の札.json`: `schema_version`（tool-link/1）・`data_type`（run.ticket）・`run_id`・`target_date`・`session`（morning・night）・`started_at`・`expires_at`。今日の札で期限内なら、各ツールは自分の予約を見送る。手での操作と、統合自動運転からの依頼は止めない。
- 肥しへは `import-source … --result-json`（肥し 0.9.33 から）で頼み、返った `originals[].sha256` と写しの SHA-256 が同じときだけ「一致を確認」とする。それより古い肥しでは一致を確かめられないので、写しを消さない。
- 整合性15項目の結果 `mismatch.json`: `items[]` に `no`・`check`・`result`（OK・NG・不明・対象外）・`detail`。肥しが `result = NG` を相違として読む。
- erume へは `python -m stoppred erume … --caller controller --delivery-mode <配信モード> --deadline <HH:MM> --image-sha256 <画像>`。送信の確認は erume の `scripts/check_sent.mjs --json`。

## erume に配信予約を頼む（stoppred/erume_deliver.py、2026-12-15）

- コマンド: `python -m stoppred erume --kind morning|result --date <予想した日> [--mode register|draft|check] [--timing HH:MM|now|same] [--test]`（`same` は前回と同じ時刻、`--test` は erume のテスト用のタグに送る。2026-12-20）。メイン画面の「予想を出す」「結果を出す」の最後の工程が使う。
- 中身: erume のフォルダ（links.resolve_peers の erume）で `node scripts/deliver.mjs --kind K --date D` を1回流し、その終了コードを返す。`register` は `--register --approval-dir <erume の config の upload.screenshotDir。既定 logs>`（配信登録は erume の操作画面の「配信前の確認」で確認番号を承認したときだけ）、`draft` は `--draft`、`check` は何も足さない（確認一覧だけ）。`--timing` を省くと erume の config の sendTime。
- erume の操作画面（127.0.0.1:`[trio] erume_port` の GET `/api/status`）が応答しないときは、承認できないので `register` を `draft` に下げる（そう出す）。erume のフォルダ・`scripts/deliver.mjs`・Node.js が無いときは原因と直し方を出して終了コード 2。erume の中身は変えない。

## erume の配信設定を読む・変える（stoppred/erume_deliver.py、2026-12-20）

- コマンド: `python -m stoppred erume-settings show [--json]`・`erume-settings set [--morning-time|--result-time HH:MM|now|same] [--morning-title|--result-title 書式] [--morning-tags|--result-tags|--test-tags "a,b"] [--dry-run]`。終了コード 0=読めた・保存できた（変わる項目が無ければ何もしない）、2=erume が無い・入力の誤り・erume が断った。
- 関数: `read_settings(root)` → `{"ok","dir","how","settings","warning","error"}`（settings は erume の書き出しの deliveries・tags など）。`apply_settings(root, new, dry_run=False, current=None)` → `{"ok","changed","bundle","output","error"}`。`make_bundle(cur, new)` は変わった項目だけにし、タグが空・タイトルが空・読めない時刻なら ValueError。
- 中身: erume のフォルダ（配信予約と同じ決め方）で、仲良し君の Python で `scripts/setup.py --export <一時ファイル>` / `--apply <一時ファイル> [--dry-run]` を1回流す（erume の一括セットアップと同じ確かめ方・.bak）。erume の中身は変えない。押したときだけ流し、常駐しない。`scripts/setup.py` が無い古い erume なら理由を返す。
