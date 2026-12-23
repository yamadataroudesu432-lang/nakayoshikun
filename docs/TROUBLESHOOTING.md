# トラブル対応（TROUBLESHOOTING）

まず次の2つで原因を見る。どちらも何も書き換えない（health_check は足りないフォルダだけ作る）。
- `health_check.bat`（`--full` で運用チェックも）… Python・.venv・ライブラリ・設定・動いているか・つなぐ先
- メイン画面 保守 →「運用チェック」（`python -m stoppred doctor`）… 直近5営業日の取得時刻・予想と答え合わせ・erume への知らせ

エラーコードの意味と対処はメイン画面のタブ「エラーコード」か `python -m stoppred codes <コードや言葉>`（終了コード0〜5・画面の -1/127・E01〜E21・D-種類・B-名前-番号）。

## 起動・セットアップ

| 症状 | 主な原因 | 対処 | どこに記録 |
|---|---|---|---|
| setup.bat で「Python を自動で入れられませんでした」 | winget が無い・ネットが無い | python.org から Python 3.12 を入れ「Add python.exe to PATH」に印 → もう一度 setup.bat | 画面 |
| 「ライブラリを入れられませんでした」 | ネットにつながっていない | つないでからもう一度 setup.bat（足りない分だけ入れる） | 画面・out/setup.log |
| start_all.bat で「まだ初期設定がされていません（.venv がありません）」 | setup.bat を流していない | setup.bat をダブルクリック | logs/launcher.log |
| メイン画面が開かない | tkinter が無い、ほか | main.bat が原因を表示。tkinter が無ければ python.org の Python を「tcl/tk and IDLE」付きで入れ直し、.venv を消して setup.bat | out/gui_error.log・logs/gui.out.log |
| 起動して4秒以内に落ちた | Python のエラー | start_all が `logs/<名前>.out.log` の最後を表示する | logs/watch.out.log・logs/gui.out.log |
| 「メイン画面はもう開いています（PID …）。2つ目は開きません」と出る | もう1つの画面が開いているが、3秒たっても前に出てこない（固まっている・別の画面の裏で最小化できない、など） | 開いている画面を探す。見つからなければ stop_all.bat で閉じてから開き直す（2026-12-13 から、どこから開いても画面は1つだけ。KI-15） | logs/run/gui.json（開いている画面の PID） |
| デスクトップの「仲良し君」ができない | PowerShell の制限など | setup の表示の原因と対処を見る。ツール → デスクトップにメイン画面のショートカットを作る でやり直せる | logs/launcher.log |
| 「ドラッグ＆ドロップできない」 | tkinterdnd2 が無い | setup.bat をもう一度（無いときだけ入れる）。クリックで選ぶ形でも使える | — |

## 予想・答え合わせ

| 症状（終了コード） | 主な原因 | 対処 |
|---|---|---|
| 1: 必須ファイルが無い・壊れている・まだ集め終わっていない | 前営業日の夜間PTSがまだ出ていない、など | 「足りないデータ」タブで取得元を見て取り直す。急ぐなら「足りなくても代用して予想する」 |
| 2: 日付照合に失敗 | 別の営業日のファイルが混ざった（PTS のファイル名の日付が前営業日でない等） | 正しい日のファイルに差し替える |
| 3: 休場日 | 土日祝・年末年始 | 何もしなくてよい |
| 4: 候補不足 | 条件に合う銘柄が10未満（参考で補った20銘柄は出ている） | 参考の行を確かめる |
| 「抽出ロイド君で抽出」が 4（⚠）で終わる | 取れた分は集めたが、取りにいったのに取れていないものがある（相手のサイトが HTTP 403 で断ったなど）・JPX株価の銘柄が少ない | 実行中ログの ⚠ の行を見る。403 はすぐ取り直さず翌朝の取得を待つ。株価が数十銘柄なら KI-24 |
| 5: 入力のレイアウト不一致 | 取得元の表の列名が変わった | `status.json` の列名を見て `config/layouts/` に別名を足す。「入力の検査」と `out/errors/<日付>/一覧.md` の修復プロンプト |
| .ods が読めない | odfpy が入っていない（任意の依存。setup は入れない） | xlsx か csv を使う。または `.venv` の `python -m pip install -e ".[ods]"` |
| 予想は書いたのに erume が配信しない | 信用度が `min_confidence` 未満で `_DONE` を置かなかった | `status.json` の `held` と run.log を見る |
| すぐ配信（[notify]）が届かない | URL が無い・送り先の設定 | `out/<日付>/<パターン>/notify.json` と run.log。URL は環境変数か outputs.local.toml |
| 「アクセスが拒否されました」 | Excel で predict.xlsx や入力・holidays.csv を開いたまま | Excel を閉じてやり直す |

## 自動実行

| 症状 | 確かめるところ | 対処 |
|---|---|---|
| 朝に予想ができていない | `out/daily.log`・メイン画面「自動実行の記録」・運用チェック | PC が寝ていなかったか、タスク スケジューラの「仲良し君 予想」。時刻は config/setup.toml、変えたら setup.bat |
| 夜の答え合わせが遅い | 抽出ロイド君「大引け後」の終わる時刻（最大 22:20 まで待つ） | 運用チェックの ⚠ を見る |
| 自動読み込みが動いていない | health_check の「自動読み込み」・out/watch.log | start_all.bat。ずっと止めるなら watch.toml の enabled=false |
| 自動読み込みが固まっている | health_check が「固まっていないか」を見る | stop_all.bat → start_all.bat |

## 抽出ロイド君・erume

| 症状 | 対処 |
|---|---|
| 抽出ロイド君が見つからない | 設定 → 抽出ロイド君 の「PC の中から探す」「ドライブ全体を深く探す」、または setup.bat にフォルダをドラッグ＆ドロップ |
| 取得記録（output/manifest）が無い | 抽出ロイド君を取得記録つきの版にする・output の場所を確かめる |
| つながり表示が「つながっていない」 | 設定 → つながり でフォルダを直す（`python -m stoppred links`） |
| 予想の前に「前日／当日のファイルが無い」と出る | `python -m stoppred daycheck --date <予想日>` で足りないファイル名を見る。抽出ロイド君で取り直すか、`data/raw/<予想日>/` に置く。予想そのものは止まらない（足りない必須があれば終了コード1） |
| T_N_E に画像・予想タイプのフォルダができない | `python -m stoppred tne` で場所と「使っているか」を見る。T_N_E のフォルダが無いと何もしない（「設定 → 保存先（T_N_E）」の「セット」で作る）。`[tne] enabled`・`save_images`・`save_types` が false でないか。書けないときは理由（OneDrive の同期中・ほかのアプリが使用中など）が出る |
| 見守りモニターで抽出ロイド君が「止まっている」のに動いている | 抽出ロイド君の run/server.json（本体が起動時に書く）と、その PID が生きているかで見ている。古い版で run/server.json が無いなら `[appmonitor] extractor_port` にポート（既定 5000）を書く。フォルダの場所は「設定 → つながり」（右の欄の「見ている場所」に出る）。`python -m stoppred appmonitor --once` で1回だけ読んで原因を見る |
| 見守りモニターで erume が「今日の配信はまだ」のまま | erume の logs/daily/<日付>_<種類>.log（daily.mjs が書く）を見ている。手で deliver.mjs だけを流したときはこのログが無いので出ない。18 時間より古いログは見ない |
| 抽出ロイド君・erume を起動しても仲良し君が一緒に起動しない | 抽出ロイド君・erume から起動したときに合わせるのは、仲良し君の自動読み込み（ログオン時のタスク）が動いている間だけ。`health_check.bat` の「3アプリを一緒に起動」の行で、フォルダ・起動の入口・自動読み込みを確かめる。仲良し君から起動すれば3つとも起動する。結果は logs/launcher.log と logs/trio.out.log |
| 一緒に起動で「erume のポート 5152 を別のソフトが使っている」 | 5152 で erume ではないソフトが動いている（erume の /api/status が答えない）。そのソフトを止めるか、`[trio] erume_port` と erume の `--port` を同じ別の番号にする。ここからは止めない |
| 一緒に起動で「起動の入口が無い」「応答しない」 | 抽出ロイド君は start_all.bat か 起動.bat、erume は 起動セットアップ.bat を探す。無ければ「設定 → つながり」でフォルダを直す。応答しないときは相手の窓（erume はタスクバーで最小化）と、抽出ロイド君の logs/launcher.log・erume の logs/bootstrap_log.txt に原因が出ている |
| 抽出ロイド君の日付フォルダを読まない | 「設定 → 抽出ロイド君」の日付フォルダのチェック（`[folders] enabled`）。見るのは data・output の下の、前営業日と当日の日付の名前のフォルダだけ（深さ4段まで） |
