# 動作検証結果（TEST_REPORT）

- 実施日: 2026-12-13（日本時間 19 時台）
- 対象: main `4969cd2`（PR #61 まで）。PR #66（#62・#64 を含む）のマージ後、main `91c86e6` で新しく入った所を検証し直した（8章、20 時台）
- 実施した人: Claude（調査スレッド）。**リポジトリのファイルは変えず、リポジトリを丸ごとコピーした別の場所（/tmp 以下）で動かした。**
- 分類: **PASS** 実際に動かして正常を確認 ／ **FAIL** 実際に動かして異常を確認 ／ **NOT TESTED** 今回は動かしていない ／ **BLOCKED** この環境では確かめられない

## 検証した環境

| 項目 | 内容 |
|---|---|
| OS | Linux（クラウドの作業環境。Windows ではない） |
| Python（環境A） | 3.13.18（tkinter なし） |
| Python（環境B） | 3.12.13（uv で入れた python-build-standalone、Tcl/Tk 9.0）＋ 仮想画面 Xvfb |
| ライブラリ | `pip install -e ".[dev]"` で入ったもの: pandas 3.1.2・openpyxl 3.1.5・xlrd 2.0.2・Pillow 13.0.0・pytest 9.2.0・numpy 2.5.5。tkinterdnd2 と odfpy は入れていない |
| 入力データ | リポジトリの `tests/fixtures/2026-12-07/`（12/04 相場の実データ抜粋）を `data/raw/2026-12-07/` にコピー |
| 外部アプリ | 抽出ロイド君・erume・ローカルAI はこの環境に無い |

## 1. 自動テスト（pytest）

| ID | 内容 | 結果 | 詳細 |
|---|---|---|---|
| T-01 | 環境A（3.13・tkinter なし）で `python -m pytest -q` | **FAIL** | `tests/test_zoom.py` の収集で `ModuleNotFoundError: No module named 'tkinter'` になり、全体が中断（KI-01） |
| T-01b | 環境A で `--ignore=tests/test_zoom.py` | **FAIL**（1件） | 487 passed・12 skipped・1 failed。失敗は `tests/test_gui.py::test_help_covers_every_widget`（tkinter を import するのに skip の印が無い。KI-01） |
| T-02 | 環境B（3.12・Tk 9.0・Xvfb）で `python -m pytest -q` | **FAIL**（1件） | 501 passed・1 skipped・1 failed。失敗は `tests/test_zoom.py::test_zoom_buttons_keys_and_saved`（160% にしても Treeview の行の高さが 18 のまま。単独で流し直しても同じ。KI-02）。skip 1件はフォントが無いため |
| T-03 | GitHub Actions（main `4969cd2` の push） | PASS（記録の確認） | `pytest (3.11)`・`pytest (3.13)` とも success。今回この環境で流したものではなく、GitHub の記録を見た |

T-01・T-02 の失敗は、どちらも画面の部品（tkinter / Tk の版）に関わるテストで、予想・答え合わせの計算のテストはすべて通った。
GitHub の CI（ubuntu・setup-python）では通っているので、**環境による差**と見ている（原因の特定はしていない）。

## 2. 起動・終了（launcher。BAT の中身の Python 部分）

BAT そのものは Windows でしか動かないので、BAT が呼ぶ `python -m stoppred.tools.launcher …` を環境B（Linux・Xvfb）で動かした。

| ID | 項目 | 結果 | 確かめたこと |
|---|---|---|---|
| R-01 | ライブラリ確認 `launcher deps` | PASS | 「そろっている」・終了コード0 |
| R-27 | 稼働チェック `launcher health` | PASS | Python・.venv・ライブラリ・tkinter・設定8本を ✓、tkinterdnd2 なし・抽出ロイド君なしを ⚠ と対処つきで表示。「ポートは無い」と表示。※ data/raw/・out/ が無いと作る（KI-06） |
| R-02 | 一括起動 `launcher start` | PASS | 確認 → 自動読み込み（watch）→ メイン画面（gui）の順に起動。`logs/run/watch.json`・`gui.json` に PID と作成時刻 |
| R-03 | 起動後の状態 `launcher status` | PASS | 2つとも「動いている（記録）」 |
| R-04 | 二重起動の防止（もう一度 start） | PASS | 「もう動いている。二重には起動しない」。プロセスは増えなかった |
| R-05 | 一括終了 `launcher stop`・残り確認・再起動 | PASS | gui → watch の順に「自分で閉じた・子プロセス 0 個も残っていない」（0.7 秒）。その後 `ps` で stoppred のプロセスなし・status は「止まっている」・もう一度 stop は「動いていない」。`start --only watch` → `stop --only watch` も成功 |
| R-05b | ログ | PASS | `logs/launcher.log` に開始・結果・⚠ と対処が日時つきで残った。秘密の値は書かれていない |
| R-28 | 画面を `python -m stoppred gui`（main.bat・デスクトップの「仲良し君」と同じ起動のしかた）で開いたあとの status / start / stop | **FAIL** | status は「メイン画面: 止まっている」と表示。`start --only gui` で2つ目の画面が起動し（二重起動）、`stop --only gui` は launcher が起動した方だけを止め、先に開いた画面は残った（KI-15）。残った画面は試験のあと手で閉じた |
| — | 15 秒たっても閉じないときの強制終了（taskkill /T /F） | NOT TESTED | 今回は全部が自分で閉じたので、強制の経路は通っていない |
| — | 起動に失敗したときの原因表示（`logs/<名前>.out.log` の最後を出す） | NOT TESTED | わざと失敗させる試験はしていない（自動テスト tests/test_launcher.py にはある） |

## 3. コマンド（機能）

環境B で、コピーした `data/raw/2026-12-07/` を使って流した。終了コードは [TECHNICAL_REFERENCE.md](TECHNICAL_REFERENCE.md) の表のとおり。

| ID | コマンド | 結果 | 確かめたこと |
|---|---|---|---|
| R-06 | `readiness --date 2026-12-07` | PASS | 入力ごとの ✓ と取得元。終了コード0 |
| R-07 | `predict --date 2026-12-07`（代用なし） | PASS | 終了コード **2**、理由「pts_Japannext_2026-12-07_FSA四本値_昼.csv の日付が相場日 2026-12-04 と違う（E10）」。fixtures の README に書かれた期待どおり。run.log・status.json は書き、_DONE は置かない |
| R-08 | `predict --date 2026-12-07 --allow-missing` | PASS | 終了コード **4**（候補不足。出力はされる）。S高10・S安10、信用度 0.704。predict.json・predict.xlsx・run.log・status.json・_DONE。読めなかった .ods の修復プロンプトを out/errors/ に |
| R-09 | `judge --date 2026-12-07` | PASS | 終了コード0。judge.json・judge.xlsx・factcheck.json・_JUDGED |
| R-10 | `image --kind judge`・`export --all --format xlsx,csv` | PASS | PNG（3,354×1,638＝的中記録8列の寸法）・Excel と CSV 18 項目 |
| R-11 | `factcheck` | PASS | 「20 銘柄、食い違いなし」 |
| R-12 | `calendar --check --source rules` | PASS | 2026 年・2027 年とも holidays.csv と計算が一致 |
| R-13 | `codes 5`・`doctor --no-schedule` | PASS | codes は意味・原因・対処を表示。doctor は動き、使い始める前なので「答え合わせが出ていない日」を ✗ で出して終了コード1（README の説明どおり） |
| R-14 | `store stats` | PASS | predict で入った表（quote_today 4,449 行など） |
| R-15 | `types list` | PASS | 一覧と「データ不足」の理由 |
| R-16 | `scout --no-ai` | PASS | scout.json・scout.csv・scout.md |
| R-17 | `calendar-html`・`cleanup` | PASS | out/calendar/index.html を作成。cleanup は一覧だけで「消すものはありません」 |
| R-18 | `diagnose --raw data/raw/2026-12-07` | PASS | 一覧.md と修復プロンプト。.ods は odfpy が無く読めないので終了コード5（KI-04） |
| R-19 | `check-layout --raw data/raw/2026-12-07` | PASS | 動作。上と同じ理由で終了コード5 |
| R-20 | `links --json` | PASS | つながり無し（抽出ロイド君・erume が無いので正しい） |
| R-21 | `ai` | PASS | 「オフ（使わない）」。接続はしていない |
| R-22 | `extractor show` | PASS | output フォルダが無いことを表示 |
| R-23 | `collect --date 2026-12-14`（抽出ロイド君なし） | PASS（エラー表示） | 終了コード1、⚠ で「取得記録のフォルダが無い」などの理由。_READY は置かない |
| R-24 | `watch --once --level 1` | PASS | 1回見て終了コード0 |
| R-25 | `setup --no-schedule`（Linux・`NAKAYOSHI_NO_GUI=1`） | PASS | 動作確認（合成データで predict）まで ✓、⚠ 1件。自動実行の登録は飛ばした |
| R-26 | `fonts` | PASS | Google Fonts から3本取得（この環境のネットワークで取れた） |
| — | `backtest`・`calibrate`・`urls`・`extractor find --deep`・`store restore`・`types run/judge` | NOT TESTED | 今回は流していない（自動テストはある） |
| — | `[notify]` の実際の送信（Discord・Slack・Webhook・erume 起動） | NOT TESTED | 送り先が無い。自動テストは手元の HTTP サーバーで確認している |
| — | ローカルAI（Ollama・LM Studio）への接続 | NOT TESTED | AI サーバーが無い。自動テストは偽のサーバー |

## 4. Windows でしか確かめられない項目（すべて BLOCKED）

| 項目 | 理由 |
|---|---|
| `setup.bat`（Python 探索・winget・.venv・pip・tkinterdnd2） | Windows の cmd が要る |
| `start_all.bat`・`stop_all.bat`・`health_check.bat`・`main.bat` のダブルクリック | 同上（中身の Python は R-01〜R-05 で確認） |
| タスク スケジューラへの登録（予想・答え合わせ・較正・自動読み込み） | Windows が要る |
| デスクトップの「仲良し君」ショートカット（.lnk） | Windows が要る |
| `scripts/daily_*.bat` の待ち（ping）・PowerShell での日付 | Windows が要る |
| 画面の見た目（Windows のフォント・高 DPI）・Excel で開く | Windows が要る |
| 抽出ロイド君・erume と同じ PC での通し（collect → predict → erume） | 外部アプリが無い |

Windows 実機での検証の記録は、リポジトリの履歴・資料の中に見つからなかった（未確認）。

## 5. ユーザーの指示書のテスト項目との対応

| 指示書の項目 | 結果 |
|---|---|
| セットアップ | Linux で PASS（R-25）・Windows は BLOCKED |
| ライブラリ確認 | PASS（R-01） |
| 一括起動 | Linux で PASS（R-02）・BAT は BLOCKED |
| 全ツール起動 | PASS（watch と gui の2つ。Web サーバーは無い） |
| ポート応答 | 該当なし（ポートを開くものが無い。health が「ポートは無い」と表示） |
| ブラウザ | 該当なし（起動時にブラウザは開かない。カレンダー HTML は作成だけ確認 R-17） |
| 主要機能 | PASS（R-06〜R-11） |
| 一括終了 | start_all で起動したものは PASS（R-05）。main.bat で開いた画面は止まらない（R-28） |
| プロセス残り無し | PASS（R-05） |
| 再起動 | PASS（R-05） |
| 二重起動防止 | start_all 同士では PASS（R-04）。main.bat で開いた画面とは FAIL（R-28・KI-15）→ PR #67 で直し、Linux で PASS（U-04）。Windows 実機は未確認 |
| エラー原因の表示 | PASS（R-07・R-23 で原因と対処の表示を確認）。起動失敗の表示は NOT TESTED |

## 6. 「起動できる」と「正しく働く」の区別

- 起動・終了・二重起動防止は、Linux で実際に確かめた（start_all 同士は PASS。main.bat で開いた画面との組み合わせは FAIL＝R-28）。
- 予想と答え合わせは、12/07 の実データで最後まで流れてファイルができることを確かめた。**予想の当たり外れ（中身の正しさ）は今回は評価していない**。計算の正しさは自動テスト（提供スペース 20/20 一致の test_real_1207.py、予想記録 680 件の再現率など）が見ている。

## 7. 資料の整合性の確認（この資料一式について。main `4969cd2` の時点）

| ID | 確かめたこと | 結果 |
|---|---|---|
| C-01 | docs/ のすべての .md と README.md の相対リンクを辿り、先のファイルがあるか | PASS（今回の資料）。既存の `docs/提供スペース画像の仕様.md` の画像リンク1件が切れている（KI-17。直していない） |
| C-02 | 資料に書いたリポジトリ内のパス（stoppred/・config/・tests/ など）が実在するか | PASS（生成物・パターン表記・テスト名・別リポジトリのパスを除く） |
| C-03 | FILE_REFERENCE.md が `git ls-files` の 311 ファイルを漏れなく含むか | PASS（tests/fixtures/ の 73 本はフォルダ単位） |
| C-04 | コマンドの一覧が `python -m stoppred --help` の 28 コマンドと一致するか | PASS |
| C-05 | 設定の既定値が config/*.toml を読んだ値と一致するか | PASS（TOML を機械的に読んで写した） |
| C-06 | SQLite の表と列が、実際に作った DB と一致するか | PASS（12/07 で predict を流して作った DB と照合） |
| C-07 | 配布 zip（20261213）が main `4969cd2` と一致するか | PASS（311 ファイルの md5 が一致） |
| C-08 | 既存のプログラム・設定・BAT・テストを変えていないか | PASS（`git status` で変わったのは README.md の2行追加と docs/ の新しいファイルだけ） |
| C-09 | 資料を足したあとの全テスト（環境B） | T-02 と同じ（501 passed・1 skipped・1 failed＝test_zoom の KI-02）。資料の追加で増えた失敗は無い |

## 8. main `91c86e6`（PR #66 マージ後）の再検証（2026-12-13 20 時台）

PR #66 で日付フォルダの取り込み（#62）・実行中ログ（#62）・T_N_E（#64 と #63 の中身）が main に入ったので、その分を環境B でもう一度確かめた。リポジトリは変えず、`git archive` でコピーした場所で、HOME を空の一時フォルダにして動かした（デスクトップ＝その下の Desktop）。

| ID | 内容 | 結果 | 詳細 |
|---|---|---|---|
| T-04 | 環境B で全テスト（1回目） | **FAIL**（落ちた） | 41% を過ぎた所で `Fatal Python error: Segmentation fault`（終了コード 139）。tests/test_links.py の画面のテストの途中で、別スレッドから tkinter を呼んだ所（KI-18）。test_links.py だけを3回流すと3回とも通った |
| T-05 | 環境B で全テスト（2回目） | **FAIL**（1件） | 524 passed・1 skipped・1 failed。失敗は T-02 と同じ test_zoom（KI-02）。新しいテスト test_tne・test_dayfolders・test_livelog は通った |
| T-06 | GitHub Actions（main `91c86e6` を取り込んだ PR #65、コミット `47010a9`） | PASS（記録の確認） | `pytest (3.11)`・`pytest (3.13)` とも success |
| R-29 | `tne`（T_N_E が無いとき） | PASS | 場所（HOME/Desktop/T_N_E）と「まだ無い」を表示。何も作らない |
| R-30 | `tne setup` を2回 | PASS | 1回目: T_N_E の中に in/out 6つ・抽出ロイド君out/Raw・提供画像・予想銘柄タイプ 27 個などを作った。2回目: 「もうあった 38 個・何も変えていない」（何度流しても同じ） |
| R-31 | `daycheck --date 2026-12-07` | PASS | 終了コード 1。前日/当日の日付フォルダ・ファイルの有無と、足りない入力（pts_day・tdnet）のファイル名を表示（抽出ロイド君が無い環境なので「足りない」が正しい） |
| R-32 | `predict --allow-missing`（rc 4）→ `judge`（rc 0）→ `image --kind predict`・`--kind judge` | PASS | T_N_E/仲良し君out/提供画像/予想画像/ と 結果画像/ に `2026-12-07.png` と `2026-12-07_2006.png` ができた。out/ の画像もそのまま |
| R-33 | `types run --date 2026-12-07` | PASS | T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/2026-12-07/ ができた。タイプ1 は 予想.csv・予想.json・使った値.csv・使用データ/・使用データ.json・メモ.txt |
| R-34 | `launcher start --only gui` → `status` → `stop` | PASS | logs/実行中ログ.log に「● 仲良し君のメイン画面を開きました」が書かれた。stop 後にプロセスは残っていない |
| R-35 | 日付フォルダからの取り込み（抽出ロイド君の data・output） | NOT TESTED | 抽出ロイド君の実物がこの環境に無い。自動テスト test_dayfolders・test_collect が見ている |
| R-36 | 画面の F9・右の縦のボタンでの切り替え、設定「保存先（T_N_E）」タブ | NOT TESTED（手では触っていない） | 自動テスト test_livelog・test_tne（xvfb）が見ている |
| R-37 | Windows の T_N_E（OneDrive のデスクトップ・ハードリンク） | BLOCKED | Windows でしか確かめられない |

## 9. 資料を main `91c86e6` に合わせたあとの確認

| ID | 確かめたこと | 結果 |
|---|---|---|
| C-10 | FILE_REFERENCE.md が `git ls-files` の 316 ファイル（この資料の30本を除く）を漏れなく含むか | PASS |
| C-11 | コマンドの一覧が `__main__.py` の 30 コマンド（daycheck・tne が増えた）と一致するか | PASS |
| C-12 | `git diff origin/main --stat` で、変わったのが docs/ の30本と README.md の1行だけか | PASS |
| C-13 | 相対リンク・パスの再検査（C-01・C-02 と同じ方法） | PASS（KI-17 の1件は前と同じ） |
| C-14 | PR #65 の CI（main を取り込んだあと） | PASS（T-06） |

## 10. 既知の問題の修正（PR #67）の検証（2026-12-13 20〜21 時台）

対象: ブランチ `claude/project-thread-999i1u`（main `7a536c6` を取り込んだもの）。作業用のコピーで動かした（利用者の PC の設定・データには触っていない）。
環境: Linux（Windows ではない）。環境C＝Python 3.12.3・Tcl/Tk 8.6・Xvfb（`bash setup.sh --no-schedule` で作った .venv）。環境B＝Python 3.12.13・Tk 9.0.3・Xvfb（調査のときと同じ種類）。環境A＝Python 3.13.18（tkinter なし）に `pip install -e ".[dev]"` した venv。

| ID | 内容 | 結果 | 詳細 |
|---|---|---|---|
| U-01 | 修正の前の全テスト（環境C、main `91c86e6`＋PR #65） | PASS | 526 passed（修正の前の基準） |
| U-02 | tkinter の無い Python で全テスト（環境A。T-01・T-01b の流し直し） | PASS | 513 passed・14 skipped（skip は画面のテスト）。test_livelog（#62 で増えた）も同じ理由で落ちていたので一緒に直した（KI-01） |
| U-03 | `bash setup.sh --no-schedule` を2回 | PASS | 1回目: tkinter のある python3.12 を選び（python3.13 には tkinter が無い）、足りないライブラリを入れた。2回目: 「必要なライブラリはそろっています（入れ直しはしません）」。pip のアップグレードは流れていない（KI-03） |
| U-04 | 画面の二重起動と終了（R-28 の流し直し）: `bash main.sh` で開く → `launcher status` → `launcher start --only gui` → もう一度 `bash main.sh` → `launcher stop`。続けて start_all で開く → main.sh → 強制終了（kill -9）で記録が残った状態から main.sh → stop | PASS | status は「動いている（PID・記録）」。start は「もう動いている。二重には起動しない」。2つ目の main.sh は 0.5 秒で終わり、画面は1つのまま（開いている画面が前に出る頼みを受け取った）。stop は「自分で閉じた・子プロセス 0 個も残っていない」で、記録 gui.json も消えた。kill -9 のあとも古い記録に邪魔されず開け、stop で閉じた（KI-15）。**Windows（.venv の python.exe が子を起動する形）では未確認**（KI-08） |
| U-05 | SQLite の整理: `[cleanup] store_keep_days` を既定 0 → 3 にして `cleanup` → `cleanup --yes` | PASS | 0 では一覧に出ない。3 では「データベースの 2026-12-08〜2026-12-08 の 1 日分」と出て、--yes で消し、4.0 MB → 0.2 MB（VACUUM）。そのあと `store stats` は 0 日分。設定を消すと元どおり何も消さない（KI-16） |
| U-06 | Tk 9.0 で表示倍率のテスト（T-02 の流し直し） | PASS | 原因は、その環境の Tk に拡大できるフォントが無く linespace が 13 のまま変わらないこと（16 ポイントでも実際は 9 の fixed フォント）。行の高さを文字の大きさとも比べるようにして test_zoom が通った。Tk 8.6 でも通る（KI-02） |
| U-07 | GitHub Actions に足した Windows のジョブ（windows-latest・Python 3.12） | 1回目 **FAIL**（7件）→ 直して PASS | 1回目（コミット `7465319`）: 522 passed・7 failed。本物の不具合は1件（U-09）。ほかの6件はテストの前提の問題（本物のデスクトップに聞いてしまう・`/` のパスで比べる・窓に入力の焦点が無いとキーが届かない）で、テストと `desktop_dir`（環境を渡されたときは Windows に聞かない）を直した。直した後（コミット `e9d0a7f`）: **530 passed・2 skipped**、Linux 3.11・3.13 も success（https://github.com/yamadataroudesu432-lang/nakayoshikun/actions/runs/49104886399/job/151051115231） |
| U-08 | 別スレッドから tkinter を呼ばない（KI-18）の後の全テスト | PASS | 環境B（Tk 9.0）で2回続けて 531・532 passed（落ちなかった）。環境C（Tk 8.6）で 532 passed。test_links・test_gui・test_calendar_stats・test_ptypes を3回続けて流して 46 passed ×3。まれにしか起きない問題なので「もう起きない」とは言い切れない |
| U-09 | Windows で Shift_JIS の zip の「表」などを含む名前（KI-19） | PASS | Linux で Windows と同じ状態（名前の `\` が `/` に置き換わった ZipInfo）を作るテストを足し、直す前のコードで失敗・直した後で成功を確かめた。Windows の CI でも test_unzip が通った（U-07） |
| U-10 | T_N_E 用の画像の自動書き出し（`[tne] auto_images`） | PASS（自動テスト） | T_N_E が無いと書かない・あると翌日ストップだけ書く・ほかのパターンは書かない・設定で切れる・T_N_E に置かない設定なら書かない、を test_tne で確かめた。実際の朝の erume との受け渡しは NOT TESTED（erume がこの環境に無い） |
| U-11 | T_N_E の結果画像を erume の9列に（KI-20） | PASS（自動テスト） | test_tne に4件（銘柄数 上昇3・下落0 でも空の行で埋めて 3,756×1,638 を含む）: 8列の設定でも T_N_E の <予想日>.png は 3,756×1,638（erume の 3,756×1,700 ±6% に入る）・out の画像は 3,354×1,638 のまま・設定がもう9列なら描き足さない・T_N_E が無いと描かない。全テスト 517 passed・15 skipped（環境A。xlrd を入れて）。erume に実際に取り込ませるのは未確認 |
| TEST-DOCS1214 | 資料の点検（2026-12-14・main `e77252d`） | PASS | 環境A（Linux 3.13・tkinter なし・xlrd あり）で全テスト 535 passed・16 skipped・失敗 0。docs/ の全 .md のリンク 151 本のうち壊れは1本（既知の KI-17・利用者の判断待ち）。FILE_REFERENCE に無かった3ファイル（tests/test_jpxquote_split.py・tests/test_quote_substitute.py・docs/HANDOFF_A.md）を足した。プログラムは変えていない |
| — | Windows 実機での setup.bat・start_all.bat・stop_all.bat・main.bat・デスクトップの「仲良し君」 | BLOCKED | この環境に Windows が無い（KI-08・TD-04・TD-18）。Windows の CI はテストを流すだけで、BAT・タスク スケジューラ・画面は動かしていない |
| TEST-SCROLL | 2026-12-13 | 環境B（3.12・Xvfb）で全テスト 542 passed・1 skipped。test_gui に1件（大きな窓では出ない・低い窓で出て下まで動く・表の上のホイールは表だけ・倍率150%で仕切りが操作ボタンの下へ・実行中ログでは出ない・設定で切ると出ず gui.local.toml に残る）。1366×728・1920×1040 × 倍率 100/150/200% で画面を撮って、出る/出ないと下まで見えることを確かめた。Windows 実機では未確認 |
| TEST-KI21 | 2026-12-13 | 環境B（3.12・Xvfb）で全テスト 526 passed・15 skipped。実データの見本で予想前 48% → 予想後 47%（推奨2本が読めない）を再現し、直したあと上の帯にわけ・タブに2本が「ファイルはあるが使えなかった」と出ること、潰した下の欄・実行中ログの画面からボタンでタブが見えることを確かめた。Windows 実機では未確認 |
| TEST-QSUB | 2026-12-13 | Linux 3.11（この環境）で全テスト 531 passed・15 skipped（xlrd を入れた後。入れる前は .xls を読むテスト 12 件が環境のせいで落ちた。main でも同じ）。新しい tests/test_quote_substitute.py 8 件: JPX株価の日足で4本値が同じになる・JPXクオート（15:30）で終値と前日終値・場中（14:31）の JPXクオートは使わず止まる・途中までの jpxquote を JPXクオートで埋める（掛け率は銘柄数の重み付け）・設定オフで前の動き・代わりが無いと前と同じ例外・予想前の見積もりに「別のデータで代わりを作る」・画面の「今回の代用」。Windows 実機・本物の JPXクオート/日足のファイルでは未確認 |
| TEST-SPLIT | 2026-12-14 | 環境A（Linux 3.13・tkinter なし）。抽出ロイド君（20261213_2100 版）の core/jpxquote.py・chunk.py・exporter.py から分割保存の形（分割01・02 と残りの冊、シート JPX株価_現在値・2025年・2026年・JPX株価_投資指標、まとめだけの冊）を合成して確かめた。新しい tests/test_jpxquote_split.py 4件 PASS（3冊とも拾い、2冊のときと同じ予想・まとめの冊は警告と修復プロンプトにしない・シート名の「_」違いを読む）。diagnose・check-layout も手で流して ✓。全テスト（test_real_1207.py を除く）517 passed・16 skipped・8 failed。落ちた8件は test_setup.py で、変更前の main でも同じ8件が落ちる。test_real_1207.py は実データの xlsx が開けず変更前から落ちる。本物の分割ファイル・Windows 実機では未確認 |
| TEST-LIST | 2026-12-14 | 環境A（Linux 3.13）。xlrd を入れると、TEST-SPLIT で落ちた test_setup.py 8件・test_real_1207.py も通った（落ちたのは .xls を読む xlrd がこの環境に無かったため）。全テスト 537 passed・16 skipped・0 failed。取得一覧（main f9b8a62）と sources.toml の24項目を突き合わせ、実データ見本 tests/fixtures/2026-12-07 で check-layout: 名前・列はすべて合う（short_sale_jpx の ✗ は見本に相場日のシートが無いための正しい停止）。jpxdetail のシート「JPX詳細」だけの3冊は直した後 ✓。Windows 実機では未確認 |
| TEST-AUTOSUB | 2026-12-14 | 環境A（Linux 3.13・tkinter なし・xlrd あり、基準 main `a0d038f`）で全テスト 548 passed・16 skipped・失敗 0。新しい tests/test_autosub.py 11 件: 名前を変えた夜間PTS・日中PTS・空売り規制（ナイト）・市場指数を中身で見つけて予想し、代用の記録.csv・substitutes.json・run.log・predict.json に元ファイル・件数・掛け率が残る／夜か昼か名前で分からない PTS は使わず止まる／名前の日付が違う・相場日より前に作られたファイルは使わない／そろっている日は中身を読まない（.autosub.json も作らない）／設定オフで前の動き／見出しは合うが値が数字でない表は使わない／キャッシュで読み直さない・大きいファイルは見ない／xlsx の2枚目のシートの見出し／予想前の見積もりで「代用する」になり自動読み込みも進める／代用した表で予想タイプ 12 が出せた・G1 が新しい予想タイプの候補として記録され、同じ日の2回目は足さない／予想タイプ側の設定オフ。CLI（コピーしたアプリ・合成データ）でも readiness（終了コード0・夜間PTS「代用する」）→ predict（終了コード4＝候補が少ない合成データのため。夜間PTS・市場指数を代用）→ types run（4・12 が「代用したデータで出せた」）を確かめた。見出しの読み取りは17本で約0.4秒、2回目はキャッシュで0.0002秒。**未確認**: Windows 実機・画面（設定のチェック2つ。tkinter の無い環境なので Windows CI 頼み）・本物の名前違いファイル・掛け率 0.9 の計測（TD-20） |
| TEST-MON | 2026-12-14 | 3アプリの見守りモニター。環境B（Linux・Python 3.12.3・Tk 8.6・Xvfb）で全テスト **576 passed・1 skipped・失敗 0**（7 分）。Python 3.13（tkinter なし）で test_appmonitor・test_encoding・test_launcher は 31 passed・3 skipped（画面のテストだけ skip）。新しい tests/test_appmonitor.py 20件: 偽の抽出ロイド君（127.0.0.1 の HTTP）で 待機→作業中→あわてる（warn のログ・失敗数）→走る→終わった・アクセス制限のエラー・一括抽出の全体の％・短いジョブを /api/jobs で拾う・settings.json の鍵を出さない／erume のログ（手順・終了コード・休場日・判定の失敗）／out/monitor（手順と残り時間・落ちた PID・エラー・進まない）／デモで7つの状態が全部出る／設定の範囲と保存／コマンド／画面（アニメ・隠すと止まる・別スレッドで読む・閉じるとスレッドも終わる）／メイン画面の表示メニューから1つだけ開き、別プロセスの monitor 起動は2つ目を開かない。**本物で確かめたこと**: release の抽出ロイド君（20261213_2100）を Linux で起動（ポート 5077）し、run/server.json から見つけて「待機中」、通信しないモード（ewscan）を流して「終わった（ewscan）」。release の erume の `node scripts/daily.mjs --kind result --mode check --date 2026-12-13` を流した実ログ（jpholiday が無く営業日の判定に失敗）を「エラー：営業日を判定できません（ModuleNotFoundError…）」と出した（このとき「終了」の行が書かれないことを見つけて対応した）。仲良し君は stoppred.monitor で5手順の仕事を流して「40%  2/5  あと約21秒」。health_check（launcher health）に見守りモニターの1段が出る。スクリーンショットとデモの GIF はプロジェクトの共有フォルダ appmonitor/。test_gui の test_monitor_tabs_detach_resize_and_drop は Xvfb でまれに落ちる（main でも5回に1回落ちた。この変更とは関係ない）。**NOT TESTED**: Windows 実機（monitor.bat・pythonw・ロック）、抽出ロイド君の取得中（通信が要るモードは流していない。進み具合の読み方は本物の /api/status の形と同じ偽物で確かめた）、erume の配信中（LINE が要る） |
| TEST-LIST1215 | 2026-12-15 | 環境A（Linux 3.13・tkinter なし・xlrd あり、基準 main `9d50dbb`）で全テスト 575 passed・19 skipped・0 failed（main の #79 を取り込んだ後 583 passed・20 skipped・0 failed）。取得一覧 2026-12-15 版の全シートから原本の名前を作り、sources.toml の入力に1つずつ当たることを確かめた（tests/test_extractor_list_1215.py）。足したテスト5件は、直す前のコードでは5件とも失敗した。Windows 実機・12/15 の本物の原本では未確認 |
| TEST-TARGET | 2026-12-14 | 環境A（Linux 3.13・tkinter なし・xlrd あり）で全テスト 541 passed・16 skipped・失敗 0。足したテスト: 予想する日（12/14 15:29→12/14、15:30・20:00→12/15、金の夜→月、大納会の夜→大発会、土→月、mode today/next、switch_at、読めない値は既定）・答え合わせの日（まだ来ていない日→直前の営業日）・設定の保存と読み込み・時刻トリガー 19:00 で 12/15 を予想・翌営業日を表示中の夜の処理/答え合わせ/ファクトチェックが 12/14 で流れる。実際に 12/14 19:00 の時計で画面の日付を決め、作った見本データで predict（out/2026-12-15/、predict.json の target_date 2026-12-15・trade_date 2026-12-14）・image（12/15 のフォルダに画像）・夜の処理（12/14 の分）のコマンドを流した。設定の窓・メイン画面の表示は tkinter が無いので未確認。Windows 実機は未確認 |
| TEST-TRIO | 2026-12-15 | 3アプリを一緒に起動。環境B（Linux・Python 3.12.3・Tk 8.6・Xvfb、基準 main `9d50dbb`）で全テスト **598 passed・1 skipped・失敗 1**（test_gui の test_monitor_tabs_detach_resize_and_drop。前から Xvfb で時々落ちるもので、1件だけ流し直すと passed）。新しい tests/test_trio.py 9件 passed（設定・Windows の入口の選び方・見張り・偽の抽出ロイド君と erume で起動→二重起動しない→一緒に起動したものだけ止める・設定タブの保存）。**本物で確認**（release 20261213_2100 の抽出ロイド君（.venv・requirements-core）と erume（npm ci・Flask）をデスクトップと同じ並び（全部くん/抽出ロイド君・erume・nakayoshikun）に置いて）: ①launcher start（start_all.bat の中身）で抽出ロイド君 → 自動読み込み → メイン画面 → erume が起動し、抽出ロイド君 2 秒・erume 1 秒で応答 ②もう一度 start で4つとも「二重には起動しない」 ③launcher stop でメイン画面・自動読み込み・erume（子1個も）・抽出ロイド君（相手の stop）が止まり、プロセスが残らない ④自動読み込みだけ動かして抽出ロイド君を相手の launcher で起動 → 20 秒でメイン画面と erume が起動、stop は erume だけ止めて抽出ロイド君（自分で起動）は残す ⑤erume を先に起動 → 抽出ロイド君とメイン画面が起動、stop は erume を「一緒に起動したものではない」と残す ⑥メイン画面だけ直接開く（main.sh／main.bat と同じ）→ 抽出ロイド君と erume が起動 ⑦5152 を別のソフト（http.server）が使っている → ✗ と対処を出し、終了コード 1、そのソフトは止めない ⑧erume の入口が無い → ✗ と対処 ⑨[trio] enabled=false → 仲良し君だけ起動。**未確認**: Windows 実機（bat を新しい窓で開く・erume の窓が最小化・taskkill で erume の窓ごと止まる。TD-21）
| TEST-BULK | 2026-12-15 | 操作の一括ボックス「予想を出す」「結果を出す」。環境B（Linux・Python 3.12.3・Tk 8.6・Xvfb、基準 main `64b5389`）で全テスト **619 passed・2 skipped・失敗 1**（test_gui の test_monitor_tabs_detach_resize_and_drop。この変更の前の main でも Xvfb で落ちたもので、1件だけ流し直すと passed）。新しい tests/test_bulk_boxes.py 12件 passed（予想の種類がファイルから増える・オフのタイプは出ない・工程の組み立て・予想タイプでは画像と erume を流さない・試し実行・結果画像の種類・保存して次に開いたときも同じ・失敗したらその先を流さない・偽の node で erume の引数と画面が無いときの下書きへの切り替え・erume が無いときの直し方）。**通しで確認**: 合成データ（12/08）で「予想を出す」（予想→予想タイプ→予想の画像→偽の erume `--kind morning --draft --timing now`）と「結果を出す」（答え合わせ→予想タイプの答え合わせ→結果の画像→偽の erume `--kind result`）が全部終了コード 0。データの無い日は予想（終了コード 1）で止まり、画像・erume を流さなかった。Xvfb で画面を撮った。**未確認**: 本物の erume への配信予約（承認の画面を通す）・Windows 実機の見た目 |
| TEST-LIST1216 | 2026-12-16 | 環境A（Linux 3.13・tkinter なし・xlrd を入れた後、基準 main `1c6ccab`）で全テスト **623 passed・23 skipped・失敗 0**（xlrd を入れる前は test_real_1207 の .xls を読むテストが環境のせいで落ちた）。新しい tests/test_extractor_list_1216.py 28 件: 取得一覧 12/16 版の全シートから原本の名前を作り 21 本が1つの入力にだけ当たる・必須の列が当たる（14 表）・TDnet 原本の名前・Uマーケットを読まない・代用で別の表を取り違えない（台帳の全シートで当たってよいのは2つだけ）・取り違えていた6例・名前違いの本物は前どおり代わりになる・予想タイプの要るデータが似た名前の別の表で満たされない・not の判定。合成データで、前は Uマーケット昼が日中PTSに・JPX上場銘柄一覧が市場区分の変更に使われ、直したあとは使われないことを確かめた。Windows 実機・本物の 12/16 の原本では未確認 |
| TEST-RULES03 | 2026-12-19 | 改修指示書03の組み込み（資料・PR の雛形・テストだけ）。環境A（Linux・Python 3.13.18・tkinter なし、`pip install -e ".[dev]"` で xlrd を入れた後、基準 main `9a25a81`）で全テスト **627 passed・23 skipped・失敗 0**（4分13秒。skip は tkinter が要る画面のテスト）。新しい tests/test_change_rules.py 4 件 PASS（雛形に報告の欄が指示書の順にある・必ず直す資料が載っている・PROJECT_RULES に指示書の全24項目と報告の6欄がある・資料のファイルがある）。プログラムは変えていないので画面（Xvfb）・Windows 実機は NOT TESTED（ふるまいに関わる変更が無い）。雛形が GitHub の画面で PR を作るときに本文に入ることは、雛形がまだ main に無いので NOT TESTED（マージ後の PR から効く）。**GitHub の CI（Linux 3.11・3.13、Windows 3.12）は BLOCKED**: アカウントの支払い・使用上限の問題でジョブが始まらない（main も 2026-12-15 の 64b5389 から同じ）。CI が動くようになったら、この PR の分も含めて CI で流し直して結果をここに足す（TODO TD-22） |
| TEST-CI-OFF | 2026-12-20 | GitHub の CI を止めた（D-29）代わりに、CI の形を手元で流した。main `572676a`（CI が動かないままマージした #80〜#85 を含む）: Linux・Python 3.12.3（Tk 8.6・画面なし）で **631 passed・23 skipped・失敗 0**。PR #84 の先頭 `9b5bf18`（そのまま）: 同じ環境で **635 passed・23 skipped・失敗 0**。この PR（main に #84 を取り込み、資料を直した後）: Python 3.11.18（tkinter なし）**635 passed・23 skipped・失敗 0**、Python 3.13.18（tkinter なし）**635 passed・23 skipped・失敗 0**、環境B（Python 3.12.3・Tk 8.6・Xvfb）**660 passed・2 skipped・失敗 0**（skip はフォントが無い画像のテストと Windows だけのテスト）。どれも `pip install -e ".[dev]"` のあと `python -m pytest -q`。警告は pandas の xlrd 廃止予定の2件だけ。**Windows（CI の pytest-windows）は NOT TESTED**（この環境に Windows が無い） |
| TEST-ERUME-SETTINGS | 2026-12-20 | erume の配信設定を仲良し君から変える。環境B（Linux・Python 3.12.3・Tk 8.6・Xvfb、基準 main `dfc19ba`）で全テスト **671 passed・2 skipped・失敗 0**（5分19秒）。そのあと画面の並びを直してから test_erume_settings・test_bulk_boxes・test_links・test_triggers_options・test_change_rules・test_guide を流し直して 68 passed。Python 3.13（tkinter なし）で test_erume_settings・test_bulk_boxes 20 passed・3 skipped（画面）。新しい tests/test_erume_settings.py 11 件（erume の setup.py と同じ入口の偽物で: 読む・変わらなければ流さない・--dry-run・保存・erume が断ったとき・config.local.json の注意・古い erume・コマンド・`--test`・設定タブで読む→タグを足して選ぶ→保存→gui.local.toml と erume に入る→タグを全部外すと保存しない）。**本物の erume**（rxo-1-2-3/erume main `61730a1` を写したフォルダ）で `erume-settings show`・`set --dry-run`・`set`（config.json と tags.json に入り、2回目で config.json.bak）・誤った時刻（仲良し君が止める）・誤ったタイトル `{x}`（erume が断り終了コード 2）を確かめ、erume の Node 側（scripts/lib/config.mjs の loadConfig）が保存した sendTime（06:55・same）を読むことも確かめた。設定ウィンドウを Xvfb で開き、本物の erume の値が出ることを画面写しで確かめた。エルメへの実際の配信予約（ログインが要る）・Windows 実機は NOT TESTED |
| TEST-ERUME-MOCK | 2026-12-20 | 仲良し君 → erume の通し（偽エルメ）。本物の erume（rxo-1-2-3/erume `61730a1` の写し、npm ci・Playwright の Chromium・Python 3.12）を erume 自身のテスト用の偽エルメ（test/mock-server.mjs。2026-12-10 の実画面と同じ要素）につなぎ、仲良し君の `erume-settings set`・`erume` から流した。erume 自身のコピー配信テストは 15 件 PASS。通し7通りすべて PASS: A 設定で朝 07:30・タグ2つに変える／B 確認だけ＝何も保存しない／C 下書き＝07:30・変えたタグに入れ替え／D `--test --timing 13:45`＝テスト用のタグ11個・13:45／E `--timing 前回と同じ`＝コピー元の 06:55／F 配信予約で erume の画面が閉じている＝下書きに下げる／G 配信予約で erume の操作画面（app.py）を起こし確認番号を承認＝偽エルメで registered。本物のエルメ（step.lme.jp）・Windows 実機は NOT TESTED |
| TEST-REL-0.2.0 | 2026-12-20 | 配布 0.2.0（`nakayoshikun_latest_20261220_1835.zip`）の前の確認。PR #87 の先頭 `fbf8eb4`（main `dfc19ba` を含む）で全テスト: Python 3.12.3（Tk 8.6・Xvfb）**671 passed・2 skipped・失敗 0**、Python 3.11.18（tkinter なし）**645 passed・24 skipped・失敗 0**、Python 3.13.18（tkinter なし）**645 passed・24 skipped・失敗 0**（どれも新しい venv に `pip install -e ".[dev]"`、`python -m pytest -q`）。版の行を変えたあと test_change_rules・test_guide を流し直して 6 passed。zip は `git archive` で作り、展開して中身の数が `git ls-files` と一致・setup.bat などの BAT が CRLF・data/ out/ logs/ の中身・.venv・*.local.toml が無いことを確かめた（結果は PR #88 の本文）。**NOT TESTED**: Windows 実機（RELEASE_CHECKLIST 3章すべて。KI-08）・本物のエルメへの配信予約 |
| TEST-REL-0.3.0 | 2026-12-22 | 配布 0.3.0（`nakayoshikun_latest_20261222_1640.zip`）の前の確認。main `73065a9` に版の行を変えたもので全テスト: Python 3.13.18（tkinter なし、xlrd を入れて）**660 passed・24 skipped・失敗 0**（`python -m pytest -q`）。そのあと PR #90（資料だけ）を取り込み、資料のテストを流し直した（結果は PR の本文）。zip は `git archive` で作り、中身の数が `git ls-files` と一致・extract_only.py が入っていることを確かめた。**NOT TESTED**: Windows 実機（KI-08）・実データの取得 |
| TEST-GAPFILL | 2026-12-20 | 足りないデータだけ抽出。環境A（Linux・Python 3.13.18・tkinter なし、基準 main `cf6c733`）で全テスト **660 passed・24 skipped・失敗 0**（xlrd を入れた後。入れる前は test_setup 8件・test_real_1207 4件が .xls を読めず落ち、この変更の前の main でも同じ）。新しい tests/test_gapfill.py 15件 PASS（足りない入力を一括ごとにまとめる・表に無い入力は丸ごと・取得記録だけ無いときは丸ごと・答え合わせの表・collect から選んだ取得だけ流して集め直し .gapfill.json に残す・前の版の抽出ロイド君（終了コード3）で丸ごとに戻る・本体が無いと記録だけ・既定（自動抽出が切）は記録だけで [gapfill] も切れば前と同じ・8:30 を過ぎたら流さない・[gapfill] を切ると丸ごと・gap-on/off・取得中を待つ・extract_only.py の引数と別の版）。test_extractor_link は [gapfill] を切ったときに前の動きになることを確かめるよう直した。**本物の抽出ロイド君**（rxo-1-2-3/extractor-droid-no1 `efe8d04` の写し）で: extract_only.py で batch_stop_pre の jax だけ（「選択により 1 項目を実行（除外 3）」・JAX 4項目・取得記録は batch_stop_pre）、collect（自動抽出 入）で batch_stop の jpxquote だけと batch_stop_pre の jax・jpts・jpx だけ（TDnet は流さない）が流れ、既定（自動抽出 切）では流さずに「足りない: …。取ればよいのは batch_stop_pre（jax・jpts・jpx だけ）」と .gapfill.json だけ残ることを確かめた。この環境は JPX・JAX・Japannext に通信できないので、**実際にデータが取れて予想がそろうことは NOT TESTED**。設定の画面（チェック1つ。tkinter が無い）・抽出ロイド君の画面が取得中のときに待つ動き（偽の問い合わせでだけ確認）・Windows 実機も NOT TESTED |
| TEST-EXTRACT-RUN | 2026-12-22 | 「抽出ロイド君で抽出」の結果の知らせ方・集める日・入力の検査。環境A（Linux・Python 3.13.18・tkinter なし、基準 main `53904e4`）で全テスト **675 passed・24 skipped・失敗 0**（xlrd の版が古くて落ちた test_real_1207.py は 2.0 以上を入れて流し直した分を含む）。画面のテストは環境B（Python 3.12・Tk・Xvfb）で画面に関わるファイルだけ流し 203 passed・2 skipped・失敗 0（stoppred を入れていない環境では test_runner_stops_after_failed_step が落ちる。変更の前の main でも同じで、PYTHONPATH を通すと通る）。新しい tests/test_extract_plan.py 15件 PASS（にせの抽出ロイド君 cli.py を本当に起動して集めるまで: 朝の分だけ無い→0・JAX なしと株価2銘柄→4・日の選びちがい・朝に足りない→1・抽出の失敗→1）。抽出ロイド君 `efe8d04` の写しで、JPX 上場銘柄一覧を取った後に内国株の対象が 3,707 → 45 銘柄に減ることを再現した（KI-24。通信なし・銘柄マスターの関数だけ）。NOT TESTED: Windows 実機・本物の抽出ロイド君との通し |
| TEST-TIMEOUT | 2026-12-22 | 抽出の打ち切り 240 分。環境A（Python 3.13.18・tkinter なし、基準 main `7048b5a`）で全テスト **676 passed・24 skipped・失敗 0**（新しい test_timeout_is_longer_than_full_batch を含む）。NOT TESTED: 本物の全銘柄の抽出（約130分は 2026-12-22 のログの 44 銘柄 85 秒から計算した目安） |
| TEST-NOREADY | 2026-12-23 | _READY の廃止。環境B（Linux・Python 3.12.3・Tk 8.6・Xvfb、基準 main `cb2546f`）で全テストを4つに分けて流し 688 passed・2 skipped・失敗 18。失敗は全部、テストがファイルを書いた直後に読ませていた（前は _READY で即読めた）ためで、テスト側を「書き終わってから時間がたった形」に直し、その6ファイルを流し直して 55 passed・失敗 0。写しで scripts/daily_predict.sh を実際に流した: 取得待ち・集めている途中 → 終了コード 1 で _DONE なし、集め終わり → 3 秒で _DONE、必須が無い → 待たずに 1、手で置いた直後（古い _READY あり）→ 1、そのまま待つ → 63 秒で自動で _DONE。メイン画面の入力カードの5つの状態を Xvfb で表示。200 フォルダの判定 5 ミリ秒。NOT TESTED: Windows 実機（daily_predict.bat・画面）・本物の抽出ロイド君からの取り込み |
| TEST-LIMITCALC | 2026-12-23 | JAX の値幅表が無い日の計算。環境B（Linux・Python 3.12・Tk・Xvfb、基準 main `5eb5f8f`、4並列）で全テスト **722 passed・2 skipped・失敗 2**。失敗した2件（test_bulk_boxes の test_runner_stops_after_failed_step・test_gui の test_monitor_tabs_detach_resize_and_drop）は並列をやめて PYTHONPATH を絶対パスにすると通る（変更前の main でも同じ条件で通る。4つの処理が1つの画面を取り合ったためとみられる）。新しい tests/test_limit_calc.py は全部 PASS。実データの突き合わせ（10/21〜12/7 の9日、各約4,180銘柄）: 基準値段が同じ銘柄の上限・下限は、値幅の拡大5件（計算で同じ値を出せた4件＋対象外の ETF 1件）と、対象外の低位株の下限（JAX 0.1円・東証1円、1日17〜21件）を除いて全部一致。基準値段の違いは配当落ち・分割・併合・最終気配で、終値がある銘柄では1日 0〜69 件。12/7 のデータで JAX を抜くと、20銘柄は順番まで同じ、対象は 3,561→3,543 銘柄（取引の無かった18銘柄が外れる）、信用度の積 0.704→0.676。設定の画面: チェックの表示と、外して保存すると計算が切れることを Xvfb で確認。NOT TESTED: Windows 実機・JAX が本当に無い日の通し・連続日が2以上の本物の「制限値幅の該当銘柄」（連続日1の実物だけ確認）・掛け率 0.96 の測り直し |
| TEST-KOYASHI | 2026-12-26 | 肥しの窓口から受け取る。環境A（Linux・Python 3.13.18・tkinter なし、基準 main `f1ce98d`、4並列）で全テスト **759 passed・25 skipped・失敗 0**（変更前は 733 passed・25 skipped）。画面は Linux・Python 3.12・Tk 9.0・Xvfb（1600×1000）で test_gui 21 passed、設定の窓を開いて「受け取り方」の行が出ることも見た（Xvfb の画面が 1280×1024 だと test_gui の1〜2件が落ちる。変更前の main でも同じ画面の大きさで落ちる）。本物の肥し（rxo-1-2-3/tamete v0.9.25 のサーバー・PostgreSQL 16）とつなぎ、合成データで、ファイルから集めたときと名前・中身・更新日時が 12 本とも同じ、予想も `generated_at` のほかは同じ。待っている途中と始める前に肥しを止めると、ファイルから集め直した。NOT TESTED: Windows 実機・本物の抽出データ |
| TEST-AUTOPILOT | 2026-12-26 | 統合自動運転。環境A（Linux・Python 3.12・tkinter なし、基準 main `92f42a4`、3並列）で全テスト **794 passed・25 skipped・失敗 0**（うち新しい test_autopilot 35件）。ほかに抽出ロイド君 `79f7fed`・erume `a0eb33a`・肥し `1a9804b`（PostgreSQL 16）の実コードの写しと見本データ（tests/synth.py、予想日 2026-12-08）で、寄り前・大引け後を最後まで通した。確かめたこと: ドライランは配信だけしない／erume が異常終了・緊急停止なら「要確認」で止まり retry では越えられない／resolve の後に1回だけ登録／運転の記録を消しても二重に登録しない／PostgreSQL を止めても予想は進み、動かし直すと3件とも入れ直す／予想の途中で強制終了しても続きから。偽物に替えた所: erume の 04_create_broadcast.mjs（エルメに触る所）・操作画面の応答。NOT TESTED: 抽出ロイド君の本物の取得（取得記録は見本）・エルメの承認と登録・Windows 実機（autopilot.bat） |
| TEST-LINK | 2026-12-26 | 4ツールの共通の受け渡し情報（link/1.0）。環境A（Linux・Python 3.13・tkinter なし、PR #104 の `72e3f75` に足した状態、4並列）で全テスト **815 passed・25 skipped・失敗 0**（うち新しい test_link 21件、test_autopilot 35件は変えずに合格）。変える前は 794 passed・25 skipped。確かめたこと: 既定では何も書かない／書くようにしても流すコマンドと順番は同じ／28項目に抜けも余分も無い／配信したか不明は UNKNOWN のままで再送しない／作り直しで前の版が残る／書けなくても運転は進む。すべて偽の4ツールと見本データ。NOT TESTED: 本物の4ツールを通した書き出し・Windows 実機・本物のデータ |
| TEST-REMAKE | 2026-12-26 | 統合自動運転の予想のやり直し（KI-48）。環境A（Linux・Python 3.13・tkinter なし、4並列）で全テスト **822 passed・25 skipped・失敗 0**（うち新しい7件は test_autopilot）。確かめたこと: 書き換わった予想で止まった後に作り直す／前の予想が残る／08:55 の後は predict・collect のどちらからやり直しても作り直さない／まだ出していない予想は締め切り後も出る（前と同じ）／先に配信登録されていれば作り直さず、書き換わった予想も受け入れない。偽の4ツールと見本データ。NOT TESTED: Windows 実機・本物のデータ |
| TEST-DAYREF | 2026-12-25 | 1日古いファイルで予想しない（KI-44）。Linux・Python 3.13（tkinter なし、4並列）で全テスト **743 passed, 25 skipped, 5 warnings**（skip は画面・フォント・Windows が要るもの）。実データ（利用者の日付フォルダ 12/16〜12/24 の7つ）: ①前の晩のまま流すと、前の版は1日前の相場で予想が出た。直した版は6日分で相場日の終値・値幅・夜間PTSを使った（残る 12/21 は前の版と同じ KI-45 で止まる）②翌日のフォルダの日報と FSA四本値_夜 を入れて正しい日のデータをそろえた4日分（12/16・18・22・23）は、前の版と予想・信用度が同じ③同じ4日で、JPXクオートでの代用は 80件中 80件、相場情報_夜 での代用は 80件中 74件が②と同じ銘柄④12/24 のフォルダからナイト・デイ・JPXクオート・銘柄ディレクトリ・相場情報_夜 を順に抜くと、代用か終了コード 2 になり、1日前の予想は出なかった。Windows 実機と画面は NOT TESTED | PASS（実機は NOT TESTED） |
| TEST-FOREIGN | 2026-12-25 | 空売り規制の一覧の外国株で止まらない（KI-45）。Linux・Python 3.13（tkinter なし、4並列）で全テスト **770 passed, 25 skipped, 5 warnings**（基準 main `3d466f2`、2026-12-27 に流した）。実データ（利用者の日付フォルダ7日分を翌日の予想として、直す前 `a72b392` と後で実行。12-21 は基準 main `3d466f2` でも確かめた）: 2026-12-21 は終了コード 5 → 4 で予想が出た。残り6日は predict.json が（作った時刻などを除いて）同じ。NOT TESTED: Windows 実機、画面 |
| TEST-FRESHNESS | 2026-12-26 | 古い・無いデータを予想に書く。Linux。画面以外の全テスト（Python 3.13、tkinter なし、3並列）**728 passed, 21 skipped**。画面のテスト（Python 3.12＋Xvfb）test_gui 21 passed を2回続けて。ただし `test_monitor_tabs_detach_resize_and_drop` はときどき落ちる（変更前の版でも3回中2回落ちたので、この変更が元ではない。未解決）。実データ（12/24 のフォルダ→12/25 の予想）: 変更前と選ぶ銘柄・predict.json の項目・data_quality が同じで、注意が2件増えた。指数・制限値幅・売買停止・空売り規制を 12/23 のものに替え、12/24 の TDnet と分売を外したフォルダ: 注意9件、どれも正しい。Windows 実機は NOT TESTED |
| TEST-RELEASE | 2026-12-27 | ☆の解除時刻。Linux・Python 3.13（画面なし）で全テスト 806 passed・25 skipped・失敗 0（3つに分けて流した）。抽出ロイド君（1分足を足した版）を本当に起動し、Yahoo の代わりの手元のサーバーから取って備考に入るところまで通した: 取れる2銘柄 PASS・データの無い銘柄と 429 は備考をそのままにして理由を warnings に残す PASS・2回目は取り直さない PASS。本物の Yahoo PASS: 12/18・12/21〜12/23 に☆だった13銘柄（のべ、日報から計算）すべてで時刻が出た（1〜28回。ストップに触れた値は日報と一致）。Yahoo の1分足は寄り付き・引けの約定が抜けることがあり、回数は1分足で数えた数。設定画面のチェック（入 → 切 → 保存）は仮の画面（Xvfb・Python 3.12）で PASS。Windows 実機は NOT TESTED |
| TEST-ERUMENOTE | 2026-12-26 | erume 向けの備考・重複。Linux・Python 3.13（画面なし）で全テスト 745 passed・25 skipped・失敗 0（2つに分けて流した。はじめ xlrd が無く 10 件失敗し、main でも同じ 10 件が失敗、入れて全部 PASS）。そのあと画像の備考の置き方だけ直し、関係する 13 ファイルを流し直して 158 passed・4 skipped。新しい項目の見張りのテストは直す前の main でも PASS（形が同じ）。12/24 の実データで main と比べ、20 銘柄は material 以外すべて同じ。erume（2026-12-13 の版）の from_predictor に、いちばん長い備考（一時S高・一時S安の両方＋34文字）の予想と答え合わせを読ませ、予想・結果の画像ができた。NOT TESTED: Windows 実機・今の版の erume |
| TEST-REL-0.4.0 | 2026-12-28 | 配布 0.4.0（`nakayoshikun_latest_20261228_0700.zip`）の前の確認。main `31d5e9a` の写しで全テスト: Linux・Python 3.12.3（Tk 8.6・Xvfb）。テストのファイルを3つに分けて同時に流し、**833 passed・2 skipped・1 failed**。落ちた test_gui.py の test_monitor_tabs_detach_resize_and_drop（切り離した窓の大きさ）は、単独で流し直すと成功した（同時に流したときの画面の遅れとみているが、原因は確かめていない）。そのあと版の行と資料だけを直し、資料のテストを流し直した（結果は PR の本文）。zip は `git archive` で作り、中身を確かめた（結果は PR の本文）。**NOT TESTED**: Windows 実機（RELEASE_CHECKLIST 3章すべて。KI-08）・Python 3.11 と 3.13・実データの取得・本物の抽出ロイド君との通し |
| TEST-REL-0.5.0 | 2026-12-28 | 一緒に起動・版の表示ほかの修正と、配布 0.5.0 の前の確認。Linux・Python 3.12・Xvfb で全テストを3つに分けて同時に流し、860 passed・2 skipped・2 failed。落ちた1件目 test_bulk_boxes の test_runner_stops_after_failed_step は、リポジトリを PYTHONPATH に通していない環境のせいで、main でも落ち、通すと PASS。2件目 test_gui の test_monitor_tabs_detach_resize_and_drop は結果が安定しない: 5回ずつ交互に流して、この版は1回 PASS・4回 FAIL、main は2回 PASS・3回 FAIL。前からの不安定とみているが、原因は確かめておらず、この PR の影響が無いとは言い切れない。新しいテストは test_peer_dirs_version 11件と、別の日の空売り規制を取り込みから取り直しの計画まで通す test_dayfolders 1件（全テストの後に足した。同じファイルの7件すべて PASS）。**NOT TESTED**: Windows 実機・本物の抽出ロイド君と erume の起動・実際の取り直し |
| TEST-STOP | 2026-12-28 | 起動・終了まわりの残り（KI-43・55・62・63）。Linux・Python 3.12・Xvfb で全テストを3つに分けて流し、**1052 passed・2 skipped・失敗 0**（main の #120・#104 まで取り込んだあと。そのあとの #123（資料だけ）と、画面が頼んだ配信の途中は閉じない直し（PR #124 から）は、関係する6ファイルで 66 passed・1 skipped）。test_gui の不安定だった1件は、CPU に負荷をかけて12回続けて PASS。main に入った #114 で終了コードが 0〜7 の8つに増えた分の期待値を 6 から 8 に直した。本物の抽出ロイド君（ba5deb2）・erume（30797f1）を Linux で動かして確認（つながりは T_N_E のまま）: 起動 PASS・配信のまねの途中の一括終了は 0.5.0 では処理ごと止まり、直した後は止めずに知らせる PASS・終わってから止める PASS・画面だけ開いて 1.2／1.8／3 秒後に止めても ✗ が出ず何も残らない PASS。**NOT TESTED**: Windows 実機・本物の配信の途中 |
| TEST-GAPFILL-BUSY | 2026-12-28 | gapfill の終了コード 3（取得中）と 9（版違い）を分けた。環境（Linux・Python 3.13.18・tkinter なし、基準 main `0dcf57e`）で tests/test_gapfill.py **17 passed**（足したテスト: 取得中なら丸ごと流し直さない・extract_only が 3 をそのまま返す）、全テスト **846 passed・25 skipped・失敗 0**。抽出ロイド君 zip 20261228_0700 の cli._run_and_print が取得中に fetchlock.BUSY_EXIT＝3 を返すこと、[gapfill.parts] の 23 本が MODES に合うことをコードで確かめた。**NOT TESTED**: Windows 実機・本物の抽出ロイド君が取得中のときの通し |
| TEST-REL-0.6.0 | 2026-12-28 | 配布 0.6.0（`nakayoshikun_latest_20261228_0915.zip`）の前の確認。main `6fe26a0` の写しで全テスト: Linux・Python 3.12.3（Tk 8.6・Xvfb）、テストのファイルを4つに分けて同時に流し **1053 passed・2 skipped・失敗 0**。統合自動運転は、setup・launcher・watch・trio・画面・scripts・setup.bat・start_all.bat・main.bat のどれからも呼ばれていないことと、配った設定の配信が forbid であることをコードで確かめた。版の行を直したあとの資料のテスト・zip の中身・起動と終了の結果は PR の本文。**NOT TESTED**: Windows 実機（KI-08）・Python 3.11 と 3.13・実データの取得・統合自動運転を本物の4ツールで流すこと |
| TEST-REL-0.6.1 | 2026-12-28 | 配布 0.6.1（`nakayoshikun_latest_20261228_0930.zip`）の前の確認。main `92969fc` の写しで全テスト: Linux・Python 3.12.3（Tk 8.6・Xvfb）、4つに分けて同時に流し **1057 passed・2 skipped・失敗 0**。版の行を直したあとの資料のテスト・zip の中身・起動と終了の結果は PR の本文。**NOT TESTED**: Windows 実機（KI-08）・Python 3.11 と 3.13・実データの取得 |
| TEST-REL-0.6.2 | 2026-12-28 | 配布 0.6.2（`nakayoshikun_latest_20261228_1100.zip`）の前の確認。main `9716d1f` の写しで全テスト: Linux・Python 3.12.3（Tk 8.6・Xvfb）、4つに分けて同時に流し **1068 passed・2 skipped・失敗 0**。版の行を直したあとの資料のテスト・zip の中身・起動と終了の結果は PR の本文。**NOT TESTED**: Windows 実機（KI-08）・Python 3.11 と 3.13・実データの取得・本物の朝の 相場情報_夜 |
| TEST-REL-0.6.3 | 2026-12-28 | 配布 0.6.3（`nakayoshikun_latest_20261228_1215.zip`）の前の確認。main `d607cb7` の写しで全テスト: Linux・Python 3.12.3（Tk 8.6・Xvfb）、4つに分けて同時に流し **1069 passed・2 skipped・失敗 0**。版の行を直したあとの資料のテスト・zip の中身・起動と終了の結果は PR の本文。Windows 実機は、#130 の修正と tests/test_gui.py 22件が合格（PR #130 の記録の引用）。**Windows 実機の全テストは確認中**（この行を書いた時点）。**NOT TESTED**: Python 3.11 と 3.13・実データの取得 |
| TEST-REL-0.7.0 | 2027-01-01 | 配布 0.7.0（`nakayoshikun_latest_20270101_0300.zip`）の前の確認。main `62f5749` の写しで全テスト: Linux・Python 3.12.3（Tk 8.6・Xvfb）、4つに分けて同時に流し **1087 passed・2 skipped・5 failed**。落ちた5件（tests/test_setup.py 4件・tests/test_trial_out.py 1件）は、2027年になって出たテストの日付の決め方の問題。直して2つのファイルを流し直し、全部合格。版の行を直したあとの資料のテスト・zip の中身・起動と終了の結果は PR の本文。**NOT TESTED**: Windows 実機（KI-08）・Python 3.11 と 3.13・実データの取得・本物の tvquote |
| TEST-STOPREC | 2026-12-28 | 記録の無い erume の一括終了（KI-64）。Linux・Xvfb・3並列で全テスト 1030 passed・25 skipped・失敗 0。直す前のコードでは足した4件が全部失敗。本物の erume（7fec6fb）でも、記録を消すと止めずに知らせ、記録を戻すと止まった。Windows 実機は NOT TESTED |

## 11. 総合テスト（指示書04、2026-12-23）

- 対象: main `5eb5f8f`（0.3.0＋PR #92・#93・#95）と、見つけた不具合を直した PR #96。
- やり方: リポジトリを写した別の場所（/tmp 以下）で実際に動かし、期待した結果と実際の結果を比べた。失敗は原因を調べて直し、同じ操作でもう一度流した。利用者の PC・実データには触っていない。
- 環境: Linux。Python 3.12.3（Tk 8.6・Xvfb の画面あり）・3.11.18・3.13.18（どちらも tkinter なし）。pandas 3.1.2・openpyxl 3.1.5・Pillow 13.0.0・xlrd 2.0.2。
- 入力: tests/synth.py の合成データ（2026-12-08・12-23）と、実データの見本 tests/fixtures/2026-12-07。合成データの予想は候補が少ないので、正常でも終了コード 4 になる。
- 「直した」は、前が FAIL、直したあとが PASS という意味。

### A・E. 単体テストと回帰テスト（全自動テスト）

| ID | 期待 | 実際 | 判定 |
|---|---|---|---|
| E-01 | 直す前の main で全テストが通る | 3.12＋画面: 706 passed・2 skipped・失敗 0。3.11 と 3.13: どちらも 672 passed・24 skipped・**8 failed**（tests/test_backtest_days.py。取り込んだ直後は見本のファイルが「書き込み中」と見なされる＝KI-34） | FAIL → 直した |
| E-02 | 直したあとの全テストが通る | 3.12＋画面: 737 passed・2 skipped・失敗 0。3.11: 710 passed・25 skipped・失敗 0。3.13: 710 passed・25 skipped・失敗 0（skip は画面・フォント・Windows が要るもの） | PASS |
| E-03 | PR #97（main `9058554`）を取り込んだあとも全テストが通る | 3.12＋画面: 755 passed・2 skipped・失敗 0。3.11 と 3.13: どちらも 728 passed・25 skipped・失敗 0。JAX の空売り規制が壊れた場合の期待は、#97 の決まり（東証の分があれば続ける）に合わせ、両方壊れたら止まることも足した | PASS |
| E-04 | Windows 実機の結果を受けて直したあと（KI-37・38・41）も全テストが通る | 全部を流すと 3.12＋画面: 759 passed・2 skipped・1 failed。3.11 と 3.13: どちらも 732 passed・25 skipped・1 failed。失敗は3つとも test_broken_store_toml_does_not_stop で、`--out` を変えた予想でデータベースへの保存の警告を見ていたため。いつもの `out/` で確かめる形に直し、そのファイルと tests/test_trial_out.py を3つの版で流し直して失敗 0（全部の流し直しはしていない。プログラムは変えていない） | FAIL → 直した |
| A-01 | 直した所ごとの再発防止テストが通る | tests/test_broken_inputs.py 30 件・test_backtest.py に 1 件を追加し、すべて passed。バックテストと診断の速さの2件は、直す前のコードで失敗することも確かめた | PASS |
| A-02 | 出力先を変えた試しの予想・答え合わせと、setup の動作確認が、データベース・T_N_E・台帳に触らない（KI-37・KI-38） | 新しい tests/test_trial_out.py 5 件が passed。直す前のコードでは試しの予想の件が落ち、setup の動作確認が 12/08 の表 12 個と画像 2 枚を書くことを確かめた。いつもの `out/` では今までどおり全部に書く | FAIL → 直した |
| A-02 | テストがどこまでコードを通すか（直す前に測定） | 行の 81%（24,670 行中）。通っていない主な所: gui/ai_settings.py・tools/build_reference.py・tools/plan_compose.py（0%）、gui/app.py は 73% | 参考 |

### B. 結合テスト

| ID | 期待 | 実際 | 判定 |
|---|---|---|---|
| B-01 | 実データの見本（12/07）で 予想 → 答え合わせ → 画像 → ファクトチェック → 予想タイプ → 書き出し が続けて通る | 予想 4（`--allow-missing`・`_DONE` あり）、ほかは 0。ファクトチェックは 20 銘柄で食い違いなし。CSV 18 本と Excel ができた（直す前の main で実施。直したあとは test_real_1207 で確認） | PASS |
| B-02 | SQLite に入れる・数える・戻すが合う | `store import` → `stats` → `restore` で、戻した 15 本が元と 1 バイトも違わない | PASS |
| B-03 | 自動読み込みが、置いたフォルダを見つけて最後まで進める | 12/23 のデータを置くと、3パターンの予想・`_DONE`・予想タイプが自動でできた | PASS |
| B-04 | 予想が出たら Webhook に届き、URL の鍵は記録に残らない | 手元の受け口に予想の文と中身が届いた。out/・logs/ に鍵は無い | PASS |
| B-05 | 本物の Discord・Slack・LINE に届く | 試していない（外へ送るため） | NOT TESTED |
| B-06 | 本物の抽出ロイド君・erume とつながる | この環境に本体が無い。無いときの表示（場所を直す案内）だけ確かめた。偽物での自動テストは通る | BLOCKED（実機の分は G） |
| B-07 | T_N_E のフォルダを作る・状態を出す | `tne setup`・`tne status` が通る | PASS |

### C. 総合テスト（画面 Xvfb で実際に開いて操作）

| ID | 期待 | 実際 | 判定 |
|---|---|---|---|
| C-01 | 初期設定と起動 | `setup.sh --no-schedule` が 0。一括起動で自動読み込みと画面が動いた | PASS |
| C-02 | 二重に起動しない | もう一度の一括起動・main.sh のどちらも2つ目を開かない（プロセスは2つのまま） | PASS |
| C-03 | 終了して何も残らず、また起動できる | 1.3 秒で両方が閉じ、残りなし。再起動も通る | PASS |
| C-04 | 強制終了のあと・固まった画面でも戻せる | kill -9 のあと「止まっている」と出て起動し直せる。固めた画面は 15 秒待って強制終了し、残りなし | PASS |
| C-05 | ログイン | 仲良し君にログインの仕組みは無い（1台の PC の中だけで動く） | 該当なし |
| C-06 | 「予想を出す」「結果を出す」 | 予想・`_DONE`・予想の画像（4.7 秒）、答え合わせ・`_JUDGED`・結果の画像（4.6 秒）ができ、一覧に 20 銘柄が出る。工程 0 個・処理中のもう一押しは案内だけ出る | PASS |
| C-07 | 登録・更新・削除（提供スペースの手直し） | 行の追加・文字の書き換え・行の削除・全部元に戻す、が表に出る。予想ファイルは 1 バイトも変わらない | PASS |
| C-08 | 検索（エラーコード） | 「休場日」で 2 件、無い言葉で 0 件、空で 46 件 | PASS |
| C-09 | 古いデータの削除・処理の中止 | 「いいえ」では消えず、「はい」で 60 日より前だけ消える。中止は 1.0 秒で止まり、子のプロセスも残らない | PASS |
| C-10 | データ出力・設定・ほかの窓 | 一括ダウンロードで Excel、設定の保存、予想タイプ・的中記号・カレンダーの窓が開く。画面の裏の例外は 0 件 | PASS |
| C-11 | メニュー「バックテスト（直近20営業日）」 | 前: 「入力フォルダがありません: …2026-11-09」で止まり結果なし（KI-32）。後: 最後まで流れ、飛ばした日と理由が残る | FAIL → 直した |
| C-12 | メニューのほかの処理 | 運用チェック（この環境の足りない物を正しく ✗）・入力の検査・ファクトチェック・休場日の確認・予想タイプ・較正・銘柄探しが最後まで流れる | PASS |
| C-13 | 画面を手とマウスで触った使い心地 | 台本からボタンを押した。人の目と手では確かめていない | NOT TESTED |

### D. 異常系テスト（直す前に 209 通り、直したあとに同じものを流し直し）

| ID | 項目 | 期待 | 実際 | 判定 |
|---|---|---|---|---|
| D-01 | 壊れた入力 | 推奨なら続け、必須なら原因を出して止まる | 前: 1本でも壊れると「想定外のエラー」で全部止まる（KI-26）。後: 推奨は続いて `_DONE`、必須はファイル名と対処 | FAIL → 直した |
| D-02 | 銘柄数の誤り | 断る | 前: `--n -5` で空の予想に `_DONE`（KI-27）。後: 終了コード 1・何も書かない | FAIL → 直した |
| D-03 | 設定の誤り | 予想を止めない・どのファイルか出す | 前: 保存・通知の設定で止まる（KI-28）。後: 警告にして続く | FAIL → 直した |
| D-04 | 日付・期間・番号の誤り | 書き方を案内し 1 | 前: 「想定外」や、何もせず 0（KI-29）。後: 案内して 1 | FAIL → 直した |
| D-05 | 大量データ | 終わる・結果が同じ | 32 万行の表を3つ（36 MB）と無関係なファイル 1,500 本。前: 診断が 8 分たっても終わらない（KI-33）。後: 全体で 22 秒・メモリ 485 MB、銘柄と確度は通常のデータと同じ | FAIL → 直した |
| D-06 | データベース（壊れた・場所が作れない・ほかが掴んでいる） | 予想は出る | 出る。掴まれているときは約 34 秒待つ（KI-35） | PASS |
| D-07 | 空データ（フォルダなし・空・0 バイト・見出しだけ） | 理由を出して止まる | 終了コード 1 か 5。`_DONE` なし | PASS |
| D-08 | 重複（同じファイル2つ・同じ行） | 1つとして扱う | 予想は通常と同じように出る | PASS |
| D-09 | 値が数字でない | 使わず止まる | 終了コード 5 と修復プロンプト | PASS |
| D-10 | 通信の切断・時間切れ・相手の停止 | 予想は出る | 通知の拒否・無応答・名前が引けない、のどれでも予想と `_DONE` は出る。休場日は計算に切り替わる。ローカルAI の停止は案内が出る | PASS |
| D-11 | 権限なし・読み取り専用・空き容量なし | 対処を出して止まる | 終了コード 1・`_DONE` なし。前は対処が出なかった（KI-29） | FAIL → 直した |
| D-12 | 休場日・遠い年 | 何もしない | 終了コード 3。2035 年は休場日の表が無いことを案内 | PASS |

### F. セキュリティテスト

| ID | 期待 | 実際 | 判定 |
|---|---|---|---|
| F-01 | 認証・権限・外からの不正アクセス | 開くポートもログインも無い（health と、コードに待ち受けが無いことで確認） | 該当なし |
| F-02 | 的中記号の式で、コードの実行や暴走ができない | 6 通りのコード実行は全部断る。`9**9**9**9`・`"a"*10**10` は前は固まった（KI-30） | FAIL → 直した |
| F-03 | 秘密がログに出ない | 前: Webhook の URL・`Bearer`・`https://` の無い通知 URL が残る（KI-28・31）。後: 伏せる | FAIL → 直した |
| F-04 | 悪い zip を展開しない | フォルダの外を指す名前・大きすぎる zip は断る。名前「.」は前は例外（KI-30） | FAIL → 直した |
| F-05 | Excel を開いたとき勝手に式が動かない | 前: 「=」で始まる銘柄名が式になる（KI-31）。後: 文字として入る | FAIL → 直した |
| F-06 | Git に秘密が入っていない | 全ファイルと履歴を Webhook の URL・トークン・パスワードの形で探し、無し | PASS |
| F-07 | 専門の脆弱性診断 | していない | NOT TESTED |

### G. 動作環境テスト

| ID | 期待 | 実際 | 判定 |
|---|---|---|---|
| G-01 | Python 3.11・3.12・3.13 で動く | E-02 のとおり | PASS |
| G-02 | 仮想環境とライブラリの過不足が分かる | `launcher deps` は「そろっている」。`.venv` が無いと main.sh が原因と対処を出して 1 | PASS |
| G-03 | Node.js | 仲良し君は使わない（erume だけが使う） | 該当なし |
| G-04 | BAT の形（6本） | すべて UTF-8・CRLF・chcp 65001 | PASS |
| G-05 | 設定が壊れているとき・画面が無いとき | 起動せず、ファイル名と対処・原因を出す | PASS |
| G-06 | **Windows 実機**の setup.bat・start_all.bat・stop_all.bat・health_check.bat | 利用者の PC（DESKTOP-HDPO2P7）で、セットアップ・一括起動・二重起動防止・稼働チェック 問題なし・一括終了（残りなし）・再起動。main（PR #93 まで 2026-12-22、PR #95 は 2026-12-23）と中身が一致。同じプロジェクトの別スレッドが実機で行った記録による | PASS（別スレッドの記録） |
| G-07 | **Windows 実機**の自動実行 | 「答え合わせ」のタスクの結果 0。12/23 朝 6:00 の予想も起動した | PASS（別スレッドの記録） |
| G-08 | **Windows 実機**の 12/23 朝の予想の中身 | 終了コード 1。必須の値幅表（JAX の全銘柄表）が無い。相手のサイトが HTTP 403 で断り、12/14 を最後に取れていない（KI-25）。止まり方は決まりどおりで、仲良し君の見落としではない | FAIL（外の理由。PR #97 で値幅を計算して予想を出すようにした。実データのコピーで流し直した結果は W-11） |
| G-09 | **Windows 実機**の全テスト | PR #95 の分は実施中で、まだ結果が無い。2026-12-22 に関係するテスト 55 件は passed | 後で実施（W-02） |
| G-10 | **Windows 実機**のショートカット・main.bat・monitor.bat・T_N_E・erume への配信・この PR の修正 | 記録が無い | 一部を W で確認。ショートカット・erume への配信・この PR の修正は NOT TESTED |

### W. Windows 実機の結果（別スレッドの記録、2026-12-23）

同じプロジェクトの別スレッドが利用者の PC で行った記録を写した。このスレッドでは実機に触っていない。Windows 11 Pro 10.0.26300・Python 3.13.17・Tk 8.6.15・画面2枚（2枚目は左、X=-1920）。**どれも PR #96 が入っていない版**での結果。

| ID | 確かめたこと（版） | 実際 | 判定 |
|---|---|---|---|
| W-01 | setup.bat・start_all.bat・二重起動防止・health_check.bat（12/22 `7048b5a`、12/23 `cb2546f`・`5eb5f8f`・`9058554`） | どの版でも成功 | PASS |
| W-02 | 全テスト（12/23 `9058554`） | 721 passed・3 skipped・**1 failed**（2枚画面のテスト＝KI-41）。ほかに test_main_window_vertical_scrollbar は 2 分で終わらず外した（KI-42） | FAIL（KI-41 はテストを直した。実機での流し直しはまだ） |
| W-03 | stop_all.bat --no-trio（12/22 `7048b5a`、12/23 `5eb5f8f`・`9058554`） | 残ったプロセス 0 | PASS |
| W-04 | 再起動（12/22 `7048b5a`） | 成功 | PASS |
| W-05 | stop_all.bat で3アプリとも止める（12/15・PR #81 の版） | 成功。以後の版では試していない | PASS（古い版） |
| W-06 | main.bat で .venv が無いときのエラー表示と一時停止（12/15・PR #81 の版） | 成功。以後の版では試していない | PASS（古い版） |
| W-07 | monitor.bat を二重に開かない（12/15・PR #81 の版） | 成功。以後の版では試していない | PASS（古い版） |
| W-08 | タスク スケジューラ | 4つの登録は成功。「答え合わせ」の手動実行は結果 0（12/22）。「予想」は 12/23 6:00 に動き結果 1（値幅表が無い＝KI-25） | 登録・答え合わせ PASS／予想の中身 FAIL |
| W-09 | T_N_E の受け渡し | `抽出ロイド君out\Raw\2026-12-22原本` から読み、`仲良し君out` に 27 タイプ分を書いた | PASS |
| W-10 | 3アプリ一緒の起動 | 12/15 に起動・停止・自分が起動したものだけ止めることを確認。12/22・12/23 は起動済みを見つけ、二重に起動しない。起動の数秒後に止めたときの数え違いは KI-43 | PASS（まれな不具合あり） |
| W-11 | PR #97 の予想（12/23 朝の実データのコピー） | 最後まで流れて終了コード 4、S高 6 銘柄（JPX株価が 6 銘柄しか無い＝KI-40）。値幅表の代用の文は画面の計算を直接呼んで確かめ、画面は開いていない | PASS（画面は NOT TESTED） |
| W-12 | `--out` を変えた試しの予想が本番の記録に触らない | データベースと T_N_E の提供画像に書いた（KI-37） | FAIL → 直した（実機での流し直しはまだ） |
| W-13 | 本物の抽出ロイド君に足りない分を頼む（12/23 朝） | batch_stop_pre の jax・jpts を自動で頼み、終了コード 0・29 秒。JAX は HTTP 403 で取れていない。6:00 の予想は夜からの一括取得を待って 7:30 に出た（KI-39） | 頼む動き PASS／JAX の取得 FAIL（外の理由）／時刻 FAIL |
| W-14 | デスクトップのショートカット | 試していない | NOT TESTED |

### 資料の整合性の確認（指示書06）

| ID | 確かめたこと | 結果 |
|---|---|---|
| C-15 | docs/ と README.md のリンク（.md と説明書の HTML） | 361 本。切れているのは前からの KI-17 の画像 1 本だけ |
| C-16 | Git の全ファイルが FILE_REFERENCE.md にあるか・行数 | 無かった tests/test_erume_settings.py と新しい tests/test_broken_inputs.py を足し、Python の行数をいまの値にそろえた |
| C-17 | コマンド 34 個と引数が TECHNICAL_REFERENCE.md と合うか | 無かった erume・erume-settings・trio を足した。引数の食い違いは無し |
| C-18 | 版（VERSION・pyproject・`__version__`・説明書） | 4か所とも 0.3.0。docs/README.md だけ 0.1.0 のままだったので直した |
| C-19 | 設定ファイル・依存ライブラリ・SQLite の表 19 個 | CONFIGURATION・DEPENDENCIES・DATABASE に全部ある |
| C-20 | 変更と資料の対応 | PROJECT_RULES 1章の表で確かめ、直した・直さなかった理由を CHANGE_IMPACT.md に書いた |
| TEST-C200 | 2026-12-27 | 統合自動運転を承認済みの設計に合わせた。環境A（Linux・Python 3.13・4並列、PR #106 の上）で全テスト **886 passed・25 skipped・失敗 0**。受け渡しの記録の形は、自分の検証のほかに `jsonschema`（Draft 2020-12）でも確かめた。**4ツールの実コードをつないだ総合テスト**（抽出ロイド君の出力は見本データ、エルメは erume の模擬サーバー、肥しは試験用の PostgreSQL）: ①配信禁止で最後まで流れ、模擬エルメに何も作らない ②肥しが止まっていても予想と準備は進み、戻ったら写しから入る ③毎回承認で、寄り前と大引け後の配信登録が1件ずつできる。もう一度流しても増えない ④予想の途中で強制終了しても続きから流れ、登録は1件だけ ⑤予約の時刻のあと「送信を確認」になる ⑥肥しに入ったファイルは、写しと全部一致（寄り前 14・25・4 件、大引け後 13・31・4 件）。整合性15項目は「宛先と人数」の不明（KI-61）のほか全部 OK。⑦大引け後の運転で predict.json は変わらない ⑧運転の記録を肥しに2回入れても増えない。大引け後は時計とファイルの日時を試験用にずらした。NOT TESTED: Windows 実機・本物の取得・本物のエルメ・本物のデータ・5営業日の再供給の比較・条件付き完全自動 |

## 12. 統合自動運転の準備（2026-12-27、Linux・Python 3.11・合成データだけ）

| 何を | 結果 |
|---|---|
| N-04・N-08・N-09（前の版・9つの指標・証拠） | PASS: 全テスト 799 件合格・25 件は飛ばし。残り 2 件は、足した項目とフォルダに合わせてテストを直し、合格。3回出し直して前の2回がバイト単位で残る・☆で逆に終わった銘柄が「方向は外れ、到達は成功」・今までの項目の値は同じ |
| Windows 実機・本物のデータ・肥しと erume をつないだ動作 | NOT TESTED |
| N-10（1度に1つ・運転の札） | PASS（全テスト 810 件合格・25 件は飛ばし）: 別プロセスで同時に始めて1つだけ動く・途中で落ちても鍵が残らない・札があれば予約 0 回、無ければ 1 回（sh と見張り）。test_run_once。BAT は文字コードと形のテストだけで、Windows での実行は NOT TESTED |
| N-05（過去の日足の補完） | PASS: 当日と「途中の値がある日」は入らない・元のファイルは1バイトも変わらない・無い／壊れた／形式 2.0 のファイルでは予想タイプの結果がオフのときと同じ・あとから来た本物で置き換わる。test_handoff。本物の受け渡しファイルでは NOT TESTED |
| N-07（取組比率の単位、調査だけ） | 2026-12-07 の実ファイル（333 行）で確かめた。KI-60 |
| N-06（自動の控え） | PASS: 別のフォルダへ戻して件数と SHA-256 が一致・データベースを開いて書いている途中でも写せる・途中の失敗と空き不足で前の控えが残る・空になったデータの控えを 25 回取っても良い控えが残る。test_backup。Windows 実機と本物の大きさのデータベースは NOT TESTED |
| KI-39（朝の待ちの合計の上限。2026-12-28） | 全テストを4つに分けて同時に流し 876 件合格（main の #118・#119 を取り込んだ後は 904 件合格）・2 件は飛ばし・失敗 1。失敗は test_gui の test_monitor_tabs_detach_resize_and_drop で、変更前の main（0dcf57e）でも同じ環境で3回とも落ちる。足した test_wait_limit 6件は PASS（取得中のままの朝は 90 分 → 30 分・手が空いていれば 20 分で頼む・断られても残りを待つ・待たないときは前と同じ）。Windows 実機・daily_predict.bat の実走・本物の抽出ロイド君は NOT TESTED |

## 13. 答え合わせの ◎ の数え漏れ（KI-36、2026-12-28 JST、Linux・Python 3.12・tkinter と xvfb あり）

| 何を | 結果 |
|---|---|
| 実際の日報16日分（見本9日＋12/16〜12/24 に集めた7日分）の 130,476 件で、前と今の ◎ を比べる | PASS: 114 件 → 118 件。増えたのは 3778・4994・212A・674A の4件だけで、どれも高値＝終値＝切り上げた値段。S安は変化なし |
| 足したテスト tests/test_ticks.py（呼値の全段・実例・端数なし・値幅拡大・S安・値なし。3か所の判定が一致） | PASS |
| 全テスト | 896 件合格・2 件は飛ばし・1 件失敗。失敗は test_gui.py の test_monitor_tabs_detach_resize_and_drop（下の欄の高さ。この変更を外した main でも落ちることがある。別の PR で直す） |
| Windows 実機 | NOT TESTED |

## 14. 取組比率の単位（KI-60、2026-12-28 JST、Linux・Python 3.13・tkinter なし）

| 何を | 結果 |
|---|---|
| 足したテスト tests/test_margin_ratio.py（本物の 2026-12-07 の表で％を倍に直す・列が無い表や倍で書かれた表・1週間保有の点の向き・前の版が貯めた行） | PASS |
| 見本 2026-12-07 の入力で 12/08 の予想を、前と後の版で出して比べる | PASS: 翌日のストップ高・安は 20 銘柄・理由・確度とも同じ（違うのは作成時刻だけ）。1週間保有の 10 銘柄も、この日は同じ |
| 全テスト | PASS: 1,026 件合格・25 件は飛ばし（多くは tkinter が無いため）・失敗なし（#104 まで入った main の上） |
| Windows 実機・本物の貯まったデータベース | NOT TESTED |

## 15. 朝の 相場情報_夜（KI-65、2026-12-28 JST、Linux・Python 3.13・tkinter なし）

| 何を | 結果 |
|---|---|
| 足したテスト tests/test_collect_board.py（集めて使う・取り直しの印つき・確定分があれば使わない・別の日の値は使わず止まる・collect 以外のフォルダでは予想日の日付のものを使わない・締め切り後と答え合わせでは集めない） | PASS |
| 全テスト | PASS: 1,041 件合格・25 件は飛ばし（多くは tkinter が無いため）・失敗なし |
| 本物の朝のデータ・Windows 実機 | NOT TESTED |

## 16. 使うファイルとシートの指定（2026-12-29 JST、Linux・Python 3.12・tkinter と xvfb あり）

| 何を | 結果 |
|---|---|
| 足したテスト tests/test_inputspec.py（10件） | PASS |
| 全テスト | 1,078 件合格・2 件は飛ばし・1 件失敗。失敗は test_gui.py の test_monitor_tabs_detach_resize_and_drop（下の欄の高さ。13章と同じもの）。1件だけで流すと、この変更でも main でも通る。そのあとタブのボタンの位置だけを直し、test_inputspec・test_gui・test_extractor_link を流し直して PASS |
| 画面（仮想の画面で開いて目で確認） | PASS |
| Windows 実機・本物の抽出ロイド君からの取得 | NOT TESTED |

## 17. 説明書（2026-12-31 に受け取った版）との突き合わせ・1分足の取り違え（Linux・Python 3.13・tkinter なし）

| 何を | 結果 |
|---|---|
| 直す前に、1分足の CSV を置いて東証の空売り規制を抜いた見本のデータで予想 | FAIL（1分足の3銘柄を空売り規制として読んだ。KI-67） |
| 足したテスト tests/test_extractor_list_1231.py（7件） | PASS |
| 全テスト（4つに分けて同時に流した） | 1,057 件合格・26 件は飛ばし・1 件失敗。失敗は test_gui.py の test_main_window_vertical_scrollbar で、この環境に tkinter が無いため |
| 画面・Windows 実機・本物の `yminute`・`tvall`・`tvfx` の出力 | NOT TESTED |

## 18. TradingView の当日の4本値を読む（Linux・Python 3.13・tkinter なし）

| 何を | 結果 |
|---|---|
| 足したテスト tests/test_tvquote.py（6件） | PASS |
| 同じ相場日（12/24）の値を2とおりに作って 12/25 の予想を比べた（全銘柄を JPX株価の形・売買代金は本当の値／TradingView の CSV と少しの JSON・売買代金は見積もり） | PASS: 翌日のストップの20銘柄は順位まで同じ。1週間保有は同じ10銘柄で、9位と10位だけ入れ替わった（売買代金の見積もりのため） |
| 全テスト（4つに分けて同時に流した） | 1,063 件合格・26 件は飛ばし・1 件失敗。失敗は test_gui.py の test_main_window_vertical_scrollbar で、この環境に tkinter が無いため（17章と同じもの） |
| 本物の JPX株価情報と TradingView を混ぜた1日の運転・Windows 実機 | NOT TESTED |
