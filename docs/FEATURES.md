# 機能一覧（FEATURES）

基準: main `91c86e6`（2026-12-13、PR #66 まで。#62・#64 を含む）。コードと設定を読んで確かめたものだけを載せる。

状態の意味:
- **実装済み**: コードがあり、既定の設定で動く。
- **実装済み・既定オフ**: コードはあるが、設定でオンにするまで動かない。
- **一部実装**: 骨組み・一部の条件だけがある、または閾値が検証前の仮置き。
- **未実装**: 定義（一覧の行・設定の枠）だけがあり、計算は無い。
- **未マージ**: PR はあるが main に入っていない（この一覧の外。[PROJECT_STATUS.md](PROJECT_STATUS.md)）。

「動作確認」の列は、今回この作業環境（Linux）で実際に動かしたかどうか（[TEST_REPORT.md](TEST_REPORT.md) の番号）。2026-12-13 の調査では Windows では何も確かめていない。2026-12-22〜23 に利用者の PC で確かめた分は TEST_REPORT 11章 G にまとめた。

## 1. 予想（コア）

| 機能 | 状態 | 入口 | 主なコード | 動作確認 |
|---|---|---|---|---|
| 予想する日を自動で決める（15:30 より後は翌営業日。いつも今日・いつも翌営業日にも切り替え） | 実装済み（2026-12-14、設定で切り替え） | メイン画面の日付・「今日」・時刻トリガー・設定 → オプション機能（control.toml `[target]`） | control.py・gui/state.py | 自動テスト（test_gui・test_triggers_options）。Windows 実機の画面は未確認 |
| 翌日ストップ高10・ストップ安10の予想（条件①〜④・確度・到達率・業種上限・理由文） | 実装済み（rule_version v4） | `predict --strategy stop_next_day`・メイン画面「② 予想する」 | strategies/stop_next_day/ | R-07・R-08 |
| 1週間保有の予想（D の始値で買い5営業日目の終値で決済） | 一部実装（閾値 v0-draft） | `predict --strategy hold_1week` | strategies/hold_1week/ | 自動テストのみ |
| 長期目線の予想（60営業日、点数表） | 一部実装（閾値 v0-draft。JPX株価 JSON が全銘柄分無い日は直近12日の分を使い、それも無ければ候補0） | `predict --strategy long_term` | strategies/long_term/ | 自動テストのみ |
| 予想する銘柄数（上昇・下落それぞれ 0〜10） | 実装済み | 設定 → 銘柄数（control.toml `[count]`） | control.py・writers | 自動テストのみ |
| 足りなくても代用して予想（`--allow-missing`、信用度つき） | 実装済み | チェック「足りなくても代用して予想する」 | loaders/substitute.py・core/readiness.py | R-08 |
| データの集まり具合（レベル0〜5）と信用度% | 実装済み | `readiness`・画面の「データの集まり具合」 | core/readiness.py・config/source_info.toml | R-06 |
| 予想提供の許可（信用度が基準未満なら `_DONE` を置かない） | 実装済み（既定 0＝見ない） | outputs.toml `[predict] min_confidence` | writers/status.py | 自動テストのみ |
| 強制的に予想を出す（`--force`） | 実装済み | オプション「強制的に予想を出す」 | __main__.py | D-01（壊れた入力での続行） |
| 照合ゲート（別営業日・2倍値幅帯・コード破損など E01〜E21） | 実装済み | predict の中で自動 | core/gates.py・core/layout.py | R-07（E10 で停止を確認） |
| 補助スコア（新A 業種・新C 取組比率・新D 貸株・新E 前日S高） | 実装済み・既定オフ（加点幅すべて 0） | strategies/stop_next_day.toml `[scorers]` | plugins/ | 自動テストのみ |
| 予想タイプ一覧（短期1〜16・長期L1〜L11を毎回流して SQLite に残す、G1〜G11 はデータが増えたら） | 一部実装（タイプごとの状態は config/predict_types.toml の `status` 列。「稼働」「部品あり」「未着手」などが混在） | `types list/run/judge/stats/data`・ツール → 予想タイプ | ptypes/ | R-15（list のみ） |
| 足りない過去の日足を肥しの受け渡しファイルから補う | 実装済み（既定オフ） | control.toml `[link] handoff`・`handoff` | handoff.py | 自動テスト（test_handoff）。本物のファイルは未確認 |
| 新しい銘柄を探す（scout、予想とは別の参考一覧） | 実装済み | `scout`・保守「新しい銘柄を探す」 | scout.py | R-16 |
| ローカルAIの解説（Ollama / LM Studio） | 実装済み・既定オフ | ツール → ローカルAIの設定・`ai` | ai/ | R-21（オフ表示のみ。AI 接続は NOT TESTED） |

## 2. 答え合わせ・検証

| 機能 | 状態 | 入口 | 主なコード | 動作確認 |
|---|---|---|---|---|
| 答え合わせ（◎☆〇×・騰落率・100株損益、4本値も judge.json に） | 実装済み | `judge`・「④ 答え合わせ」 | evaluate/judge.py | R-09 |
| 予想の前の版と証拠（出し直しても前の版が残る・使った入力の SHA-256） | 実装済み | `predict` のたびに自動 | core/versions.py | 自動テスト（test_versions_metrics） |
| 9つの評価指標（騰落率の向きの方向的中率・ストップ到達率・終値ストップ率・見逃し率・平均騰落率・件数） | 実装済み（judge.json の metrics。画面の主な表示は今までの方向的中率のまま） | `judge` のたびに自動 | evaluate/metrics.py | 自動テスト（test_versions_metrics） |
| オリジナルの的中記号（記号と式をユーザーが決める） | 実装済み | 表示 → 的中記号の設定 | core/marks.py・gui/marks_dialog.py | 自動テスト・C-10（設定の窓が開く）・F-02（式の守り） |
| 結果配信のファクトチェック（記号・騰落率・集計・4本値） | 実装済み（gate は既定オフ） | `factcheck`・答え合わせのたびに自動 | factcheck.py・writers/factcheck.py | R-11 |
| バックテスト | 実装済み | `backtest --from --to` | evaluate/backtest.py | C-11（画面から実行。2026-12-23 に KI-32 を直した） |
| 較正（到達率表の更新案。設定は書き換えない） | 実装済み | `calibrate`・保守「較正」 | evaluate/calibrate.py | C-12（画面から実行。記録1日分） |
| 期間別の成績（1週間・1カ月・1年）とカレンダー HTML | 実装済み | 表示メニュー・`calendar-html` | gui/stats.py・gui/calendar_page.py | R-17（HTML 生成） |

## 3. 入力データ

| 機能 | 状態 | 入口 | 主なコード | 動作確認 |
|---|---|---|---|---|
| 抽出ロイド君の取得記録から日付フォルダを作る（collect） | 実装済み | `collect`・「① 予想用のデータを取り込む」 | collect.py | R-23（抽出ロイド君が無いときの表示のみ） |
| 抽出ロイド君の data・output の日付フォルダからも読む（前営業日 D と当日 T だけ。T は 8:30 までの保存だけ） | 実装済み | 「① 予想用のデータを取り込む」・`collect`（collect.toml `[folders]`） | core/dayfolders.py・collect.py | 自動テストのみ（抽出ロイド君の実物が無い） |
| 予想に使うファイル名とシート名を入力ごとに指定し、指定したファイルを抽出ロイド君から持ってくる（無ければ、頼んだときだけ取らせる） | 実装済み（2026-12-29） | 設定 → 使うファイル・`inputs`・`collect` | core/inputspec.py・collect.py・gui/inputs_tab.py（inputs.local.toml） | 自動テスト（test_inputspec 10件）。Windows 実機は未確認 |
| 予想の前の前日/当日確認（足りないデータのファイル名を出す。予想は止めない） | 実装済み | `daycheck`・predict の前に自動（標準エラー） | core/dayfolders.py | R-31 |
| T_N_E から取りに行く（抽出ロイド君out/manifest・抽出ロイド君out/Raw/<日付>原本・加工・仲良し君in） | 実装済み（T_N_E のフォルダがあるときだけ） | 自動（control.toml `[tne]` read_raw・read_in） | tne.py・collect.py・core/dayfolders.py | 自動テストのみ |
| 抽出ロイド君を PC から探す・使う／使わない・足りない分の自動抽出 | 実装済み（自動抽出は既定オフ） | 設定 → 抽出ロイド君・`extractor` | extractor.py | R-22（show のみ） |
| 予想に足りないデータだけを抽出ロイド君に取らせる（足りない入力ごとに、一括のうちその取得だけ。取得中なら終わるのを待つ。朝の予想では、待つ・取らせるの合計は --wait-min まで。jpxquote は抽出ロイド君の「続きから」） | 実装済み（2026-12-20、[gapfill] は既定で入。取りに行くのは自動抽出が入のときだけ。切のときは何を取ればよいかだけ記録） | 設定 → 抽出ロイド君・`extractor gap-on` / `gap-off`・collect.toml `[gapfill]` | gapfill.py・tools/extract_only.py・collect.py | 自動テスト（test_gapfill 15件・test_wait_limit 6件）・本物の抽出ロイド君（rxo-1-2-3/extractor-droid-no1 `efe8d04` の写し）で選んだ取得だけ流れることを確認。取得そのもの（通信）・Windows 実機・設定の画面は未確認 |
| 抽出ロイド君のファイルを「貯めて溜めて肥し」の窓口から受け取る（同じ名前・同じ中身。使えない・足りないときはファイルから集め直す） | 実装済み（2026-12-26、既定は切＝ファイルだけ） | 設定 → 抽出ロイド君の「受け取り方」・`extractor koyashi-auto` / `koyashi-only` / `koyashi-off` / `koyashi-check`・collect.toml `[koyashi]` | koyashi.py・collect.py | 自動テスト（test_koyashi 26件）・本物の肥しのサーバー（Linux）とつないで同じファイル・同じ予想になることを確認。Windows 実機・本物のデータは未確認 |
| 抽出ロイド君が TradingView でまとめて取った当日の4本値を読む（同じ日の JPX株価 JSON と1つの表にする。両方にある銘柄は JPX の値） | 実装済み（2026-12-31） | 自動（tvquote_日本株_<日付>.csv があるとき） | loaders/quote_today.py・config/sources.toml（join） | 自動テスト（test_tvquote）。本物を混ぜた1日の運転と Windows 実機は未確認 |
| 当日の4本値が無いとき別のデータで代わりを作る（途中までの JPX株価 → JPX株価の日足 → JPXクオート。--allow-missing のときは JAX・PTS も） | 実装済み（設定で切れる） | 自動（control.toml `[substitute]`）・設定 → オプション機能 | loaders/substitute.py | 自動テストのみ（test_quote_substitute） |
| JAX の値幅表が無い日に、東証の値幅の決まりで翌営業日の上限・下限を計算して予想する（値幅の拡大・分割などの除外つき。JAX の空売り規制が無いときは東証の分で続ける） | 実装済み（設定で切れる） | 自動（control.toml `[substitute] jax_missing`）・設定 → オプション機能 | loaders/limit_calc.py | 自動テスト（test_limit_calc。JAX がある過去9日との突き合わせを含む）。JAX が本当に無い日の通しは未確認 |
| 入力が何日のデータかを日付入りのデータと比べ、1日古いファイルで予想しない。夜間PTSが出る前の晩は 相場情報_夜 で代用する | 実装済み（照合は常に動く。夜間PTSの代用は設定で切れる） | 自動（`[substitute] auto_files`） | loaders/day_ref.py | 自動テスト（test_day_ref）と 12/16〜12/24 の実データ7日分。Windows 実機は未確認 |
| 予想に使うデータが古い・無いとき、予想に「データの注意」として書く（predict.xlsx の「説明」・警告の先頭・メイン画面・通知） | 実装済み | 自動 | core/freshness.py | 自動テスト（test_freshness）と 12/24 の実データ。Windows 実機は未確認 |
| 備考（material・画像の備考）に適時開示の表題を入れる。同じ銘柄は上昇・下落をまたいで1回だけにする | 実装済み | 自動 | features/news.py・strategies/base.py・strategies/stop_next_day/rank.py・imaging.py | 自動テスト（test_erume_contract）・erume の画像作りに通した（TEST-ERUMENOTE） |
| 答え合わせで☆の銘柄だけ1分足を抽出ロイド君に取らせ、解除された時刻を備考（judge.json の material・画像）の前に入れる | 実装済み（本物の Yahoo で確認。Windows では未確認） | 入（[release_times]。設定 → 抽出ロイド君、`extractor release-off` で切） | release_times.py・evaluate/judge.py・imaging.py | 自動テスト（test_release_times）・手元のサーバーを Yahoo の代わりにして抽出ロイド君ごと通した（TEST-RELEASE） |
| 足りない・読めない入力を、取り込んだほかのファイルの中身（見出し・シート名）から自動で探して代用し、何を何で代用したかを記録する（out/substitute/代用の記録.csv ほか）。代用したデータで出せた予想タイプ・新しい予想タイプの候補も記録 | 実装済み（設定で切れる） | 自動（control.toml `[substitute] auto_files`・`auto_types`）・設定 → オプション機能 | core/autosub.py・loaders/__init__.py・ptypes/runner.py | 自動テストのみ（test_autosub） |
| どんな書き方の日付フォルダも読む（全角・和暦・12月12日など） | 実装済み | 自動 | core/datefmt.py | 自動テストのみ |
| 置くだけで「書き終わったら読む」（合図のファイルなし） | 実装済み | 自動（sources.toml `settle_sec`） | core/ready.py | 自動テストのみ |
| zip のまま置いて読む（入れ子3段・日本語名） | 実装済み | 自動 | core/unzip.py | 自動テストのみ |
| メイン画面の左下にファイルをドラッグ＆ドロップ | 実装済み（tkinterdnd2 が無ければクリックで選ぶ） | 画面左下 | gui/dropzone.py・core/intake.py | 自動テストのみ |
| 入力ファイルの検査（check-layout。JPX株価_<コード>.json は日付ごとの表にまとめて調べる） | 実装済み | `check-layout`・保守「入力の検査」 | core/check_layout.py | R-19・TEST-EXTRACT-RUN |
| 悪いファイルの診断と、別の AI に貼る修復プロンプト | 実装済み | `diagnose`・予想が止まったとき自動 | core/diagnose.py | R-18 |
| 壊れた・読めない入力があっても、推奨のデータなら使わずに予想を続ける（必須ならファイル名・対処・修復プロンプトを出して止まる。`--allow-missing` なら代用） | 実装済み（2026-12-23） | 自動 | loaders/__init__.py・contracts.py（UnreadableFileError） | D-01 |
| 取得できなかった URL の一括解析・一括抽出 | 実装済み | `urls`・オプションボタン | urls.py | NOT TESTED |
| 読み込んだデータを SQLite にしまう・戻す | 実装済み | 予想のたびに自動・`store import/stats/restore` | core/store.py | R-14（stats） |
| 休場日カレンダーの自動作成（内閣府 CSV か祝日法の計算） | 実装済み | `calendar`・毎朝の自動実行 | core/jp_calendar.py | R-12（計算で照合） |

## 4. 出力・配信

| 機能 | 状態 | 入口 | 主なコード | 動作確認 |
|---|---|---|---|---|
| predict.json / predict.xlsx（7シート）/ run.log / status.json / _DONE | 実装済み | predict | writers/ | R-08 |
| 提供スペースの画像（PNG。まとめて／別々／片方） | 実装済み（予想のたびの自動書き出しは既定オフ。ただし T_N_E があれば翌日ストップの画像だけは毎回書いて T_N_E に置く＝`[tne] auto_images`、2026-12-13） | 結果「画像を書き出す」・`image` | imaging.py | R-10 |
| 画像の列を選ぶ・画像の文字と色 | 実装済み | 設定 → 画像の列 / 画像の文字と色 | control.py・imaging.py | 自動テストのみ |
| 提供スペースのシート編集（文字・行・列、選んだ範囲を画像に） | 実装済み（手直しは image_edits.json に別保存） | 画面のタブ「提供スペース」 | sheet.py | C-07（書き換え・行の追加・削除・元に戻す） |
| 予想データのダウンロード（項目別・一括、Excel/CSV） | 実装済み | 「予想データのダウンロード…」・`export` | export.py | R-10 |
| 予想が出たらすぐ配信（Discord・Slack・Webhook・コマンド） | 実装済み・既定オフ | outputs.toml `[notify]` | writers/notify.py | B-04（手元の受け口への Webhook）。Discord・Slack の本物へは NOT TESTED |
| 状況モニター（out/monitor/ に状態と出来事） | 実装済み | 自動 | monitor.py | 自動テストのみ |
| T_N_E に置く（仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/・提供画像/予想画像・結果画像/<予想日>.png と <予想日>_<HHMM>.png） | 実装済み（T_N_E のフォルダがあるときだけ。同じドライブならハードリンク。結果画像の <予想日>.png は erume の9列。PR #68） | 予想タイプ・画像を書いたとき自動（`[tne]` save_types・save_images） | tne.py・imaging.py・ptypes/runner.py | R-32・R-33 |
| T_N_E のフォルダを作る（セット）・場所を見る | 実装済み（作るのは押したときだけ。既存は消さない・上書きしない） | 設定 → 保存先（T_N_E）・`tne setup` / `tne` | tne.py・gui/settings.py | R-29・R-30 |
| 抽出ロイド君（in）・erume（out）とのつながり表示 | 実装済み | 画面上の帯・`links` | links.py | R-20 |

## 5. 自動化・運用

| 機能 | 状態 | 入口 | 主なコード | 動作確認 |
|---|---|---|---|---|
| 予想・答え合わせを1度に1つだけにする・統合運転の日は予約を見送る | 実装済み（どちらも既定オン。札が無い PC では今までどおり） | 自動・`ticket` | core/runlock.py・core/runticket.py | 自動テスト（test_run_once）。Windows 実機は未確認 |
| 記録と設定の自動の控え（1日1回・10 世代・戻して確かめる） | 実装済み（既定オン） | 毎日の答え合わせの最後・`backup` | backup.py | 自動テスト（test_backup）。Windows 実機は未確認 |
| 自動読み込み（watch、level 1 分析 / 2 予想 / 3 erume） | 実装済み（level 2 が既定） | `watch`・ログオン時のタスク | watch.py | R-02・R-24（--once）・B-03（置いたファイル → 予想3パターン → 通知） |
| 予想のトリガー（ファイル・ボタン・時刻） | 実装済み（時刻は既定オフ） | 設定 → トリガー | control.py・watch.py | 自動テストのみ |
| 分析の中断・いらないデータの削除（SQLite の古い日も。`store_keep_days`、既定は消さない） | 実装済み | オプションボタン・`stop`・`cleanup` | control.py・cleanup.py・core/store.py | R-17（cleanup の一覧のみ）・U-05（SQLite の整理）・C-09（画面から削除・処理の中止） |
| 毎日の自動実行（平日 6:00 予想・19:00 答え合わせ・土曜 9:00 較正） | 実装済み | setup が登録・scripts/ | tools/setup_env.py・scripts/ | G-07（Windows 実機: 答え合わせのタスク 結果 0・朝 6:00 の予想が起動。Linux では BLOCKED） |
| 一括セットアップ（setup.bat） | 実装済み | setup.bat / setup.sh | tools/setup_env.py | R-25（Linux・--no-schedule）・G-06（Windows 実機） |
| 一括起動・一括終了・稼働チェック（画面はどこから開いても1つだけ・stop_all で閉じる） | 実装済み | start_all / stop_all / health_check.bat | tools/launcher.py・gui/app.py | R-01〜R-05・R-27・U-04・C-01〜C-04（Linux）・G-06（Windows 実機） |
| デスクトップの「仲良し君」ショートカット | 実装済み（Windows だけ） | setup・ツールメニュー | tools/setup_env.py | BLOCKED |
| 運用チェック（doctor） | 実装済み | `doctor`・保守「運用チェック」 | tools/doctor.py | R-13 |
| エラーコードの一覧（終了コード・E01〜E21・D-・B-） | 実装済み | `codes`・タブ「エラーコード」 | errorcodes.py | R-13 |

## 6. メイン画面

| 機能 | 状態 | 主なコード | 動作確認 |
|---|---|---|---|
| メイン画面（日付・カード・操作ボタン・下の欄のタブ） | 実装済み | gui/app.py・gui/state.py | R-02（起動と終了）・自動テスト（xvfb） |
| 操作の一括ボックス「予想を出す」（予想の種類を選ぶ → 抽出 → 取り込み → 予想 → 予想の画像 → erume で配信予約）・「結果を出す」（抽出 → 取り込み → 答え合わせ → 結果画像の種類を選んで作る → erume で配信予約）。工程はチェックで選び、失敗したらその先を流さない。前のボタンはメニューへ | 実装済み（2026-12-15） | gui/app.py（_ops・run_bulk）・gui/state.py（predict_kinds・build_bulk）・erume_deliver.py（`erume`） | 自動テスト（test_bulk_boxes 12件）・合成データで予想→画像→偽の erume と答え合わせ→結果画像→偽の erume を流して確認。本物の erume への配信予約・Windows 実機は未確認 |
| erume の配信設定を仲良し君から変える（仲良し君から頼むときの予約のしかた・時刻・テスト用のタグに送る、erume の朝／結果の配信の時刻・管理用タイトル・配信先のタグを選ぶ） | 実装済み（2026-12-20） | 設定 → erume の配信・`erume-settings show/set`・`erume --test` | erume_deliver.py（read_settings・apply_settings・make_bundle）・gui/settings.py（_tab_erume）・gui/state.py（bulk_erume_test） | 自動テスト（test_erume_settings 11件）・本物の erume（rxo-1-2-3/erume `61730a1` の写し）で読む・保存・.bak・erume の Node 側が読む値を確認。エルメへの実際の配信・Windows 実機は未確認 |
| カーソルの説明（ツールチップ） | 実装済み | gui/state.py の HELP | 自動テスト |
| 下の欄の大きさ・タブの切り離し・配置を次回も | 実装済み | gui/dock.py | 自動テスト |
| 表示倍率（50〜200%） | 実装済み | gui/zoom.py | 自動テスト（Tk 8.6・9.0 とも PASS。2026-12-13 に KI-02 を直した。U-06） |
| 実行中ログの画面（時刻つきの日本語。logs/実行中ログ.log、1 MB×3） | 実装済み | gui/livelog.py（右の縦のボタン・F9・表示メニュー。gui.toml `live_button`） | R-34（ログに書かれたこと）・自動テスト |
| 画面に収まらないときの縦スクロールバー | 実装済み | gui/vscroll.py（gui.toml `scrollbar`、表示メニュー） | 自動テスト（xvfb、test_gui の test_main_window_vertical_scrollbar）。Windows 実機は未確認 |
| 設定ウィンドウ（「使うファイル」「一緒に起動」「保存先（T_N_E）」を含む） | 実装済み | gui/settings.py | 自動テスト |
| 3アプリの見守りモニター（抽出ロイド君・仲良し君・erume をロボットのアニメで見る。進み具合・残り時間・エラーの吹き出し・各アプリの今の設定・デモ） | 実装済み（2026-12-14） | appwatch.py・gui/monitor_window.py（表示メニュー・monitor.bat・`appmonitor`。control.toml `[appmonitor]`） | 自動テスト（test_appmonitor 20件）・本物の抽出ロイド君（release 20261213_2100 を Linux で起動）と erume の daily.mjs のログで確認（TEST-MON）。Windows 実機は未確認 |
| 統合自動運転（抽出ロイド君 → 肥し → 仲良し君 → erume を、寄り前と大引け後の2回、順番と条件を守って流す。運転モード11種・配信モード5段階・続きから・やり直し・緊急停止・計画の表示・配信したか不明のときの人の判断・送信の確認） | 実装済み（2026-12-27）。配信は既定で禁止。外への通知・前場／後場／夜間の運転は未実装 | autopilot.py（autopilot.bat・`autopilot`。config/autopilot.toml） | 自動テスト（test_autopilot）・4ツールの実コードを見本データで通した（TEST-C200）。Windows 実機・本物の取得・本物の配信は未確認（TD-30） |
| 4ツールの受け渡しの記録（`tool-link/1`。どのツールのどの版が何を作り、どこまで進んだかを同じ形で残す。作り直したら前の版も残す） | 実装済み（2026-12-27）。既定で書く。肥し 0.9.34 から取り込める | link.py（autopilot.toml `[link] enabled`） | 自動テスト（test_link）。Windows 実機・本物のデータは未確認（TD-30） |
| 運転の前後の点検（始める前の点検・配信へ進む7つの証拠・整合性15項目・肥しからの再供給の比較） | 実装済み（2026-12-27）。宛先と人数は erume が確かめ、ここでは「不明」（KI-61） | flightcheck.py | 自動テスト（test_flight） |
| 肥しに入れる前の写し（実体コピー・版・SHA-256 の一致を確かめてから片付け） | 実装済み（2026-12-27） | spool.py（autopilot.toml `[spool]`） | 自動テスト（test_flight）・TEST-C200 |
| 知らせ・運転結果の報告・読むだけの画面 | 実装済み（2026-12-27）。外へは送らない | flightreport.py（`autopilot plan`・`dashboard`） | 自動テスト（test_flight） |
| 3アプリを一緒に起動（抽出ロイド君・仲良し君・erume のどれかを起動すると残りも起動。動いているものは起動しない・一緒に起動したものだけ一緒に止める。取得・配信の途中なら止めずに知らせる。設定に受け渡しフォルダが入っていても、近くのアプリ本体を探して起動する） | 実装済み（2026-12-15、本体探しは 2026-12-28） | trio.py（start_all.bat・stop_all.bat・main.bat／メイン画面・自動読み込みの見張り・「設定 → 一緒に起動」・`trio`。control.toml `[trio]`） | 自動テスト（test_trio 8件）・release 20261213_2100 の本物の抽出ロイド君・erume を Linux で起動して確認（TEST-TRIO）。Windows 実機は未確認（TD-21） |
| 動いている版の表示と、古い版のまま動いているときの知らせ | 実装済み（2026-12-28） | version_info.py（メイン画面の題名・実行中ログ・logs/launcher.log・`health_check.bat`・自動読み込みの開始の行） | 自動テスト（test_peer_dirs_version）。Windows 実機は未確認 |

## 7. 廃止・使わないもの

| もの | 状態 | 根拠 |
|---|---|---|
| `_READY`（入力の合図の空ファイル）・設定 `ready_mode`・`ready_marker` | 廃止（2026-12-23、D-34）。作らない・見ない。過去のフォルダや古い sources.toml に残っていても無視する | README 2章 |
| 名証・札証・福証、2倍値幅帯（DAYU・銘柄ディレクトリ_昼）などのデータ | 読まない（不採用） | docs/設計書.md 4章-9 |
| PR #10（自動実行の別案） | マージされずに閉じた | GitHub の PR 記録 |
