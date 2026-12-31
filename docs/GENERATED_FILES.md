# 生成されるファイルの定義（GENERATED_FILES）

基準: 仲良し君 main `9a25a81`（PR #83 まで。2026-12-17 調査）。抽出ロイド君は「取得一覧 2026-12-17 版」（抽出ロイド君 main `9da79ad`）と配布物 `extractor-droid-no1_latest_20261213_2100.zip`、erume は配布物 `erume_latest_20261213_2100.zip` を読んだ。

3つのアプリ（抽出ロイド君・仲良し君・erume）が**動いたときに作る・書き換えるファイルとフォルダ**を、名前の決まり・場所・中身・いつ何が作るか・設定で切り替えられるかで1つずつ定義する。Git に入っているファイルの役割は [FILE_REFERENCE.md](FILE_REFERENCE.md)、設定の項目は [CONFIGURATION.md](CONFIGURATION.md)、SQLite の表は [DATABASE.md](DATABASE.md)。

## 0. 調べ方と確かさ

| 印 | 意味 |
|---|---|
| **実** | 仲良し君の全テスト（623 件、Linux・Python 3.13）を、ファイルを開いて書いた・フォルダを作った・名前を変えた・SQLite を開いた瞬間をすべて記録する仕掛け（Python の audit hook）をつけて流し、**実際にそのファイルができた**ことを確かめた |
| **コ** | コードを読んで確かめた（テストでは作られなかった。画面の操作・Windows でしか動かない所など） |
| **台** | 抽出ロイド君の取得一覧 2026-12-17 版（利用者から受け取ったもの。[抽出ロイド君1号_取得一覧_2026-12-17.md](抽出ロイド君1号_取得一覧_2026-12-17.md)）に書いてある |
| **未** | 確かめられなかった |

- Windows の実機では確かめていない（Windows でしか作られないショートカット・タスク スケジューラは**コ**だけ）。
- 抽出ロイド君の 12/14〜12/17 のコードは手元に無い（このセッションから見られるリポジトリは仲良し君だけ）。12/13 の配布物のコードで確かめ、12/17 の取得一覧と食い違う所は取得一覧を正とした。
- erume は 12/13 の配布物だけ。仲良し君と受け渡しをするファイル（T_N_E・out/ を読む所）を中心に書いた。

## 1. 名前の書き方の決まり（3つのアプリ共通の読み方）

| 書き方 | 意味 | 例 |
|---|---|---|
| `<予想日>` | 仲良し君が**予想する日**（相場の日）。`YYYY-MM-DD` | `2026-12-18` |
| `<日付>`（data/raw） | 入力フォルダの日付＝予想日。読むときはどの書き方でも受け付ける（`20261218`・`2026_12_18`・`12月18日` など。core/datefmt.py）が、仲良し君が**作る**ときは `YYYY-MM-DD` | `data/raw/2026-12-18/` |
| `<パターン>` | 予想のパターン（strategies/*.toml の名前）: `stop_next_day`（翌日のストップ高・安）・`hold_1week`・`long_term` | `stop_next_day` |
| `<HHMM>` / `<HHMMSS>` | ファイルを作った時刻（その PC の時計）。日付と組み合わせて版を分ける | `0612`・`061230` |
| `<日時>`（抽出ロイド君） | 取得した時刻 `YYYYMMDD_HHMMSS` | `20261217_173000` |
| `*.tmp`・`*.tmp.xlsx`・`*.tmp.png` | 書きかけ。書き終わったら本当の名前に置き換える（読む側が書きかけを読まない）。残っていたら落ちた跡なので消してよい（cleanup が 10 分より古いものを消す） | `predict.json.tmp` |
| `_DONE`・`_JUDGED` | 中身が空の「合図」。ある＝そこまで終わった | |

**日付の意味に注意**: 仲良し君の `out/<予想日>/` は「予想する日」。抽出ロイド君の `output/raw/<日付>/` は「保存した瞬間の日付」、T_N_E の `Raw/<日付>原本` は「取得を始めた日」、ファイル名の `<日時>` は「取得した時刻」で、**どれも相場の日とは限らない**（取得一覧の「日付の見分け方」）。

## 2. 仲良し君（nakayoshikun）

場所はどれも仲良し君のフォルダ（以下 `<仲良し君>`）からの相対パス。コマンドの `--out` を渡すと `out/` の代わりにそこへ書く（`predict`・`judge` はそのとき `data/store`・T_N_E・`data/history/<パターン>/records.csv` に書かない。2026-12-23）。

### 2.1 予想・答え合わせの出力 `out/<予想日>/<パターン>/`

予想（predict）と答え合わせ（judge）は**同じフォルダ**に書く（答え合わせは予想した日のフォルダに足す）。書く順は config/outputs.toml の `[predict] formats`・`[judge] formats`。合図（status）は必ず最後、配信（notify）はその後。

| ファイル | いつ・何が作る | 中身 | 切り替え | 確 |
|---|---|---|---|---|
| `predict.json` | 予想のたび（`python -m stoppred predict`・メイン画面「予想を出す」・watch・毎朝の BAT）。writers/json.py | 予想（方向ごとの銘柄・確度・理由）、data_quality（予想信頼度 confidence・代用の記録 items）、警告。schemas/predict.schema.json の検証に通ってから書く | `[files] predict_json` で名前を変えられる | 実 |
| `predict.xlsx` | 予想のたび。writers/xlsx.py | 人が見る表（シート名と順は strategies/<パターン>.toml の output_sheets、列名は outputs.toml `[columns]`） | `[predict] formats` から外せば書かない | 実 |
| `evidence.json` | 予想のたび（status より前）。core/versions.py | 予想の証拠（schema nakayoshi-evidence/1）: 版の番号・作った日時・timing（事前／事後）・deliverable_time（8:30 まで）・rule_version・入力ごとの名前／大きさ／SHA-256・predict.json の SHA-256 | — | 合成 |
| `universe.csv` | 予想のたび | その予想の対象銘柄とストップ値段（code・stop_high・stop_low）。見逃し率の計算に使う | — | 合成 |
| `versions/<番号3桁>_<作成時刻 YYYYMMDD-HHMMSS>/` | 同じ日・同じパターンで予想し直すとき、書く前 | 前の予想一式の写し（predict.json・xlsx・画像・evidence.json・`_DONE` など）。**消さない** | — | 合成 |
| `logs/run/<予想日>_<パターン>.lock` | 予想・答え合わせのたび。core/runlock.py | 空（1度に1つの鍵。残っていても次の実行は止まらない） | control.toml `[link] lock` | 合成 |
| `backups/<YYYYMMDD-HHMMSS>/`（manifest.json・config/・data/） | 1日1回（毎日の答え合わせの最後）・`backup`。backup.py | 設定・記録・データベースの控えと、件数・SHA-256 の一覧。書いている間は `.part` | control.toml `[backup]` | 合成 |
| `judge.json` | 答え合わせのたび（`judge`・「結果を出す」・夜の BAT） | 予想した銘柄ごとの結果（記号 mark・オリジナル記号 custom_mark・騰落率・100株損益・4本値） | `[files] judge_json` | 実 |
| `judge.xlsx` | 答え合わせのたび | 答え合わせの表 | `[judge] formats` | 実 |
| `run.log` | 予想・答え合わせのたびに**追記**（同じファイルに両方）。writers/log.py | 使った入力ファイル・ゲート（日付照合など）・警告・配信の結果 | — | 実 |
| `status.json` | 予想・答え合わせの最後（writers/status.py） | 終了コード・書いたファイル・止まった理由・提供を止めた理由 held（信頼度不足・ファクトチェック） | — | 実 |
| `_DONE` | 予想がうまくいき、信頼度が `[predict] min_confidence` 以上のとき。止まったときは前の `_DONE` を**消す** | 空（erume が読んでよい合図） | `[files] done`・`done_on_few_candidates` | 実 |
| `_JUDGED` | 答え合わせがうまくいったとき | 空 | `[files] judged` | 実 |
| `factcheck.json` | 答え合わせのたび（status より前）。writers/factcheck.py・`python -m stoppred factcheck` | judge.json の記号・騰落率・集計・4本値の食い違い problems | control.toml `[factcheck]` | 実 |
| `notify.json` | 配信（`[notify]`）が有効なとき、合図を置いた直後 | 送り先ごとの送信の記録（同じ日・同じパターンで二度送らないため） | outputs.toml `[notify] enabled`・環境変数 `NAKAYOSHI_NOTIFY=0` | 実 |
| `notify_command.log` | 送り先が `type = "command"` で `wait = false` のとき**追記** | 起動したコマンド（erume など）の出力 | 同上 | コ |
| `image_predict.png`（上昇・下落を1枚） / `image_predict_up.png` / `image_predict_down.png` | 「画像を書き出す」・`python -m stoppred image`・`[image] auto = true` のとき予想のたび・**T_N_E があれば stop_next_day は毎回**（`[tne] auto_images`） | 提供スペースの画像（列は `[image]`、出し方は `[image] split` = both / separate / up / down） | control.toml `[image] auto`・`split`、`[tne] auto_images` | 実 |
| `image_judge.png` / `image_judge_up.png` / `image_judge_down.png` | 答え合わせについて同上 | 的中記録の画像 | 同上 | 実 |
| `image_judge_erume.png` | 答え合わせの画像を書くとき、画面の列の設定が erume の9列と違えば（T_N_E の結果画像用。KI-20） | erume が受け付ける9列の結果画像 | `[tne]` | 実 |
| `image_<predict\|judge>_select_<HHMMSS>.png` | 見本で範囲を選んで「選んだ範囲を画像に」 | 選んだ行・列だけの画像（押すたびに別名で増える） | — | コ |
| `image_edits.json` | 見本の行・セルを手で直したとき（sheet.py） | `{"predict": 手直し, "judge": 手直し}`。予想そのものは変えず、見本と画像にだけ重ねる | — | 実 |
| `export/予想データ_<予想日>_<パターン>_<HHMMSS>.xlsx` | 「ダウンロード」・`python -m stoppred export`（Excel を選んだとき） | 選んだ項目を1項目1シート。104万行を超える表は `<名前>_2` … のシートに分ける | export.local.toml（形式・項目・保存先 dest） | 実 |
| `export/予想データ_<予想日>_<パターン>_<HHMMSS>/<番号2桁>_<項目名>.csv` | 同上（CSV を選んだとき） | 項目ごとの CSV（UTF-8 BOM つき）。番号は選んだ順の 01〜。取れなかった項目は `00_とばした項目.csv` | 同上 | 実 |

### 2.2 日ごとのファイル `out/<予想日>/`

| ファイル | いつ・何が作る | 中身 | 切り替え | 確 |
|---|---|---|---|---|
| `substitutes.json` | 予想・予想タイプの実行で、足りないデータを別のファイルで代用したとき（core/autosub.py） | その日の代用の一覧（予想タイプの実行が読む） | control.toml `[substitute]` | 実 |
| `watch.json` | 自動読み込み（watch）がその日を見回ったとき | その日の最後の様子（段・結果） | config/watch.toml | 実 |
| `trigger.json` | 時間のトリガー（`[trigger] on_time`）が動いたとき | `{"date", "time_fired": [動いた時刻]}`（起動し直しても同じ時刻で二度動かないため） | control.toml `[trigger]` | 実 |
| `urls.json`・`urls.md` | `python -m stoppred urls analyze / extract` | 取得できなかった入力と URL、つながるか・なぜ取れないか（md は人が読む用） | — | 実 |
| `types/types.json`・`types/picks.csv` | 予想タイプを流したとき（`types run`、予想のあと自動） | その日のタイプごとの結果と選んだ銘柄 | predict_types.local.toml（タイプのオン／オフ） | 実 |
| `scout/scout.json`・`scout.csv`・`scout.md` | 「新しい銘柄を探す」・`python -m stoppred scout` | 予想に入っていない兆しのある銘柄（md は読み物。ローカルAI がオンなら解説つき） | config/ai.toml `[scout]`・ai.local.toml | 実 |

### 2.3 out/ の直下（日をまたぐもの）

| ファイル・フォルダ | いつ・何が作る | 中身・残す量 | 切り替え | 確 |
|---|---|---|---|---|
| `watch.log` | 自動読み込み（watch）が**追記** | 見回り・分析・予想・配信の記録 | cleanup の `log_max_mb`（5 MB を超えたら後ろの半分だけ残す） | 実 |
| `watch.lock` | watch の起動中（二重起動の防止） | 鍵。落ちれば OS が外す | — | 実 |
| `gui.log` | メイン画面のボタンで流したコマンドの出力を**追記**（下の欄「実行ログ」タブと同じもの） | コマンドの行・Python のエラーの全文 | `log_max_mb` | コ |
| `gui_error.log` | メイン画面が開けなかったとき**追記**（main.bat から） | 開けなかった理由 | — | コ |
| `daily.log` | 毎日の自動実行（scripts/daily_predict.bat・daily_judge.bat・weekly_calibrate.bat、Mac/Linux は .sh）が**追記** | 各手順の開始・終了コードと出力 | `log_max_mb` | 実 |
| `setup.log` | setup.bat・`python -m stoppred setup` | セットアップの結果（✓・✗） | — | 実 |
| `doctor.log` | `python -m stoppred doctor`（運用チェック） | チェックの結果。何も書き換えない | — | 実 |
| `errors/<予想日>/修復プロンプト_<元のファイル名>.md`・`一覧.md` | 予想・答え合わせ・check-layout が止まった／ファイルを捨てたとき、`python -m stoppred diagnose` | 悪い入力ファイルを別の AI に直してもらう文と一覧。良いファイルには何も書かない | cleanup `errors_keep_days`（30 日） | 実 |
| `substitute/代用の記録.csv` | 代用したとき**追記**（ずっと足していく） | 日時・予想日・項目・代用元・元ファイル・銘柄数・信用度 | `[substitute]` | 実 |
| `types/stats.csv`・`stats.json` | 予想タイプの答え合わせ・`types stats` | タイプごとの成績 | — | 実 |
| `types/export/予想データ_<日付>_types_<HHMMSS>.xlsx`（と同じ名前のフォルダの CSV） | 「予想タイプの一覧」の窓の「書き出す」 | 予想タイプの集計・明細・一覧 | — | コ |
| `calendar/index.html`・`calendar/.sig` | 「表示 → カレンダー」・`calendar-html` | 予想と結果のカレンダー（ネット不要）。`.sig` は材料の印（変わっていなければ作り直さない） | — | 実 |
| `monitor/<gui\|watch\|cli>.json` | 状態が変わったとき（始まった・段が進んだ・終わった）。出どころごとに1プロセスだけが書く | 今の状態（running・last・last_error・PID） | control.toml `[monitor] enabled` | 実 |
| `monitor/events.jsonl`・`events.1.jsonl` | 出来事を1行1つの JSON で追記。`events_max_kb`（1024 KB）を超えたら `.1` に回す | 出来事の記録 | `[monitor]` | 実 |
| `monitor/stop.request` | 「分析の中断」・`python -m stoppred stop` | 中断の頼み（watch が読んで消す。古いものは期限切れ） | — | 実 |
| `monitor/quit_<watch\|gui>.request`・`raise_<名前>.request` | stop_all.bat が「閉じて」と頼むとき／二重に開こうとしたとき前に出す頼み | 頼みの合図 | — | 実 |
| `backtest/backtest_<パターン>_<開始日>_<終了日>_<rows\|by_conditions\|by_r_band\|by_direction\|by_substitute\|skipped\|provenance>.csv`・`…_status.json`・`…_run.log` | `python -m stoppred backtest` | 期間検証の結果（行・集計・とばした日・出どころ） | — | 実（名前の形） |
| `calibrate_<パターン>_<最後の日>.toml`・`…_compare.csv` | `calibrate`・毎週土曜の weekly_calibrate | 到達率表の更新**案**（設定は書き換えない）と比較表。データが無いと `<最後の日>` が `empty` | — | 実 |

### 2.4 data/（入力・記録）

| ファイル・フォルダ | いつ・何が作る | 中身 | 切り替え | 確 |
|---|---|---|---|---|
| `data/raw/<予想日>/<元の名前>` | `collect`（抽出ロイド君の取得記録・T_N_E から写す）、zip の展開、SQLite からの戻し、左下の受け口へのドロップ | 入力ファイル。名前は**元のまま**（抽出ロイド君の名前。4章） | collect.local.toml・`[tne] read_raw / read_in` | 実 |
| `data/raw/<予想日>/<名前>__<zip名>.<拡張子>` | zip を展開したとき、同じ名前で中身が違うファイルがあったとき | 展開したファイル（どちらも消さない） | — | コ |
| `data/raw/<予想日>/collect.json`・`collect_judge.json` | collect（judge は `--for judge`） | 何をどこから写したか、limit_master の固定 pins、集め終わったか（collect.json の先頭の `state`）、読んだ所（`source`。ファイル／肥し） | — | 実 |
| `data/raw/<予想日>/.gapfill.json` | collect（足りない入力があったとき。[gapfill] が入のとき） | 足りない入力・取りに行かせた一括と取得・終了コード・秒数、取りに行かなかったときはその理由（note）。毎回上書き | [gapfill] enabled | 実 |
| `data/raw/<予想日>/.minute.json` | judge（☆があり、1分足を取れたとき） | ☆の銘柄のその日の1分足（時刻・高値・安値・終値）。もう一度答え合わせをしても取り直さない。消せば取り直す | [release_times] enabled | 試 |
| `data/koyashi_cache/<予想日>/` | collect（`[koyashi] mode` が auto か koyashi のとき） | 肥しから受け取ったファイルの置き場所（抽出ロイド君の output と同じ並び）。使うものは data/raw に写すので、消しても困らない。新しい3日分だけ残して自動で消す。Git に入れない | `[koyashi] mode` | 実 |
| `data/raw/.zips.json`・`data/raw/<予想日>/.zips.json` | zip を展開したとき | 展開済みの zip（同じ zip を二度展開しない） | — | 実 |
| `data/raw/<予想日>/.autosub.json` | 中身から代用を探したとき | 見たファイルの結果（同じファイルを二度読まない） | `[substitute] auto_files` | 実 |
| `data/store/nakayoshi.sqlite`（と `-wal`・`-shm`） | 予想が入力を読み終えたとき、`store import`、予想タイプ | 入力ファイルの圧縮コピー（files）・読み取った表（t_<表>）・予想タイプ（ptype_*）・日足（bars）。表は [DATABASE.md](DATABASE.md) | config/store.toml `[store] enabled`・store.local.toml。cleanup `store_keep_days` | 実 |
| `data/history/<パターン>/records.csv` | 答え合わせのたびに追記（同じ日・方向・コードは上書き） | 予想と結果の記録（較正・カレンダー・成績の材料） | — | 実 |
| `data/history/layouts.json` | 予想が入力を読むたび | 入力の列の並び（レイアウト）の記録（変わったら気づくため）。export は書かない | — | 実 |

### 2.5 config/ の中で書き換えるもの

`*.local.toml` は「この PC だけ」の設定で Git に入らない。**画面から保存すると書く**もの（書くときは `.tmp` を経て置き換える）:

| ファイル | 書く画面・コマンド | 確 |
|---|---|---|
| `config/control.local.toml` | 設定ウィンドウ（トリガー・画像の列・保存先 T_N_E・一緒に起動・代用・予想する日・見守りモニターなど） | 実 |
| `config/collect.local.toml` | 設定「抽出ロイド君」タブ・`python -m stoppred extractor`・setup（抽出ロイド君の場所） | 実 |
| `config/inputs.local.toml` | 設定「使うファイル」タブ・`python -m stoppred inputs set` | 実 |
| `config/gui.local.toml` | メイン画面の表示（倍率・下の欄・タブ・一括ボックスの選択・成績の表示など） | 実 |
| `config/marks.local.toml` | 「表示 → 的中記号の設定」 | 実 |
| `config/predict_types.local.toml` | 予想タイプのオン／オフ | 実 |
| `config/ai.local.toml` | ローカルAI の設定・`python -m stoppred ai on/off` | 実 |
| `config/export.local.toml` | ダウンロードの窓（形式・項目・保存先） | 実 |
| `config/outputs.local.toml`・`watch.local.toml`・`store.local.toml` | 仲良し君は**書かない**（読むだけ。人が手で作る。outputs.local.toml には配信先の URL など秘密が入りうる） | コ |

Git に入っているファイルを書き換えるもの（どれも明示的に流したときだけ）:

| ファイル | 書くコマンド | 確 |
|---|---|---|
| `config/holidays.csv` | `python -m stoppred calendar`（休場日を作って入れる。毎朝の daily_predict も `calendar --quiet` を流す）・setup | 実 |
| `config/source_info.toml` | `python -m stoppred.tools.measure_confidence --write`（開発者用） | コ |
| `config/backtest_compose.toml` | `python -m stoppred.tools.plan_compose --write`（開発者用） | コ |

### 2.6 logs/（起動・終了の記録）

| ファイル | いつ・何が作る | 残す量 | 確 |
|---|---|---|---|
| `logs/launcher.log`（`.1`〜`.5`） | start_all.bat・stop_all.bat・health_check.bat・setup.bat（stoppred/tools/launcher.py） | 1 MB で回して5世代 | 実 |
| `logs/watch.out.log`・`logs/gui.out.log` | start_all.bat で起動した watch・メイン画面の画面出力（落ちたときの Python のエラー） | — | コ |
| `logs/run/<watch\|gui>.json`・`<名前>.lock` | 起動したとき（PID とプロセスの作られた時刻。二重起動の防止と、安全に止めるため） | 止めたら消す | 実 |
| `logs/run/trio.json`・`trio.lock` | 3アプリを一緒に起動したとき（[trio]） | 何をいつ起動したか | 実 |
| `logs/run/trio_start.json` | メイン画面・自動読み込みから「一緒に起動」を流したとき | 流れている途中の PID と作られた時刻（一括終了が使う） | 実 |
| `logs/run/appmonitor.lock` | 見守りモニターを開いている間 | — | コ |
| `out/autopilot/<日付>/<morning\|close>.json`・`.log` | 統合自動運転（`autopilot`）を流したとき | 工程ごとの状態・回数・理由、4ツールの版、配信する予想と画像のハッシュ、肥しに入れ直す予定／各ツールの出力。消すと続きから流せない | 実 |
| `T_N_E/連携/<日付>/<run_id>/<番号>_<工程>.json`・`….r<版>.json`・`run.json` | 統合自動運転を流したとき（`[link] enabled`。既定で書く。T_N_E が無ければ `out/autopilot/link/`） | 受け渡しの記録（tool-link/1）／中身が変わる前の版／運転全体の様子。消すと整合性の点検ができない。肥しに入る | 実 |
| `T_N_E/連携/<日付>/<run_id>/mismatch.json`・`report.md` | 運転が終わりまで進んだとき・止まったとき | 整合性15項目の結果／運転結果の報告 | 実 |
| `T_N_E/連携/運転の札.json` | `[ticket] enabled = true` で見張りが動いている間（既定は作らない） | 各ツールが自分の予約を見送るための札。期限が過ぎれば効かない | 実 |
| `out/autopilot/spool/<日付>/<時間帯>/<工程>/r<版>/…`・`<時間帯>.json` | 肥しに入れる直前 | 肥しに渡すファイルの写し／写しごとの SHA-256 と状態。一致を確かめた写しだけ自動で消える。手で消さない | 実 |
| `out/autopilot/notices.jsonl` | 止まった・遅れた・終わったとき | 知らせ（情報・警告・重大）。外へは送らない | 実 |
| `out/autopilot/resupply.json` | `autopilot compare` | ファイルで受け取ったデータと、肥しから受け取ったデータの比較の記録 | 実 |
| `out/autopilot/<日付>/<morning\|close>/old/<パターン>_<predict\|judge>_<ハッシュの先頭12字>.json` | 統合自動運転が予想・答え合わせを作り直す直前 | 作り直す前の predict.json・judge.json の写し。自動では消さない | 実 |
| `out/autopilot/PAUSE`・`STOP`・`run.lock`・`serve.lock` | 一時停止・緊急停止／運転中・見張り中 | PAUSE・STOP は `autopilot resume` で消える | 実 |
| `out/monitor/autopilot.json`（出来事は `events.jsonl`） | 統合自動運転 | 今の工程・最後のエラー | 実 |
| `logs/trio_<extractor\|erume>.out.log` | Mac/Linux で抽出ロイド君・erume を一緒に起動したときの相手の出力 | — | 実 |
| `logs/実行中ログ.log`（`.1`・`.2`） | メイン画面の「実行中ログ」 | 1 MB で回して3世代 | コ |

秘密（パスワード・API キー・Webhook の URL）はどのログにも書かない作り（SECURITY.md）。

### 2.7 そのほか（リポジトリの外を含む）

| もの | 名前・場所 | いつ・何が作る | 確 |
|---|---|---|---|
| フォント | `assets/fonts/LibreBaskerville-Bold.ttf`・`NotoSansJP-Bold.ttf`・`NotoSansJP-Black.ttf` | setup・`python -m stoppred fonts`（Google Fonts から1回だけ） | 実 |
| デスクトップのショートカット | `<デスクトップ>/仲良し君.lnk`（Windows だけ。`.venv\Scripts\pythonw.exe -m stoppred gui`、作業フォルダは仲良し君のフォルダ） | setup の手順7・ツールメニュー | コ |
| タスク スケジューラ | 「仲良し君 予想」（平日）・「仲良し君 答え合わせ」（平日）・「仲良し君 較正」（土曜）・「仲良し君 自動読み込み」（ログオン時）。時刻は config/setup.toml | setup（Windows） | コ |
| crontab | nakayoshikun の区画（予想・答え合わせ・較正） | setup（Mac/Linux） | 実 |
| 一時フォルダ | `<OS の一時フォルダ>/stoppred_bt_<ランダム>/` | backtest の途中（終わったら消す） | 実 |

### 2.8 T_N_E（3つのアプリの受け渡しフォルダ）に仲良し君が置くもの

T_N_E のフォルダがあるときだけ（`[tne] enabled`。場所は `[tne] root`、空ならデスクトップの `T_N_E`）。**写し**を置く（同じドライブならハードリンク）。T_N_E に置けなくても予想は止めない。

| 場所 | 中身 | いつ | 切り替え | 確 |
|---|---|---|---|---|
| `T_N_E/仲良し君in/`・`仲良し君out/`・`抽出ロイド君in/`・`抽出ロイド君out/Raw/`・`erumein/`・`erumeout/`・`仲良し君out/提供画像/予想画像/`・`…/結果画像/`・`仲良し君out/予想銘柄タイプ<番号>_<名前>/` | 空のフォルダ（足りないものだけ作る。T_N_E そのものは「セット」のときだけ作る） | 「セット」・`python -m stoppred tne setup`、起動のたびに1回（`auto_setup`） | `[tne] auto_setup` | 実 |
| `T_N_E/仲良し君out/提供画像/予想画像/<予想日>.png` | stop_next_day の予想の画像（**erume が読む名前**。予想し直したら新しい方に置きかえ） | 予想の画像を書いたとき | `[tne] save_images`・`auto_images` | 実 |
| `T_N_E/仲良し君out/提供画像/予想画像/<予想日>_<HHMM>.png` | 同じ画像の写し（`<HHMM>` は予想を作った時刻。前の版が残る） | 同上 | 同上 | 実 |
| `T_N_E/仲良し君out/提供画像/結果画像/<予想日>.png`・`<予想日>_<HHMM>.png` | 答え合わせの画像（erume の9列。`<HHMM>` は**予想**の時刻） | 答え合わせの画像を書いたとき | 同上 | 実 |
| 上の名前に `_<パターン>`（stop_next_day 以外）・`_上昇`／`_下落`（分けた画像） | 例 `2026-12-18_hold_1week_上昇.png` | 同上 | 同上 | 実 |
| `T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/メモ.txt` | 予想した／データ不足／エラーと、足りないデータ・入力フォルダ・書いた時刻（UTF-8 BOM） | 予想タイプを流したとき（オフのタイプは書かない） | `[tne] save_types` | 実 |
| 同 `予想.csv`・`予想.json`・`使った値.csv` | そのタイプの予想（方向・順位・コード・銘柄名・点数・基準値段・目標値段・決済日・理由・同じ日に選んだ別のタイプ）と、選んだ銘柄の予想に使った値 | 予想したタイプだけ | 同上 | 実 |
| 同 `使用データ/<元の名前>`・`使用データ.json` | そのタイプが要る入力の写しと元の場所（1パターン 200 本を超えると写さず場所だけ） | 同上 | 同上 | 実 |

フォルダ名の `<名前>` に `\ / : * ? " < > |` があれば `_` に変える（例 `予想銘柄タイプ1_翌日ストップ高・安（現行 v4）`）。

## 3. 名前の付け方の決まり（仲良し君の中で守ること）

新しく出力を足すときは次に合わせ、この資料に行を足す（PROJECT_RULES の表）。

1. 予想・答え合わせに付くものは `out/<予想日>/<パターン>/`、日に付くものは `out/<予想日>/`、日をまたぐものは `out/<種類>/`。
2. 日付は `YYYY-MM-DD`、時刻は `HHMM`（版）か `HHMMSS`（押すたびに増えるもの）。
3. 書くときは `.tmp` に書いてから置き換える（画像・xlsx は拡張子の前に `.tmp`）。
4. 追記するログは out/*.log か logs/ に置き、残す量（回す・半分にする）を決める。
5. 合図は中身の無いファイル（`_` で始まる）。
6. 秘密は書かない。

## 4. 抽出ロイド君（extractor-droid-no1）

場所は抽出ロイド君のフォルダ（以下 `<抽出ロイド君>`）からの相対パス。シート名・列は [抽出ロイド君1号_取得一覧_2026-12-17.md](抽出ロイド君1号_取得一覧_2026-12-17.md)（59 モード・956 シート）。

### 4.1 取得したデータ

| ファイル・フォルダ | 名前の決まり | 中身 | 切り替え | 確 |
|---|---|---|---|---|
| `output/<接頭辞>_<モード>_<日時>.xlsx` | 接頭辞の既定は `抽出roid君1号`（設定 `output_prefix`）。`<日時>` は `YYYYMMDD_HHMMSS`（取得した時刻）。例 `抽出roid君1号_batch_stop_20261217_173000.xlsx` | 表（モードごとのシート）。10万行を超える日付つきの表は年ごとのシート（`2025年`…、104万行を超えると `_続き2`）、見出しを整えた版 `<元の名前>_整形` が足される | 設定 `export_format`（xlsx / csv / parquet） | 台・コ |
| `output/<接頭辞>_<モード>_<日時>.csv`・`.zip`・`.parquet`・フォルダ | CSV: シート1枚なら `.csv`、2枚以上ならシートごとの CSV を入れた `.zip`。Parquet: 1枚なら `.parquet`、2枚以上ならフォルダの中にシートごとの `.parquet` | 同上 | 同上 | 台 |
| JPX株価情報（jpxquote）の分割保存 | 件数が多いと途中で `<接頭辞>_jpxquote_分割01_<日時>.xlsx`・`分割02` … に分け、最後の残りを通常の `<接頭辞>_jpxquote_<日時>.xlsx` に出す（分割に入るのは JPX株価_現在値・日足・投資指標。仲良し君の読み方は PR #73） | 全銘柄の株価・日足 | 設定 `chunk_rows`（30万行） | 台 |
| `output/raw/<保存した日 YYYY-MM-DD>/<取得先>_<シート名>.<拡張子>` | 原本（取ったままのファイル）。同じ名前で**中身が違う**ときは `<取得先>_<シート名>__<HHMMSS>_<sha256 の頭8桁>.<拡張子>` で両方残す（同じ中身なら再利用）。仲良し君の collect はこの `__HHMMSS_xxxxxxxx` を除いた名前で「同じファイル」と見て一番新しいものを使う | 原本 | 設定 `reuse_raw`・`reuse_raw_days` | コ・台 |
| `output/raw/<保存した日>/<取得先>_<シート名>.csv` | PDF などから読み取った表（証券コードつき）の CSV | 解析済みの表 | — | コ |
| `output/raw/<日付>/tvquote_日本株_<YYYYMMDD>.csv`・`.json` | 当日の4本値を TradingView でまとめて取ったもの（一括 batch_stop のときだけ。日付は相場日）。CSV の列は JPX株価_現在値 と同じ名前。売買代金は 出来高×(高値＋安値＋終値)÷3 の見積もり。この日の `JPX株価_<コード>.json` は、TradingView に無い銘柄と突き合わせの10銘柄だけになる（週に1回は全銘柄） | 当日の4本値・JSON は取ったままの原本 | 設定 `jpxquote_tv_first`（既定オン） | コ |
| `output/raw/<日付>/JPX株価_<コード>.json`・`JPX株価_該当なし_<コード>.json` | jpxquote の原本（銘柄ごと。1日 約4,400本）。同じ名前で中身が違えば上の `__<HHMMSS>_<8桁>` が付く | 原本 | — | 台・実（仲良し君のテストの見本） |
| `JPXクオート_p<番号>.json` | jquote（JPXクオート一括）のページごとの原本と仲良し君は見ている（loaders/substitute.py）。抽出ロイド君の側の名前の決まりはコードで未確認 | 原本 | — | 未 |
| `output/manifest/<開始日時 YYYYMMDD_HHMMSS>_<モード>.json` | 取得記録（schema `extractor-manifest/1`）。仲良し君の collect が読む | mode・state・started_at・finished_at・warnings・files（path は output/ からの相対・kind raw/parsed/export・sha256 など） | 設定 `manifest_enabled`（既定オン） | コ |
| `output/resume/<モード>.json` | 大量抽出の「続きから」（最後まで終われば消す） | 済みの銘柄・条件の指紋 | 設定 `resume_enabled` | コ |
| `output/catalog/<日付>/` | 日付指定DL（/catalog）で取ったファイルと取得サマリー | — | — | コ |
| `output/lineage/<job_id>.json` | ジョブごとの来歴（モード・日時・行数・出力ファイル・結合ソース） | — | — | コ |
| `output/audit/records.jsonl`・`抽出先台帳.csv`・`抽出先台帳.md` | `tools/audit_sources.py`（台帳を作り直すとき） | 取得先の台帳 | — | 台 |
| そのほか output/ の直下 | `<接頭辞>_market_<日時>.xlsx`（市場データ225）・`統合マスター_<日時>.xlsx`・`<モデル名>.pkl`・`<モデル名>_importance.csv`（AutoML）・`.explore_cache/`・`db_quarantine/` | 各画面で作ったとき | — | コ |

### 4.2 データベース・設定・記録

| ファイル | 中身 | 確 |
|---|---|---|
| `data/quantsniper.db` | 蓄積 DB（株価・指標など） | コ |
| `data/jsda_lending.sqlite`・`data/short_positions.sqlite` | 株券等貸借・空売り残高の DB | コ |
| `data/by_source/`・`data/by_source/snapshot/` | 取得先別 DB（`python cli.py bysite`） | コ |
| `data/backups/` | 設定画面「DB のバックアップ」の控え | コ |
| `settings.json` | 設定（画面 /settings から保存。API キーが入るので Git に入らない） | コ |
| `run/server.json`・`run/server.lock` | 起動中の本体の管理情報（PID・ポート・終了用の合言葉）と二重起動の鍵。正常に終われば消す | コ |
| `logs/launcher.log` | start・stop・health・check の結果（1 MB で回して5世代） | コ |
| `logs/server_YYYYMMDD.log` | start_all.bat で起動した本体の画面出力（14日分。秘密は `***`） | コ |
| `logs/setup_<日時>.log` | setup の記録（10本） | コ |

### 4.3 T_N_E に抽出ロイド君が置くもの

設定 `tne_enabled`（既定オン）で、T_N_E のフォルダがあるときだけ。`<日付>` は**取得を始めた日**（夜の取得が0時をまたいでも1つ）。

| 場所 | 中身 | 確 |
|---|---|---|
| `T_N_E/抽出ロイド君out/Raw/<日付>原本/` | output/raw に入る原本・解析済み CSV の写し（再利用した原本も） | コ・台 |
| `T_N_E/抽出ロイド君out/Raw/<日付>加工/` | output/ に入る表（Excel など）の写し | コ・台 |
| `T_N_E/抽出ロイド君out/manifest/<開始日時>_<モード>.json` | T_N_E の中を指す取得記録（path は `抽出ロイド君out` からの相対）。仲良し君の collect はこれを先に読む | コ |
| `T_N_E/抽出ロイド君in/` | 「セット」（`python cli.py tne-setup`）で作る空のフォルダ | コ |

仲良し君は `抽出ロイド君out/Raw/<日付>原本・加工` の**前営業日と当日だけ**を日付フォルダとして読む（`[tne] read_raw`）。

## 5. erume（仲良し君と受け渡しをするもの）

12/13 の配布物のコードと README で確かめた（コ）。場所は erume のフォルダ（`<erume>`）から。

| ファイル・フォルダ | いつ・何が作る | 中身 |
|---|---|---|
| `T_N_E/erumein/`・`T_N_E/erumeout/` | 「セット」（`python scripts/tne_setup.py`・操作画面） | 空のフォルダ |
| `T_N_E/erumeout/<YYYY-MM-DD>/<variant>_<YYYYMMDD>.png` | 画像を取り込んだとき（scripts/import_images.py）。variant は yoso（朝の配信）・record（予想結果） | 取り込んだ画像の写し |
| `output/images/<variant>_<YYYYMMDD>.png` | 同上 | 配信に使う画像 |
| `output/manifest.json`・`output/image_history.json` | 同上 | 画像と登録先の対応表、過去の画像の指紋（前の日の画像の再送を止める） |
| `output/plan.json`・`output/registered.json` | 配信計画・配信登録できた日付（二重登録を止める） | — |
| `output/backup/` | 仲良し君の予想から書く前の元ブックの控え（新しい順に30個） | — |
| `logs/daily/<YYYY-MM-DD>_<morning\|result>.log` | 毎日の配信（scripts/daily.mjs）の出力。仲良し君の見守りモニターが終わりの 16KB を読む | — |
| `logs/result.json`・`logs/confirm_*.json`（`confirm_pending.json`・`confirm_answer.json`）・`logs/error_*.png`・`logs/dom/` | 実行結果・配信前の確認一覧と承認・失敗時の画面 | 仲良し君の `erume --mode register` は `--approval-dir` に erume の logs を渡す |
| `config/config.json`・`config/config.local.json`・`auth/state.json` | 設定・ログインのセッション（Git に入らない） | — |

erume が**読む**仲良し君のもの: `T_N_E/仲良し君out/提供画像/予想画像|結果画像/<予想日>.png`（探す順は input/images → T_N_E/erumein → T_N_E/仲良し君out）、`<仲良し君>/out/<予想日>/stop_next_day/predict.json`＋`_DONE`・`judge.json`＋`_JUDGED`・`status.json`（from_predictor.py。場所は `config.predictor.outDir`、既定 `../nakayoshikun/out`）。

## 6. Claude（このプロジェクトの作業）が作るもの

アプリではなく、作業のたびにプロジェクトの共有フォルダ（Claude のプロジェクトの Library）に置いているもの。

| 名前 | 中身 | 決まり |
|---|---|---|
| `release/<アプリ>_latest_<YYYYMMDD>[_<HHMM>].zip` | 配布物（`nakayoshikun`・`extractor-droid-no1`・`erume`）。そのときの main を `git archive` したもの | `<HHMM>` は作った時刻（日本時間）。同じ日に何度も作るので時刻を付ける。RELEASE_CHECKLIST の「名前に版を入れる（例 `nakayoshikun_0.2.0_YYYYMMDD.zip`）」とは合っていない（KI-10 と TODO TD-23） |
| `<機能名>/<画面の名前>.png`（例 `bulk-boxes/メイン画面_予想を出す・結果を出す.png`）・`screenshots/…` | PR ごとの画面の見本。フォルダ名は機能（PR の英語の短い名前）、ファイル名は日本語で何の画面か | 見本は実際の画面を撮ったもの |
| docs/ の資料 | この資料など | PROJECT_RULES どおり |

## 7. 確かめたこと・分かっていないこと

- 2.1〜2.8 の「実」は、全テストを流して作られたファイルを記録して確かめた（2026-12-17、Linux）。記録の中で、`tests/test_scout_ai.py::test_cli_scout_on_synth` がリポジトリそのものの `data/history/layouts.json` を書いていた（`--out` を一時フォルダにしても、レイアウトの記録はいつも仲良し君のフォルダの data/history に書くため）。data/ は Git に入らないので実害は小さいが、開発者の PC の記録が増える（KI-23）。
- Windows でしか作られないもの（`仲良し君.lnk`・タスク スケジューラ・logs/*.out.log）は Windows 実機で未確認。
- 抽出ロイド君の 12/14 以降のコードは見ていない。4章のうち取得一覧に書いていない所（resume・catalog・lineage・DB・logs）は 12/13 のコード。
- erume の 12/14 以降は見ていない。
- 抽出ロイド君の取得一覧 12/17 版で増えた EDINET・e-Stat・Hyperliquid のファイル（`抽出roid君1号_edinet_<日時>.xlsx` など）を仲良し君は予想には使わない。差分は [取得一覧の差分_2026-12-17.md](取得一覧の差分_2026-12-17.md)。
