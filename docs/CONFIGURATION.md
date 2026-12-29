# 設定説明書（CONFIGURATION）

基準: main `91c86e6`（PR #66 まで）。値は今のファイルの既定値（2026-12-13 に TOML を読んで取り出した）。各ファイルの中のコメントがいちばん詳しい説明なので、変える前にそちらも読む。

## 1. 決まり

- **数字はコードに書かず設定ファイルに置く**（設計書 15.2）。
- `config/<名前>.local.toml` があれば `config/<名前>.toml` の上に重ねて読む（この PC だけの設定。画面で保存するとここに書く。git に入らない＝.gitignore）。
- 対象の local: `collect`・`outputs`・`watch`・`autopilot`・`export`・`gui`・`marks`・`control`・`ai`・`predict_types`・`store`。
- 設定の書き方が壊れていないかは `health_check.bat`・`start_all.bat` が起動前に確かめる（必須の8本: sources・outputs・watch・control・gui・collect・setup・holidays.csv）。
- 秘密（Webhook の URL など）は `*.toml` に書かず、環境変数か `outputs.local.toml` に書く（[SECURITY.md](SECURITY.md)）。

## 2. ファイルの一覧

| ファイル | 中身 | 画面から変える所 | 主に読むコード |
|---|---|---|---|
| `config/sources.toml` | ★ 入力の契約（論理名・ファイル名パターン・必須/推奨・`settle_sec`・`[ignore]`・`summary_sheets`＝このシートだけの冊は中身なしとして飛ばす） | — | core/discover.py |
| `config/layouts/*.toml`（20本） | 入力ごとの列名の別名・値の検証 | — | core/layout.py |
| `config/source_info.toml` | 入力ごとの取得元・代用・重み・信用度の掛け率（判定には使わない。quote_today の keep_daybar=1.0・keep_jquote=0.19 は 2026-12-13 追加・未計測。pts_night の keep_board=0.9 は 2026-12-25 追加、4日分で計測） | — | core/readiness.py |
| `config/features.toml` | 入力側の閾値（照合ゲート・材料の時間帯・業種の上位数） | — | features/・core/gates.py |
| `config/material_keywords.toml` | 材料のキーワード辞書 | — | features/material.py |
| `strategies/stop_next_day.toml` | 条件①〜④・確度・到達率表・業種上限・補助スコア（rule_version v4） | — | strategies/stop_next_day/ |
| `strategies/hold_1week.toml`・`long_term.toml` | 点数表（v0-draft） | — | strategies/… |
| `config/outputs.toml` | 出力形式・ファイル名・列見出し・`min_confidence`・`[notify]` | — | writers/ |
| `config/collect.toml` | 抽出ロイド君の場所・時間窓・自動抽出・日付フォルダ `[folders]` | 設定 → 抽出ロイド君 | collect.py・extractor.py |
| `config/inputs.local.toml` | 予想に使うファイル名とシート名の指定（入力ごと。無ければ config/sources.toml のとおり） | 設定 → 使うファイル | core/inputspec.py・core/discover.py・collect.py |
| `config/watch.toml` | 自動読み込み | — | watch.py |
| `config/autopilot.toml` | 統合自動運転: 時間帯ごとの始め・締め切り `[slots.*]`、やり直しの回数と間隔 `[run]`、配信 `[deliver] mode`（forbid=禁止・既定／dryrun=計画まで・エルメに触れない／draft=下書きまで／approve=毎回承認のうえ登録／auto=条件付き完全自動。前の名前の off・register も読める）、条件付き完全自動の承認の記録 `[deliver.auto_approval]`、配信の目標 `deliver_target` と最終締切 `deliver_until`、肥しの場所 `[koyashi]`、受け渡しの記録を書くか `[link] enabled`（既定 true。false だと配信へ進まない）、運転の札 `[ticket] enabled`（既定 false）、肥しに入れる前の写し `[spool]`、始める前の点検 `[preflight]`（空き容量・時計・想定する版）、知らせの段階 `[notify] level`、画面も起動するか `[apps]` | — | autopilot.py |
| `config/control.toml` | トリガー・オプションボタン・銘柄数・画像・ファクトチェック・モニター・つながり・T_N_E `[tne]` | 設定の各タブ（`[tne]` は「保存先（T_N_E）」） | control.py・tne.py |
| `config/gui.toml` | メイン画面 | 表示メニュー・倍率 | gui/ |
| `config/export.toml` | 予想データのダウンロードの既定 | ダウンロードの窓 | export.py |
| `config/marks.toml` | オリジナルの的中記号 | 表示 → 的中記号の設定 | core/marks.py |
| `config/predict_types.toml` | 予想タイプ（短期1〜16・L1〜L11・G1〜G11）とオン／オフ | 表示 → 予想タイプの一覧 | ptypes/ |
| `config/ai.toml` | ローカルAI・scout の点数 | ツール → ローカルAIの設定 | ai/・scout.py |
| `config/store.toml` | SQLite 保存 | — | core/store.py |
| `config/setup.toml` | 自動実行の時刻・休場日・ショートカット・抽出ロイド君を探す場所 | — | tools/setup_env.py |
| `config/backtest_compose.toml` | バックテスト専用の組み合わせ表 | — | evaluate/backtest.py |
| `config/holidays.csv` | 休場日（calendar が作る。臨時休場は手で足してよい） | 保守「休場日カレンダー更新」 | core/calendar.py |
| `config/price_limit_table.csv` | 東証の制限値幅表 | — | core/price_limit.py |
| `config/stock_reference.csv` | 銘柄の参照表 | — | core/reference.py |
| `config/outputs.local.toml.example` | すぐ配信（erume＋Discord）の見本 | — | （コピーして使う） |
| `schemas/predict.schema.json` | predict.json の形 | — | writers/json.py |

## 3. よく変える項目と既定値

### config/watch.toml `[watch]`

| 項目 | 既定 | 意味 |
|---|---|---|
| enabled | true | ログオン時に自動読み込みを動かす（false にして setup.bat） |
| level | 2 | 1 分析／2 予想／3 erume に知らせる |
| interval_sec | 30 | 見る間隔（秒） |
| strategies | stop_next_day・hold_1week・long_term | 流すパターン |
| allow_missing | false | 足りなくても代用して予想するか |
| predict_until | "08:30" | 予想する締め |
| days_back | 0 | 今日より前を何日見るか |
| repredict | false | ファイルが変わったら予想し直すか |

### config/control.toml

| 節 | 主な項目（既定） |
|---|---|
| `[trigger]` | on_file=true・on_button=true・on_time=false・times=["08:00"]・time_collect=true・time_business_days_only=true・time_notify=false |
| `[options]` | force_predict・stop_analysis・cleanup・url_analyze・url_extract・extract_button・image_columns・image_export・factcheck（すべて true＝ボタンを出す） |
| `[force]` | notify=false |
| `[extract]` | mode=""・collect_after=true |
| `[urls]` | timeout_sec=8・workers=4 |
| `[cleanup]` | raw_keep_days=60・out_keep_days=0・errors_keep_days=30・store_keep_days=0（SQLite の古い日。0＝消さない、2026-12-13 追加）・temp_files=true・log_max_mb=5 |
| `[substitute]` | auto_files=true・auto_types=true・auto_keep=0.9・max_mb=50・skip=[quote_today, labels_daily, limit_master_night]（2026-12-14 追加。足りない入力を、取り込んだほかのファイルの中身から自動で探して代用する・代用で出せる予想タイプを調べる。設定 → オプション機能で切れる）。quote_today=true（2026-12-13 追加。当日の4本値が無いとき、途中までの JPX株価・JPX株価の日足・JPXクオートで代わりを作る。false で前の動き。設定 → オプション機能で切れる） |
| `[substitute]` | quote_today=true（2026-12-13 追加。当日の4本値が無いとき、途中までの JPX株価・JPX株価の日足・JPXクオートで代わりを作る。false で前の動き。設定 → オプション機能で切れる） |
| `[substitute]` | jax_missing=true（2026-12-23 追加。JAX の値幅表が無いとき、当日の終値と東証の値幅の決まりで計算して予想する。JAX の空売り規制が無くても、東証の分があれば続ける。false で前の動き＝--allow-missing のときだけ予想する。設定 → オプション機能で切れる） |
| `[target]` | mode="auto"・switch_at="15:30"（2026-12-14 追加。日付を指定しないときの予想する日。auto＝営業日の 15:30 より前は今日・後は翌営業日／today＝いつも今日（前の動き）／next＝いつも翌営業日。設定 → オプション機能） |
| `[count]` | up=10・down=10（0〜10） |
| `[image]` | predict_columns=[code,name,base]・judge_columns=[code,name,base,mark,return,remark]・split="both"・auto=false・width=1400・フォント指定（空＝既定） |
| `[tne]` | enabled=true・root=""（空＝デスクトップの T_N_E）・read_raw=true・read_in=true・save_types=true・save_images=true・auto_images=true（2026-12-13 追加。T_N_E があれば、[image] auto が false でも予想・答え合わせのたびに翌日ストップの画像を書いて T_N_E に置く。設定 → 保存先（T_N_E）で切れる）・auto_setup=true（2026-12-13 追加。T_N_E があれば足りない 仲良し君in・仲良し君out などを起動中1回だけ自動で作る。T_N_E そのものは作らない） |
| `[image_style]` | 既定は空（＝仕様どおり）。head・date・direction・body ごとに `_font`・`_size`・`_bg`・`_fg`、`direction_bg_up`・`direction_bg_down`（画面の「画像の文字と色」で変えたものだけ control.local.toml に入る） |
| `[factcheck]` | auto=true・gate=false・cross_check=true |
| `[monitor]` | enabled=true・events_max_kb=1024 |
| `[appmonitor]` | 3アプリの見守りモニター（2026-12-14 追加）: enabled=true（false ならメニューから開けない・monitor.bat も開かない。--demo だけは開ける）・open_on_start=false（メイン画面と一緒に開く）・fps=8（4〜15）・poll_sec=2（1〜30）・topmost=false・demo=false・stall_sec=180（30〜3600）・error_hold_sec=600（30〜86400）・extractor_port=0（0＝抽出ロイド君の run/server.json から、無ければ 5000）。窓の下の段で変えると control.local.toml に入る |
| `[links]` | enabled=true・interval_sec=30・erume_dir=""・extractor_dir=""（入れたフォルダがアプリ本体でなければ、近くの本体を自動で使う。設定ファイルは書き換えない。2026-12-28。erume_dir が空なら、仲良し君・抽出ロイド君・T_N_E の隣から scripts/deliver.mjs か scripts/import_images.py のあるフォルダを erume として自動で探す。T_N_E があれば erume が見つからなくても out＝T_N_E/仲良し君out で「使う」になる。2026-12-13） |
| `[trio]` | 3アプリを一緒に起動（2026-12-15 追加。stoppred/trio.py・「設定 → 一緒に起動」）: enabled=true・extractor=true・nakayoshi=true（抽出ロイド君・erume が起動したらメイン画面も開く）・erume=true・follow=true（自動読み込みが動いている間、抽出ロイド君・erume の起動を見て残りを起動）・check_sec=10（5〜300）・open_browser=true・wait_sec=120（30〜900）・stop_together=true（stop_all.bat で一緒に起動したものも止める）・erume_port=5152。フォルダは `[links]` と同じ決め方 |
| `[tne]` | enabled=true（T_N_E のフォルダがあるときだけ使う。false なら読みも書きもしない）・root=""（空＝デスクトップの T_N_E。環境変数 STOPPRED_TNE_ROOT が次の候補）・read_raw=true・read_in=true・save_types=true・save_images=true |
| `[link]` | ticket=true（統合運転の札 T_N_E/連携/運転の札.json がある間は予約を見送る。false なら札を見ない）・lock=true（同じ予想日と同じパターンを1度に1つだけにする） |
| `[link]`（過去の日足） | handoff=false（足りない過去の日足を肥しの受け渡しファイルから補う）・handoff_file=""（空なら T_N_E/貯めて溜めて肥しout/tamete_handoff.sqlite） |
| `[backup]` | enabled=true（毎日の答え合わせの最後に控えを取る）・keep=10（世代）・folder=""（空なら backups/） |

### config/outputs.toml

| 節 | 主な項目（既定） |
|---|---|
| `[predict]` | formats=[json,xlsx,log,image,status]・done_on_few_candidates=true・min_confidence=0 |
| `[judge]` | formats=[json,xlsx,log,factcheck,image,status] |
| `[files]` | predict.json・predict.xlsx・judge.json・judge.xlsx・run.log・status.json・_DONE・_JUDGED |
| `[json]` | schema=schemas/predict.schema.json・schema_version="1.0"・timezone="+09:00" |
| `[columns]`・`[judge_columns]`・`[labels]` | Excel の列見出し（順位・コード・銘柄名…）・S高/S安 |
| `[notify]` | enabled=false・kinds=[predict]・strategies=[]・on_fail=false・once=true・top=10・timeout_sec=15・`[[notify.targets]]`（type・url_env・command など） |

### config/collect.toml

| 項目 | 既定 | 意味 |
|---|---|---|
| extractor_out | "../extractor-droid-no1/output" | 抽出ロイド君の output（環境変数 STOPPRED_EXTRACTOR_OUT・`--extractor-out` が優先） |
| use_extractor | true | 抽出ロイド君を使うか |
| `[predict]` from / until / require_modes | 15:30 / 08:30 / [batch_stop_pre] | 予想用に使う取得の時間窓 |
| `[judge]` from / require_modes / logicals | 15:30 / [batch_stop] / [quote_today, labels_daily] | 答え合わせ用 |
| `[limit_master]` night_from / night_until | 16:30 / 16:00 | ナイトを値幅表に固定する時間 |
| `[auto_extract]` enabled ほか | false・command=[{python}, cli.py, run, --mode, {mode}]・timeout_min=240・reserve_min=10（朝の待ちの最後に、取らせる時間として残す分数） | 足りない分の自動抽出 |
| `[gapfill]` enabled / wait_running / wait_max_min | true / true / 30 | 自動抽出で取りに行くとき、足りないデータだけにする（一括を丸ごと流さない）。抽出ロイド君が取得中なら終わるまで待つ（最大30分）。自動抽出が切・抽出ロイド君の本体が無いときは取りに行かず、何を取ればよいかだけを collect の表示と data/raw/<予想日>/.gapfill.json に残す。画面は 設定 → 抽出ロイド君、`extractor gap-on` / `gap-off` |
| `[gapfill.parts]`・`[gapfill.judge_parts]` | 論理名 → "<一括>:<取得>"（例 pts_night = "batch_stop_pre:jpts"） | 足りない入力ごとに、抽出ロイド君のどの一括のどの取得で取れるか。表に無い入力は [auto_extract.modes] の一括を丸ごと |
| `[release_times]` enabled / timeout_sec | true / 180 | 答え合わせに☆があるとき、その銘柄だけ抽出ロイド君に1分足を取らせ、解除時刻を備考に入れる。取りに行くのは当日 16:00 より後・約1か月以内。抽出ロイド君を待つのは最大 timeout_sec 秒。画面は 設定 → 抽出ロイド君、`extractor release-on` / `release-off` |
| `[koyashi]` mode / connect_sec / transfer_sec | files / 5 / 300 | 抽出ロイド君のファイルの受け取り方。files＝今までどおり、auto＝肥しの窓口から（使えない・足りないときは files）、koyashi＝肥しだけ。最初の返事を待つ秒数・まとめて受け取るときに待つ秒数。画面は 設定 → 抽出ロイド君、`extractor koyashi-auto` / `koyashi-only` / `koyashi-off`。窓口の住所と鍵はここに書かず、肥しが置く `%LOCALAPPDATA%\tamete\mado.json` を読む（場所は環境変数 `TAMETE_MADO_FILE` で変えられる） |
| `[folders]` enabled | true | 抽出ロイド君のフォルダの中の日付フォルダからも読む（前営業日 D と当日 T だけ） |
| `[folders]` dirs | ["data", "output"] | 抽出ロイド君のフォルダ（[auto_extract].app_dir、空なら output の1つ上）の中で見るフォルダ |
| `[folders]` max_depth | 4 | 日付フォルダを探す深さ（output/raw/2026/12/13 は4段） |
| `[folders]` daycheck | true | 予想の前に前日/当日のファイルを確かめて足りないファイル名を出す（止めない） |

### config/inputs.local.toml（この PC だけ。画面の「使うファイル」か `python -m stoppred inputs set` が書く）

```toml
[quote_today]                                  # 入力の名前（config/sources.toml と同じ）
files = ["抽出roid君1号_jpxquote_*.xlsx"]       # 使うファイル名。毎日変わる日付・時刻は *。先に書いたものを優先
sheet = "JPX株価_日足"                          # シート名（* と、相場日になる YYYY-MM-DD・YYYYMMDD・MMDD が使える）。空ならいつものシート
only = false                                   # true なら、無いときにいつものファイルで代わりをしない
```

- 指定が無い入力は今までどおり。書き方がまちがっているときは、黙って外さず、エラーにする。
- 指定したファイルにも、時間の決まり（前営業日 15:30〜予想日 8:30）と日付の確認は同じように効く。別の日のデータは予想に使わない。

### config/setup.toml

| 節 | 既定 |
|---|---|
| `[schedule]` | enabled=true・predict="06:00"・judge="19:00"・calibrate="09:00"・wake_to_run=true・start_when_available=true |
| `[calendar]` | years_ahead=1・source="auto" |
| `[gui]` | desktop_shortcut=true・open_after_setup=true |
| `[extractor]` | names（extractor-droid-no1 など）・search（.. ・~・Desktop・Documents・Downloads・OneDrive …） |

### config/gui.toml

image_dirs=[]・allow_missing=true・show_stats=true・tab_detach=true・remember_layout=true・drop_enabled=true・drop_store=false・zoom=100・live_button=true（右に「実行中ログ」の切り替えボタンを出す。表示メニューで変えると gui.local.toml）・scrollbar=true（画面に収まらないときだけ右に縦スクロールバーを出す。表示メニューで変えると gui.local.toml）

画面から変えると config/gui.local.toml にだけ入るもの（一括ボックス、2026-12-15）: `bulk_kind`（予想の種類。stop_next_day・all・type:<id>）・`bulk_predict_steps`／`bulk_result_steps`（チェックした工程 extract・collect・run・image・erume。無ければ extract 以外）・`bulk_result_image`（both/separate/up/down）・`bulk_erume_mode`（register/draft/check。既定 register）・`bulk_predict_time`／`bulk_result_time`（「erumeの設定どおり」・「すぐ」・「前回と同じ」・HH:MM）・`bulk_erume_test`（erume のテスト用のタグに送る。既定 false。2026-12-20）

erume 自身の配信設定（朝／結果の配信の時刻 sendTime・管理用タイトル nameFormat・配信先のタグ）は仲良し君の設定ファイルには持たない。「設定 → erume の配信」や `erume-settings set` が erume の scripts/setup.py に頼み、erume の config/config.json（broadcast.deliveries）と config/tags.json に書く（erume の config/config.local.json に broadcast があれば、そちらが優先されると画面に出す）

### config/store.toml `[store]`

enabled=true・path="data/store/nakayoshi.sqlite"・raw_files=true・tables=true・compress_level=6

### config/export.toml

formats=[xlsx]・items=[prediction, overview, features]・dest=""（＝out/<日付>/<パターン>/export/）・open_after=true

### config/ai.toml

| 節 | 既定 |
|---|---|
| `[ai]` | enabled=false・provider="ollama"・endpoint=""（既定の接続先）・model=""・timeout_sec=120・max_items=10・temperature=0.2・keep_alive="0"・num_thread=0・num_ctx=4096 |
| `[scout]` | top_n=15・min_score=3.0・exclude_predicted=true・low_priority=true |
| `[scout.weights]` | material=3.0・touched_stop=2.5・pts_r=4.0（pts_r_min=0.15）・close_near_extreme=1.5・day_change=1.0・short_squeeze=1.5・sector_strength=1.0・value_min_yen=50,000,000 ほか |

### config/features.toml

`[gates]` date_match_min=0.5・price_match_tolerance=0.5・known_code_min=0.9（config/layouts の `unknown_codes_ok` に書いた数までは、率が下回っても止めずに注意だけ出す。short_sale_jpx と limit_hits が 2、ほかは 0）・double_band_ratio=2.0 ほか ／ `[price]` pts_price_field="close" ／ `[material]` window_start="15:00"・window_end="08:00"・coverage_min=0.5 ／ `[sector]` top_n=3 ／ `[supply]` lending_keywords ／ `[backtest]` r_bands

## 4. 予想の閾値（strategies/stop_next_day.toml）

[SPECIFICATION.md](SPECIFICATION.md) 2章の表のとおり。変えたら `rule_version` を上げる。較正（calibrate）は更新案を `out/calibrate_*.toml` に出すだけで、このファイルは書き換えない。
