# 仲良し君（stop_predictor）取扱説明書

翌営業日にストップ高になりそうな10銘柄・ストップ安になりそうな10銘柄を、AI を使わず決定的な計算だけで出すツール。
同じ入力からは必ず同じ20銘柄が出る。設計の全体は [docs/設計書.md](docs/設計書.md)（第10章がこの説明書の元）。
説明書・リファレンス・仕様を1つにまとめた HTML 版は [docs/manual/index.html](docs/manual/index.html)（ブラウザで開く。上のタブで概要・ガイド・リファレンス・仕様・サポートを切り替え、検索もできる。メイン画面の「取扱説明書（ブラウザ）」からも開ける。この README を変えたら一緒に直す）。

コマンドを使わない人向けの手順書は [docs/guide/index.html](docs/guide/index.html)（操作ガイド。メイン画面の「ヘルプ」→「操作ガイド」からも開ける。章は `<section>` を1つ貼れば目次まで自動で増える）。

管理資料（機能一覧・全ファイルの台帳・既知の問題・動作検証の結果・変更のたびに直す資料のルールなど）は [docs/README.md](docs/README.md) から開く。

毎日やることは「データを日付フォルダに置く → predict を実行 → 大引け後に judge を実行」の3つだけ。
抽出ロイド君（extractor-droid-no1）と同じ PC で動かすなら、データを置く手間は `collect` がやる（2章・7章）。
コマンドを打たずに、ボタンで流して状態と結果を目で確かめるなら、メイン画面 `main.bat` をダブルクリックする（2章の最初）。

## 1. 初回の準備（一括セットアップ）

初期設定は1回のダブルクリックで全部終わる。何度実行してもよい（足りない分だけ足し、自動実行は登録し直す）。

| PC | やること |
| --- | --- |
| Windows | このフォルダの `setup.bat` をダブルクリック（初回は3〜10分。終わるまでウィンドウを閉じない）。「Windows によって PC が保護されました」と出たら「詳細情報」→「実行」 |
| macOS | `setup.command` をダブルクリック（初回は右クリック →「開く」） |
| Linux | `bash setup.sh` |

setup がやること（結果は画面と `out/setup.log` に出る。✗ が無ければ完了）:

1. Python 3.11 以上を探す。Windows で見つからなければ winget で Python 3.12 を入れる。
2. `.venv`（このフォルダ専用の Python 環境）を作り、足りないときだけ `pip install -e ".[dev]"`（pandas・openpyxl・xlrd・Pillow・pytest。入っている物はアップグレード・入れ直ししない）。
3. `data/raw/`・`data/history/`・`out/` を作る。
4. 休場日カレンダー `config/holidays.csv` に今年と来年を入れる（`python -m stoppred calendar`。下の「休場日カレンダー」）。
5. 抽出ロイド君の `output` フォルダを探す。`config/collect.toml` の場所（既定は隣の `../extractor-droid-no1/output`）に無ければ、
   1つ上・ホーム・デスクトップ・ドキュメント・ダウンロード・C:\ 直下から `extractor-droid-no1…` などの名前のフォルダを探し、
   見つけた場所を `config/collect.local.toml`（この PC だけの設定。git に入れない）に書く。
   見つからないときは、抽出ロイド君のフォルダを `setup.bat` の上にドラッグ＆ドロップすると、そこを使う。
6. 毎日の自動実行を登録する（7章）。Windows はタスク スケジューラに「仲良し君 予想」平日 6:00・「仲良し君 答え合わせ」平日 19:00・
   「仲良し君 較正」土曜 9:00。スリープ中なら起こし、止まっていた時刻の分は次に起動したときに流す。macOS / Linux は crontab。
   時刻は `config/setup.toml` で変え、setup をもう一度実行すると登録し直す。
7. 動作確認として、合成データで predict を1回流す（`--test` を付けると `python -m pytest` も）。
8. Windows はデスクトップに「仲良し君」のショートカット（メイン画面を開く）を作り、最後にメイン画面（2章）を開く。
   setup の黒いウィンドウは閉じてよい（メイン画面は開いたまま）。開かないようにするなら `config/setup.toml` の `[gui]` か `setup --no-open`。

次からは、デスクトップの「仲良し君」か `main.bat`（macOS は `main.command`、Linux は `bash main.sh`）をダブルクリックするとメイン画面が開く。

自動実行を消すときは `.venv\Scripts\python -m stoppred setup --unschedule`（macOS / Linux は `.venv/bin/python …`）。
手でやる場合は `pip install -e ".[dev]"` → `python -m stoppred calendar` → `python -m pytest` で同じ状態になる（自動実行の登録は7章）。

### 一括起動・一括終了・稼働チェック（`start_all.bat`・`stop_all.bat`・`health_check.bat`）

| ファイル | 中身 |
| --- | --- |
| `setup.bat` | 初回だけ。Python・`.venv`・足りないライブラリだけ入れる（入っている物はアップグレードしない）→ `python -m stoppred setup` |
| `start_all.bat` | 起動の前の確認（Python・`.venv`・ライブラリ・tkinter・フォルダ・設定ファイルの書き方・ローカルAI がオンならつながるか）→ 自動読み込み（`watch`）→ メイン画面（`gui`）の順に起動。動いているものは起動しない。起動して4秒以内に落ちたら理由（`logs/<名前>.out.log` の最後）を出す。`--only watch` / `--only gui` で1つだけ |
| `stop_all.bat` | メイン画面 → 自動読み込み の順に「閉じて」と頼み（`out/monitor/quit_<名前>.request`。1秒以内に自分で閉じる）、15秒答えなければそのプロセスと子だけを止める。止めたあと残っていないか確かめる |
| `health_check.bat` | 何も起動・終了せず、上の確認＋動いているか＋自動読み込みが固まっていないかを出す。`--full` で `python -m stoppred doctor` も |

- 中身は `python -m stoppred.tools.launcher start|stop|status|health`（`stoppred/tools/launcher.py`。常駐しない）。
- 止める相手は、起動したときの記録 `logs/run/<名前>.json`（PID と「プロセスの作られた時刻」）で確かめる。記録の無い自動読み込み（ログオン時のタスクが起動したもの）は `out/monitor/watch.json` の PID を、コマンドラインに `stoppred` と `watch` があるときだけ相手にする。ポート番号や名前だけでは止めない。
- 記録は `logs/launcher.log`（1 MB で回し5世代まで。秘密は書かない）。Web サーバーは無いので使うポートは無い（ローカルAI は別アプリ。オンのときだけ接続を調べる）。
- **3アプリを一緒に起動**（`[trio]`、`stoppred/trio.py`）: 抽出ロイド君・仲良し君・erume のどれかを起動すると、残りも起動する（動いているものは起動しない）。仲良し君は `start_all.bat`（抽出ロイド君 → 自動読み込み → メイン画面 → erume の順）・`main.bat`・デスクトップの「仲良し君」から。抽出ロイド君・erume を先に起動したときは、仲良し君の自動読み込み（ログオン時のタスク）が 10 秒ごとに「動き出した」を見て残りを起動する（自分で止めたものは起こし直さない）。相手は相手自身の入口（抽出ロイド君 `start_all.bat`／`起動.bat`、erume `起動セットアップ.bat`。erume の窓は最小化）で起動し、中身は変えない。`stop_all.bat` は一緒に起動した抽出ロイド君・erume だけを止める（抽出ロイド君は相手の stop。取得中なら止めない）。仲良し君だけなら `start_all.bat --no-trio`、ずっとなら「設定 → 一緒に起動」。`python -m stoppred trio status` で様子。
- `stop_all.bat` はログオン時のタスク「仲良し君 自動読み込み」を消さない（次のログオンでまた動く）。ずっと止めるなら `config/watch.toml` の `enabled = false` にして `setup.bat` をもう一度。

### 休場日カレンダー（`python -m stoppred calendar`）

東証の休場日（国民の祝日・休日＋年末年始の 12/31・1/2・1/3。土日はプログラムが自分で休みにする）を Python で作って `config/holidays.csv` に入れる。
祝日は内閣府の「国民の祝日」CSV（毎年2月ごろに翌年分まで公表）を取りにいき、取れない年・ネットにつながらないときは祝日法の規則
（ハッピーマンデー・春分秋分の近似式・振替休日・国民の休日）で計算する。2026・2027 年は計算と今までの手入力が1日も違わないことを確かめている。

| コマンド | 中身 |
| --- | --- |
| `python -m stoppred calendar` | 今年と来年のうち、まだ入っていない年だけ足す。入っている年には触らない（手で足した臨時休場も残る） |
| `python -m stoppred calendar --refresh` | 今年と来年を作り直す（増えた日・消えた日を表示） |
| `python -m stoppred calendar --check` | 書き込まず、計算・内閣府の一覧と食い違いが無いか確かめる |
| `--years 2028 2029` / `--source rules` | 対象の年 / ネットを使わず計算だけ（`cao` は内閣府の一覧だけ） |

毎朝の `daily_predict` もこれを流すので、年が変わっても「休場日が無い」で止まらない。
`holidays.csv` を Excel で開いたままだと書き換えられない（Windows の「アクセスが拒否されました」）。少し待ってやり直し、読み取り専用なら外すが、
それでもだめなら「Excel などで開いていたら閉じて、もう一度」と出る（元のファイルはそのまま）。年がそろっていて BOM 付きへの書き直しだけができないときは ⚠ で続ける。
Excel で保存し直したファイル（Shift_JIS・`2026/1/12` の形）も読め、次の `calendar` で元の形に戻る。

## 2. 毎日の操作

### メイン画面（`main.bat`）

コマンドを打たずに、下の表の操作をボタンで流し、入力・出力・予想の20銘柄を目で確かめるための画面。
Windows はデスクトップの「仲良し君」か `main.bat`、macOS は `main.command` をダブルクリック（Linux は `bash main.sh`）。
setup（1章）が終わったときにも自動で開く。中身は `python -m stoppred gui`（Python 標準の tkinter。追加のインストールは要らない。先に1章の setup を1回）。

| 場所 | 中身 |
| --- | --- |
| 上 | 日付（◀ ▶・今日）と予想パターン。開いたときと「今日」は予想する日: 営業日の 15:30 より前は今日、後は翌営業日（休場日なら次の営業日。control.toml `[target]`、設定 → オプション機能で いつも今日・いつも翌営業日 にも） |
| 左 | 日付の一覧。入力（`_READY`）・予想（`_DONE`）・答え合わせ（`_JUDGED`）を ✓ 済み／⚠ 警告つき／✗ 止まった（数字は終了コード）で並べる |
| 右上のカード | 入力データ（ファイル数・collect した時刻・必須の欠け）・予想（作成時刻・銘柄数・止まった理由と対応・代用したときはレベルと信用度）・答え合わせ（◎☆〇× の数）・毎日の自動実行（登録の有無・次に動く時刻・`out/daily.log` の最後の結果） |
| データの集まり具合 | レベル 0〜5 の目盛りと、今の入力で予想したときの信用度（%）・足りない必須の名前（下の「データの集まり具合と信用度」） |
| 操作 | 朝: ① 予想用のデータを取り込む（collect）② 予想する（predict）「朝の処理をまとめて」／夜: ③ 答え合わせ用のデータを取り込む（collect --for judge）④ 答え合わせ（judge）「夜の処理をまとめて」／保守: 運用チェック（doctor。7章）・較正・休場日カレンダー更新・入力の検査（check-layout）・セットアップ。「まとめて」は毎日の自動実行（7章）と同じ並び |
| タブ | 提供スペース（predict.json／judge.json から提供スペースと同じ列で描いた見本）・足りないデータ（入力ごとの取得元のサイト名・URL・ファイル名・いつ出るか・無いときの扱い）・予想の一覧（全列）・実行ログ・run.log・入力ファイル（collect.json の中身とファイル一覧）・画像・自動実行の記録（daily.log・setup.log・登録状況） |

- ボタン・チェック・カード・タブ・表の列見出しにカーソルを合わせて少し待つと、何をするものかの説明が出る（文は `stoppred/gui/state.py` の `HELP`）。
- ボタンは `python -m stoppred …` を別に流すだけなので、コマンドで流したときと同じファイルができる。流した出力は「実行ログ」タブと `out/gui.log` に残る。
- 「足りなくても代用して予想する」（既定で印あり。`config/gui.toml` の `allow_missing`）は predict の `--allow-missing`、「試し実行」は `--dry-run`、「警告も停止扱い」は `--strict`（代用と一緒には使えない）、「手で置いたフォルダも集め直す」は collect の `--force`、「最大○分待つ」は collect の `--wait-min`（既定 0 = 待たない）。
- 1週間保有（hold_1week）の「④ 答え合わせ」は、表示している日の予想を5営業日目の終値で答え合わせする（judge に5営業日目の日付を渡す）。長期目線（long_term）は60営業日目。
- 開いているあいだも数秒ごとに読み直すので、6:00・19:00 の自動実行の結果もそのまま映る（画面を閉じていても自動実行は動く）。
- 配信する画像そのものは erume が作る。erume の画像も「画像」タブで見るなら `config/gui.toml` の `image_dirs` にそのフォルダを書く。
- Excel で `predict.xlsx` や入力ファイルを開いたままにすると、次の予想・collect が書き換えられない（「アクセスが拒否されました」）。見たら閉じる。
- 開けないときの原因は `out/gui_error.log`。デスクトップの「仲良し君」は setup が作る。消してしまったら「ツール」メニューから作り直せる（Windows だけ）。

| 時刻（JST） | 操作 | コマンド |
| --- | --- | --- |
| 前営業日 17:30 | 抽出ロイド君「ストップ予想 大引け後」（自動トリガー） | — |
| 5:30 | 抽出ロイド君「ストップ予想 予想直前」（自動トリガー。前営業日の夜間PTSが出るまで待つ） | — |
| 6:00 | 抽出ロイド君の取得記録から `data/raw/<予想する日>/` を作り `_READY` を置く | `python -m stoppred collect --date 2026-12-08` |
| 同上 | 予想を作る | `python -m stoppred predict --date 2026-12-08` |
| 17:30 | 抽出ロイド君「ストップ予想 大引け後」（当日の jpxquote。2時間前後） | — |
| 19:00〜 | 当日の jpxquote・日報を同じフォルダに足す | `python -m stoppred collect --for judge --date 2026-12-08` |
| 同上 | 答え合わせ | `python -m stoppred judge --date 2026-12-08` |
| 週1回（土曜） | 到達率表の更新案を出す | `python -m stoppred calibrate` |

抽出ロイド君とつながず手でファイルを置く場合は、`data/raw/<予想する日>/` に置くだけでよい（`_READY` はもう要らない。collect も要らない）。
書きかけのファイル（`.tmp`・`.crdownload` など）が無く、最後の変更から `config/sources.toml` の `settle_sec`（既定60秒）たてば読む。前と同じく `_READY` を置いたらすぐ読む。`_READY` を待つ前のやり方に戻すなら `ready_mode = "marker"`。

### 3アプリの見守りモニター（`monitor.bat`）

抽出ロイド君・仲良し君・erume の自動実行を、ロボットのアニメで目で見守る窓。`monitor.bat` をダブルクリックするか、メイン画面の 表示 → 3アプリの見守りモニター（`monitor.bat --demo`・`python -m stoppred appmonitor --demo` は模擬データのデモ。テストや見た目の確認に）。
アプリごとの道の上を、ロボットが進み具合（％）の位置まで歩き、終わりが近いと走り、再試行・警告・進まないときはあわて、エラーは赤い吹き出しで知らせる。右上に「45%  54/120  あと約3分」、右の欄に各アプリの今の設定（オン／オフ・時刻）。
相手のアプリは読むだけ（抽出ロイド君は 127.0.0.1 の状態の問い合わせ、erume は logs/daily のログ、仲良し君は out/monitor）。窓が隠れている間は止まる。設定は `config/control.toml` の `[appmonitor]`（窓の下の段で変えると残る）。`python -m stoppred appmonitor --once` は画面を開かず1回だけ読んで文字で出す。

### zip のまま置く

届いた zip は展開しないで置けばよい（`stoppred/core/unzip.py`）。日付フォルダの中の zip はそのフォルダへ、`data/raw/2026-12-08.zip`（`12月8日.zip` なども）はその名前のフォルダへ、日付フォルダごとのまとめ zip は中の日付フォルダへ出す。日本語名（cp932・UTF-8）・zip の中の zip（3段まで）を読み、フォルダの外を指す名前・パスワード付き・大きすぎるものは出さずに理由を残す。元の zip は消さず、展開した記録は `.zips.json`（同じ zip は二度展開しない）。コピー中の zip は `settle_sec` 待ってから。

読み込みは細部まで: タブ区切り・UTF-16 の CSV、`.ods`（odfpy があれば。入れるときは `.venv` の `python -m pip install -e ".[ods]"`。既定では入れない）を読み、0 バイトのファイル・どの入力にも当たらないファイル・無視リスト・zip で出せなかったものを `run.log` の入力一覧に1つずつ出す。

### 読み込んだデータは SQLite にしまう（`python -m stoppred store`）

predict が入力を読み終えるたびに、`data/store/nakayoshi.sqlite`（SQLite。標準の sqlite3 だけで、サーバー・インストール不要）に書き足す（`stoppred/core/store.py`、設定は `config/store.toml`）。
- `files`: 入力ファイルそのもの（zlib 圧縮・md5 つき。同じものは二度入れない）。`data/raw` の日付フォルダが無ければ、読む前にここから戻す（md5 を確かめる）。
- `t_<表>`: loaders の表と、予想に使った特徴量 `t_features`。`_date`・`code` に索引。日付ごとに入れ替えるので増え続けない。`loads` にどの日のどの表を何行入れたか。
- 今あるデータを入れる `store import [--from --to]`・中身 `store stats`・フォルダに戻す `store restore --date D [--dest DIR]`。
- 入れられなくても予想は止めない（警告に出る）。テストでは環境変数 `NAKAYOSHI_STORE=0` で止めている。

### 自動読み込み（`python -m stoppred watch`）

`data/raw` を見張り、ファイルが入って書き終わったら、`config/watch.toml` の `level` まで自動で進める。setup.bat が「仲良し君 自動読み込み」をログオン時に起動するよう登録する（ログは `out/watch.log`、日付ごとの様子は `out/<日付>/watch.json`）。

| level | どこまで |
| --- | --- |
| 1 | ステップ1: 分析する（入力の集まり具合と信用度。`readiness` と同じ） |
| 2 | ステップ2: ＋ 予想銘柄を出す（`out/<日付>/<パターン>/` と `_DONE`。既定） |
| 3 | ステップ3: ＋ erume にすぐ伝える（`config/outputs.toml` の `[notify]` の送り先。erume の書き方は例4） |

- 日付フォルダの名前はどの書き方でもよい: `2026-01-01`・`2026_01_01`・`2026＿01＿01`・`20260101`・`202611`（0 を詰めない）・`2026.01.01`・`2026年1月1日`・`２０２６/２/８`・`令和8年1月1日`・入れ子の `2026/01/01` や `2026年/1月/1日`・年なしの `12月12日`（今日にいちばん近い年）。全角の数字・記号も、後ろに付いた曜日（`(月)`・`月曜日`）や文字も読み飛ばす。0 を詰めない7桁（`2026112`）のように2通りに読めるときは今日に近い方。
- 同じ日付のフォルダが2つあるときは、`_READY` のある方 → collect が作った方 → `2026-01-01` の形 → ファイルの多い方。
- 予想は対象日の `predict_until`（既定 08:30）まで。`_DONE` がもうあれば流し直さない（`repredict = true` で、ファイルが変わったら予想し直す）。今日より前のフォルダは見ない（`days_back`）。
- 重くしないつくり: 見張り役は 30 秒ごと（`interval_sec`）にフォルダの一覧とファイルの大きさ・時刻を見るだけで、pandas などは読まない（メモリは十数MB）。今日より前のフォルダは見ない。分析と予想はファイルの組が変わって書き終わったときに1回だけ、別のプロセスで低い優先度・画面なしで流し、終わればメモリも返す。見張り役も低い優先度で動き、二重には起動しない。
- 1回だけ見るなら `python -m stoppred watch --once`、level をその場で変えるなら `--level 3`。

### 予想のトリガーとオプション機能（メニューの「設定」）

仕様は [docs/トリガーとオプション機能.md](docs/トリガーとオプション機能.md)。設定は `config/control.toml`（画面で保存すると `config/control.local.toml`）。

- 予想のトリガー（いくつでも同時に）: ① ファイルが入った時（上の自動読み込み）／② メイン画面のボタン（切にすると予想のボタンを押せない）／
  ③ 時間設定の時間（`times` の時刻に、データを取り込んでから予想。自動読み込みが時計を見るので、タスクは増えない）。
- メイン画面の「オプション」: 強制的に予想を出す（`predict --force`）・分析の中断（`stop`）・いらないデータの削除（`cleanup`。一覧を出して確かめてから）・
  取得できなかったURLの一括解析／一括抽出（`urls analyze|extract`）・抽出ロイド君で抽出（`extractor run`）。どのボタンも設定で出す・出さないを選べる。
- 「結果」: 画像の列を選ぶ（提供スペースに出す列を決まった一覧から。見本と predict.json・judge.json の `image` に入る）・
  画像を書き出す（`image`。上昇と下落を1枚に／別々の2枚に／上昇だけ／下落だけ を選んで PNG に。見た目は「提供スペース画像の作り方」の仕様どおりで、
  予想 5列 1,934×1,482・的中記録 7列 2,414×1,482・8列 3,354×1,638。フォントは setup が assets/fonts/ に取ってくる、`python -m stoppred fonts`）・
  提供スペースのシートはダブルクリックで文字、右クリックで行・列（中身も選べる）を直せ、ドラッグで選んだところだけを PNG にできる（手直しは `image_edits.json` に別に残し、予想ファイルは変えない）・
  結果配信のファクトチェック（`factcheck`。答え合わせのたびにも自動で確かめ、`gate = true` なら食い違いがあると配信しない）。
- 状況モニター: `out/monitor/`（`gui.json`・`watch.json`・`events.jsonl`）。拡張機能のビュワーはここを見るだけでよい。

### 予想提供の許可（予想信頼度の基準）

`config/outputs.toml` の `[predict] min_confidence` に 1〜100（%）を書くと、予想信頼度（`predict.json` の `data_quality.confidence`、メイン画面の「信用度」）がその数値以上のときだけ提供する。届かないときも予想のファイルは書くが、`_DONE` を置かず（erume は配信しない）、すぐ配信（`[notify]`）も送らない。理由は `status.json` の `held` と run.log に残る。0 なら見ない（既定）。この PC だけ変えるなら `config/outputs.local.toml` に書く。

### データの集まり具合と信用度（`python -m stoppred readiness`）

メイン画面の「データの集まり具合」と「足りないデータ」タブは、`data/raw/<予想する日>/` のファイルを見て次の3つを出す。
コマンドでは `python -m stoppred readiness --date 2026-12-08`（`--json` で JSON。終了コード 0 そのまま予想できる／4 代用すれば予想できる／1 予想できない）。

| 項目 | 意味 |
| --- | --- |
| レベル | 5 全部そろった／4 必須はそろった（推奨の一部が無い）／3 必須の一部を代用・信用度 70% 以上／2 代用・40〜70%／1 代用・40% 未満／0 予想できない（当日の終値の元がどれも無い） |
| 信用度（%） | 全部そろったときの予想と同じ銘柄がどれだけ残るかの目安。**当たる確率ではない**。足りない入力ごとの掛け率（`keep`）を掛けたもの |
| 集まり具合（%） | 重み（`weight`）付きで、そろっている入力の割合 |

掛け率は、全部そろっている過去の7日（10/29〜12/10）で入力を1つずつ抜いて予想し直し、20銘柄のうち同じ銘柄が残った割合の平均（`python -m stoppred.tools.measure_confidence --raw-root <日付フォルダの親> --write` で測り直して書き込む）。
2026-12-11 の計測では、当日の4本値（JPX株価・日報）が両方無いと 19%、夜間PTSが無いと 48%、日中PTSが無いと 88%、東証の空売り規制が無いと 80%、ほかはほぼ 100%。
◎＋☆の到達率は全部そろって 20%、当日の4本値を JAX ナイトから作ると 9%、夜間PTSなしで 16% だった（日数が少ないので、データが増えたら測り直す）。
まだ予想していない日は「ファイルがあるか」と PTS のファイル名の日付だけで見積もる。予想を流したあと入力が変わっていなければ、予想で実際に使った値（`predict.json` の `data_quality`）を出す（ファイルはあっても中身が読めなかった入力は、流してみないと分からないため）。

取得元のサイト名・URL・ファイル名・いつ出るか・無いときの扱い・重み・掛け率は `config/source_info.toml`（抽出ロイド君の抽出先台帳とコードで確かめたもの）。

### 足りなくても代用して予想する（`predict --allow-missing`）

必須の入力が無い・別の日のものしか無い・中身が読めないときも止めずに、次のように代わりのもので済ませて予想する（`_READY` が無くても流す）。
どれを代用したか・理由・レベル・信用度は `predict.json` の `data_quality`、`status.json`、`run.log`（「データ: レベル …」の行と `substitute:<論理名>` のゲート）に残る。

| 足りない入力 | 代わり |
| --- | --- |
| 当日の4本値（JPX株価） | jpx 日報（今までどおり）。それも無ければ JAX 全銘柄_ナイトの基準値段（＝当日終値）を終値、日中PTSの前日終値を前日終値にする（高値・安値が分からないので一時ストップは見ない。名前・市場・業種は値幅表と `config/stock_reference.csv`） |
| 翌営業日の値幅表（JAX 全銘柄） | デイが無ければナイト（今までどおり）。どちらも無ければ当日の終値から東証の値幅表で計算する（値幅拡大・権利落ちの銘柄はずれる） |
| 夜間PTS | 夜間の約定なしとして扱い、日中PTSで判定する（v3.4 と同じ） |
| 日中PTS | 日中PTSなしとして扱う（夜間PTSだけで判定） |
| 空売り規制 | 抵触なしとして扱う（条件④が付かない） |
| 推奨の入力 | 今までどおり無いものとして続ける |

当日の終値の元（JPX株価・日報・JAX ナイト・夜間PTS）がどれも無いときだけは予想できない（終了コード1）。
毎朝の自動実行（7章）は今までどおり足りなければ止まる。代用して出すなら環境変数 `ALLOW_MISSING=1` を付ける。

上の時刻は予定。実際に何時に何が入ったかは [docs/データ棚卸し_2026-12-08.md](docs/データ棚卸し_2026-12-08.md)（最後の章が最新）に記録している。
12/09 の取得では、当日の4本値の JSON（`JPX株価_<コード>.json`）は 21:00 ごろから翌 0:34 ごろまで約3時間半かけて1銘柄ずつ入り（0時で保存フォルダが分かれる）、xlsx のまとめ（jpxquote）は翌 0:31 だった。前営業日（12/08）の夜間PTSは 12/09 0:30 の取得には無く、次の取得（18:47）には入っていた（その間は取得していないので、いつ出たかは分からない）。12/10 0:33 の取得にも 12/09 夜の分は無かった。
6:00 の時点で前営業日の夜間PTSが無いと、predict は終了コード1（古い日の夜間PTSだけがあれば2）で止まる。

### 入力ファイル（いま読めるもの）

どの名前をどのデータとして読むかは `config/sources.toml`、列名の対応は `config/layouts/` が決める。主なもの:

| データ | ファイル | メモ |
| --- | --- | --- |
| 当日の4本値（必須） | `抽出roid君1号_jpxquote_*.xlsx`［JPX株価_現在値］、または `JPX株価_<コード>.json` | JSON は 12/09 の取得から入る jpxquote の元（1銘柄1ファイル）。日付ごとに1つの表にまとめて読む（`stoppred/loaders/jpx_json.py`）。`JPX株価_該当なし_<コード>.json` は読まない。どちらも無い日は日報で代用 |
| 翌日の値幅（必須） | `jax_JAX_全銘柄_ナイト.csv`／`_デイ.csv` | 前営業日の夜に取ったナイトを collect が固定する |
| 夜間PTS（必須） | `pts_Japannext_<日付>_FSA四本値_夜.csv` | ファイル名の日付が前営業日でないと止まる（日付の無い旧名 `pts_FSA四本値_夜.csv` だけのときは日付を確かめられない） |
| 日中PTS（必須） | `pts_Japannext_<日付>_FSA四本値_昼.csv` | 夜間PTSの代金が100万円未満の銘柄に使う |
| 空売り規制（必須） | `jax_JAX_空売り規制トリガー抵触_ナイト.csv` ほか | 条件④ |
| 材料（推奨） | `tdnet_YYYYMMDD.csv`、`抽出roid君1号_jpxdetail_*.xlsx`、売買停止・自己株買付など | jpxdetail は毎日の取得（12/09 夜まで）には入っていない（12/08 1:31 に単独で取った 1,659銘柄分のブックが1本あるだけ）。相場日の TDnet 一覧があれば材料は欠けていない扱い |

### collect（抽出ロイド君 → 予想日のフォルダ）
抽出ロイド君は実行ごとに `output/manifest/<開始日時>_<モード>.json`（取得記録）を残す。collect はこれだけを頼りにする。
原本のフォルダ名（保存した瞬間の日付）は見ないので、0時をまたいだ取得も1回分として扱える。zip にまとめる必要もない。

- 予想日 T の前営業日 D の 15:30 以降に始まり、T の 8:30 までに終わった取得を使う（それより後の取得は答えが混ざるので使わない）。
- 同じファイルの版違い（`__HHMMSS_xxxxxxxx` 付き）は新しい方だけ。`config/sources.toml` の論理名に当たるものだけをコピーする。
- D の 16:30 以降に取った `jax_JAX_全銘柄_ナイト.csv` があれば、T のマスター（limit_master）に固定する（`collect.json` の `pins`）。夜間の取引が始まった後のナイトは基準値段＝D の終値で、T の値幅表として使える。
- 固定が無いのにデイとナイトの両方が `data/raw/T/` にあるとき（手で置いた日など）は、jpxquote（無ければ日報）の終値と基準値段の一致率が高い方を使う。どちらを使ったかは `run.log` の `limit_master:choose`。
- 「ストップ予想 予想直前」の取得記録が無ければ `_READY` を置かない（`--wait-min` の間は待つ）。必須ファイルが欠けていても `_READY` は置き、predict に理由を書かせる。
- `--for judge` は T の 15:30 以降の取得から当日の jpxquote・日報だけを足す。予想に使った同じ名前のファイルは上書きせず `__judge` を付けて置く（`JPX株価_<コード>.json` も同じで、`…__judge.json` も当日の4本値として読む）。
- 設定は `config/collect.toml`。抽出ロイド君の output の場所は `extractor_out`（既定 `../extractor-droid-no1/output`）か環境変数 `STOPPRED_EXTRACTOR_OUT` か `--extractor-out`。
- 集めた結果は `data/raw/<日付>/collect.json`（どの取得記録のどのファイルを使ったか・抽出ロイド君の警告）に残る。

抽出roid君1号の出力名や列が変わったときは、本番の前に `python -m stoppred check-layout --raw <フォルダ>` で検査する。

### 抽出ロイド君を探す・使うかどうか・足りない分の自動抽出（メニューの「設定」）

メイン画面のメニュー「設定」→「抽出ロイド君…」で次ができる。保存先は `config/collect.local.toml`（この PC だけの設定。git に入れない）で、次に開いたときも、毎日の自動実行（collect）もこの設定で動く。

| 項目 | 中身 | コマンド |
| --- | --- | --- |
| 抽出ロイド君のデータを使う | 外すと collect は何もしない（終了コード0。手で `data/raw/<日付>/` に置く運用） | `python -m stoppred extractor on` / `off` |
| 足りないデータは自動で取らせる | 集めても必須が足りない・必要な取得記録が無いとき、抽出ロイド君のフォルダで `python cli.py run --mode <モード>` を流してから集め直す。予想用は予想日の 8:30 まで（それより後に取ると答えが混ざる）、答え合わせ用は当日 15:30 以降だけ。既定は切 | `python -m stoppred extractor auto-on` / `auto-off`（1回だけなら `collect --auto-extract`） |
| 足りないデータだけを取らせる | 上の自動抽出で取りに行くとき、一括を丸ごと流さず、足りない入力ごとにその取得だけ（例: 夜間PTSが無ければ Japannext だけ、値幅表が無ければ JAX だけ）を流す。抽出ロイド君が取得中なら終わるのを待って集め直す。自動抽出が切のときは取りに行かず「足りない: …。取ればよいのは …」と出して `data/raw/<予想日>/.gapfill.json` に残す。既定は入 | `python -m stoppred extractor gap-on` / `gap-off`・設定 → 抽出ロイド君 |
| PC の中から探す | `config/setup.toml` の `[extractor]` の場所の直下で、名前が `extractor-droid-no1…`・`抽出ロイド君…` などのフォルダ | `python -m stoppred extractor find [--save]` |
| ドライブ全体を深く探す | Windows はすべてのドライブ、ほかはホームの下を5段まで（Windows・Program Files・AppData などは飛ばす）。名前が違っても `output/manifest/` に抽出ロイド君の取得記録があれば見つける。1つ見つけるか60秒で止める（全部探すなら `--all`） | `python -m stoppred extractor find --deep` |
| 出力を調べる | 取得記録の数・モードごとの最新の取得・データのフォルダ（`raw/<日付>/` など）・直近3日の取得に予想の入力（`config/sources.toml`）がそろっているか | `python -m stoppred extractor inspect [--json]` |
| 保存して今すぐ取り込む | 保存してから「① 予想用のデータを取り込む」（collect）を流す | `python -m stoppred collect --date …` |

動作を軽くするため、PC の中を探すのはこのボタンか `extractor find` のときだけ。見つけた場所は保存し、collect・毎日の自動実行は保存した場所を読むだけで探さない。探すのも別スレッドなので画面は固まらない。

どの入力が足りないときにどのモードを流すか・流すコマンド・抽出ロイド君の本体のフォルダ（既定は output の1つ上）・打ち切りの分数は `config/collect.toml` の `[auto_extract]`。
抽出ロイド君の .venv があればその Python で、無ければ仲良し君の Python で流す。抽出ロイド君のフォルダには書き込まない（取得記録を読み、ファイルをコピーするだけ）。

### 読み込めなかったファイルの修復プロンプト（`python -m stoppred diagnose`）

入力ファイルが悪くて predict・judge が止まった・そのファイルを使わなかったときは、そのファイルだけを詳しく調べ、
`out/errors/<日付>/` に **別の AI（ChatGPT など）に貼れば直せる文** を書く（うまく読めた日は何もしない。ファイルを読み直さないので重くならない）。

| ファイル | 中身 |
| --- | --- |
| `一覧.md` | どのファイルが何で悪いか。AI では直せない（取得し直しが要る）ものはそう書く |
| `修復プロンプト_<ファイル名>.md` | 区切り線（---）より上をコピーして AI に貼る。ファイル名・種類と取得元・正しい形（列名・型・値の条件・行数・検算）・見つかった問題（何行目何列目・その行の中身）・直すときの決まり（値を推測で作らない）・返してほしいもの・ファイルの中身（小さいファイルは全文、大きいファイルは先頭と問題の行。そのときは直す Python スクリプトも頼む） |

見る問題: 空のファイル・中身が HTML（エラーページ）・拡張子と中身の違い・壊れた／途中で切れた Excel・文字コード（読めないバイト、UTF-8 と Shift_JIS の混在、文字化け）・
区切り文字（タブ）・引用符の閉じ忘れ・最後の行の途中切れ・シート名（相場日の MMDD）・見出し行が無い・必須列が無い（似た見出しも出す）・列のずれ・
型や値域や日付の外れ（行番号つき）・行数の不足・JSON の壊れ・途中切れ・項目の欠け。本番の判定（`config/layouts/`）はそのままで、同じ検査の結果も載せる。

- 手で調べる: `python -m stoppred diagnose --raw data/raw/2026-12-08`（フォルダ全部。`--only limit_master pts_night` で絞る）／`--file <ファイル>`（1本。直したあとの確かめにも）。終了コードは 0 問題なし・5 悪いファイルあり。
- `check-layout` も ✗・⚠ が出た種類のファイルについて同じものを書く。

### 長期目線の予想（`predict --strategy long_term`）

数か月持つ前提で上がりそうな10銘柄を出す（予想日 D の始値で買い、60営業日目＝約3か月後の終値で答え合わせ。◎ +20%以上・☆ +10%以上・〇 プラス・× マイナス）。
AI は使わず、`strategies/long_term.toml` の点数表の足し算だけで並べる。閾値はまだ検証前の仮置き（`rule_version = "v0-draft"`）。

| 点数の項目 | 使うデータ |
| --- | --- |
| 割安（PBR・PER が低い）・稼ぐ力（ROE）・配当利回り | `JPX株価_<コード>.json` の投資指標（INDEX_INFOMATION の本決算、PER・PBR・ROE は連結優先） |
| 勢い（12か月前〜1か月前の騰落率）・値動きの小ささ（60日） | 同じ JSON の約1年分の日足（A_HISTDAYL） |
| 上方修正の回数・増配／自己株式取得の開示 | TDnet の一覧を貯めた `data/history/long_term/tdnet.csv` |

- 候補は、日足200営業日以上・60日平均の売買代金1億円以上・時価総額300億円以上・黒字（PER>0）・直近1か月が −25%〜+30% の銘柄。同じ33業種は2銘柄まで。
- `tdnet.csv` は predict のたびにその日の `tdnet_*.csv` を足していく（同じ日・コード・表題は1行）。初回は `data/raw/` の下にある過去の `tdnet_*.csv` もまとめて入れる。XBRL・PDF の URL も残すので、決算数値を後で取りに行くときの台帳になる。1年分たまるまでは上方修正・還元の点数は少なめに出る。
- `JPX株価_<コード>.json` が無い日は候補0（終了コード4）。翌日パターン用の必須ファイルもそろっている必要がある（特徴量は共通で作るため）。

### 新しい銘柄を探す（`python -m stoppred scout`）とローカルAI（任意）

今日の予想（`out/<日付>/*/predict.json`）に入っていない銘柄から、上昇・下落の兆しが重なる銘柄を点数順に出す。
予想とは別の参考の一覧で、予想（predict）・答え合わせ（judge）・erume への配信には一切影響しない。
メイン画面は「保守」の「新しい銘柄を探す」か「ツール → 新しい銘柄を探す」。結果は「実行ログ」タブと `out/<日付>/scout/`
（`scout.csv` は Excel で開ける・`scout.json`・`scout.md`）。

| 兆し（上昇／下落） | 点（`config/ai.toml` の `[scout.weights]`） |
| --- | --- |
| 好材料／悪材料 | 3 |
| ザラ場でストップに触れたが終値は届かず | 2.5 |
| PTS の r（ストップまでの進み具合。0.15 以上） | 4 × r |
| 高値圏／安値圏で引け（値幅の 90% 以上の位置） | 1.5 |
| 当日の値動きがストップ幅の 30% 以上 | 1 × 進み具合 |
| 需給（売残が多く増加＝踏み上げ／買残に偏り） | 1.5 |
| 33業種で上位5位／下位5位 | 1 |

- 対象銘柄（universe）だけ・売買停止と TOB は除く・当日の売買代金 5,000 万円未満は除く。合計 3 点以上を各方向 15 銘柄まで。同点はコード順で、同じ入力からは同じ結果。
- 入力は predict と同じフォルダを1回読むだけ（足りないデータは代用）。優先度を下げたプロセスで動く（`[scout] low_priority`）。

**ローカルAI（使いたい人だけ。既定はオフ）**: オンにすると、上位の候補（各方向 10 件まで）に、PC の中で動く AI が
「注目される理由」と「注意点」を短く付ける（`scout.csv` の「AIの解説」列）。オフのあいだは AI に一切つながらない。

1. [Ollama](https://ollama.com) か LM Studio を入れ、日本語に強い小さめのモデル（4B〜8B くらい）を1つ入れる（例: `ollama pull <モデル名>`）。
2. メイン画面の「ツール → ローカルAIの設定…」で「ローカルAIを使う」に印を付け、接続先（Ollama ／ LM Studio など OpenAI 互換）を選び、
   「一覧を取得」でモデルを選んで「接続テスト」→「保存」。コマンドなら `python -m stoppred ai --enable --check`。
3. 保存先は `config/ai.local.toml`（この PC だけ。git に入れない）。既定値は `config/ai.toml`。

- 追加の Python ライブラリは要らない（標準の urllib で `http://127.0.0.1:11434`（Ollama）／`http://127.0.0.1:1234/v1`（LM Studio）に話す。社内プロキシは通さない）。
- 軽さのため、問い合わせは方向ごとに1回（最大2回）だけ。Ollama なら解説が終わるとすぐモデルをメモリから降ろす（`keep_alive = "0"`）・
  CPU スレッド数の上限（`num_thread`）も設定できる。待つ上限（`timeout_sec`、既定 120 秒）を超えたら解説なしで結果を出す。
- AI には決まった計算で選んだ候補の数値と兆しだけを渡し、渡していないニュースを作らないよう指示している。それでも AI の文は参考で、売買の推奨ではない。
- `scout --ai` / `--no-ai` で、その回だけ設定に関わらず AI を使う／使わないを選べる。

## 3. 出力（`out/<日付>/stop_next_day/`）

| ファイル | 中身 |
| --- | --- |
| `predict.json` | 予想20銘柄（erume の `scripts/from_predictor.py` が読み、的中記録ブックの予想記録シートに書く。形は `schemas/predict.schema.json`） |
| `predict.xlsx` | 7シート（予想記録・提供スペース・集計・ストップ高予想・ストップ安予想・シミュレート結果・説明） |
| `judge.json` / `judge.xlsx` | ◎☆〇×・騰落率・100株損益を付けたもの |
| `run.log` | 使ったファイル名・md5・相場日・universe 件数・各ゲート（✓／⚠／✗）・警告・予想の一覧 |
| `status.json` | 終了コードと原因 |
| `_DONE` / `_JUDGED` | 書き終わりの合図。erume はこれを見てから読む。止まったときは置かない |

答え合わせの結果は `data/history/stop_next_day/records.csv` に貯まり、calibrate の材料になる。
calibrate は `out/calibrate_*.toml`（更新案）と `out/calibrate_*_compare.csv`（更新前後の比較）を出すだけで、設定は書き換えない。

仲良し君が書く CSV（records.csv・backtest・calibrate・`config/holidays.csv`）は UTF-8（BOM付き）で、Excel でダブルクリックしても漢字が化けない
（書き出しは `stoppred/core/io_utils.py` の `write_csv` の1か所。`tests/test_encoding.py` が見張っている）。
`run.log`・`out/daily.log`・`out/setup.log`・`out/gui.log` も UTF-8（メモ帳でそのまま読める）。
`data/raw/` の入力ファイルは抽出ロイド君が置いたまま変えない。JPX・JAX の多くは Shift_JIS で Excel でそのまま開けるが、
`tdnet_*.csv` と一部の `pts_*.csv` は BOM なしの UTF-8 なので Excel で開くと漢字が化ける（読み込みには影響しない。見るときはメモ帳か VS Code で開く）。

### 予想で使ったデータのダウンロード（`python -m stoppred export`）

予想に使ったデータを Excel（.xlsx）か CSV（UTF-8 BOM付き。Excel でダブルクリックしても化けない）で書き出す。
メイン画面の「予想データのダウンロード…」（右の列。メニューの「ファイル」にもある）で項目に印を付けて「選んだ項目をダウンロード」（項目別）か、
「一括ダウンロード（全部）」を押す。Excel と CSV は両方に印を付ければ両方できる。書き終わると書き出し先のフォルダが開く。

| 項目（`--items` の名前） | 中身 | 作り方 |
| --- | --- | --- |
| 予想結果 `prediction`・答え合わせ `judge` | predict.json / judge.json の銘柄（全部の列） | ファイルを読むだけ |
| 予想の概要 `overview`・警告 `warnings`・データの集まり具合 `data_quality` | 日付・終了コード・ルール版・信用度／warnings／入力ごとの有無と取得元 | ファイルを読むだけ |
| 使った入力ファイル `files`・ゲート `gates`・特徴量（全銘柄）`features` | ファイル名・行数・md5／日付照合などの結果／計算に使った1行1銘柄の表 | 入力を読み直す |
| 入力_当日の4本値 `input_quote_today` など10個 | 入力ファイルを予想と同じ読み方で読んだ表（4本値・値幅マスター・PTS 夜/昼・空売り規制・制限値幅・適時開示・東証のお知らせ・業種指数・信用残） | 入力を読み直す |

- 書き出し先は `out/<日付>/<パターン>/export/`。Excel は `予想データ_<日付>_<パターン>_<時刻>.xlsx`（1項目1シート＋「説明」シート）、
  CSV は同じ名前のフォルダに1項目1ファイル。無い項目（答え合わせ前の答え合わせなど）はとばして、説明シート／`00_とばした項目.csv` に理由を書く。
- 軽さのため、押したときだけ別のプロセスで動く。「入力を読み直す」項目を選んだときだけ data/raw/<日付>/ を1回読み直し（レイアウトの記録は書き換えない）、
  Excel は行を流し込むだけの書き方（write_only）。1シートの上限（1,048,576行）を超える表は「名前_2」… に分ける。
- 最初に印が付いている項目・形式・書き出し先は `config/export.toml`。画面で選んだものは `config/export.local.toml`（この PC だけ。git に入れない）に残り、次に開いたときもそのまま。
- コマンドなら `python -m stoppred export --date 2026-12-08 --list`（項目の一覧）、`--items prediction,features --format csv`（項目別）、`--all --format xlsx,csv`（一括）。

### T_N_E（3つのツールの受け渡しフォルダ）

デスクトップの `T_N_E` に、ツールごとに「ツール名in」「ツール名out」を置く（2026-12-13 の決まり）。
ツールに渡すときは「ツール名in」、取りに行くときは「ツール名out」。**T_N_E のフォルダがあるときだけ**使い、無ければ今までどおり（勝手にデスクトップに作らない）。

```
T_N_E/
  抽出ロイド君in/  抽出ロイド君out/  仲良し君in/  仲良し君out/  erumein/  erumeout/
  抽出ロイド君out/                       ← 取りに行く
    manifest/                            ← 取得記録。あれば collect はここを抽出ロイド君の出力として読む
    Raw/2026-12-13原本/  Raw/2026-12-13加工/   ← 取得記録が無くても日付フォルダとして読む（前営業日と当日だけ）
  仲良し君in/2026-12-13/                 ← ほかのツールが仲良し君に送ったデータ（日付フォルダとして読む）
  仲良し君out/
    予想銘柄タイプ1_翌日ストップ高・安（現行 v4）/2026-12-14/
        予想.csv・予想.json・使った値.csv・使用データ/・使用データ.json・メモ.txt
    …（短期 1〜16・長期 L1〜L11 の 27 フォルダ）
    提供画像/予想画像/2026-12-14.png       ← 予想の提供スペース画像（erume が取りに来る）
    提供画像/予想画像/2026-12-14_0605.png  ← 同じ画像（予想日_予想を作った時刻。予想し直した前の版が残る）
    提供画像/結果画像/2026-12-14.png       ← 答え合わせの画像（_時刻 の写しは予想の時刻にそろえる）
```

- 予想タイプ別: 予想した日は 予想.csv・予想.json（そのタイプの予想）、使った値.csv（選んだ銘柄の、予想に使った値）、
  使用データ/（そのタイプが要る入力。config/predict_types.toml の needs → config/sources.toml のパターンで data/raw/<予想日>/ から写す。
  1つのパターンで 200 ファイルを超えるもの（JPX株価_<コード>.json など）は写さず、場所だけを 使用データ.json に残す。同じドライブならハードリンク）、
  メモ.txt（予想した／データ不足／エラーと足りないデータ）。データ不足・エラーの日は メモ.txt だけ。オフのタイプは書かない。
- 画像は stop_next_day 以外のパターンだと `2026-12-14_hold_1week.png`、上昇と下落を別々にすると `_上昇` / `_下落` が付く。
- **セット**：メイン画面「設定 → 保存先（T_N_E）」の「セット」か `python -m stoppred tne setup`。T_N_E が無ければ作り、あれば足りないフォルダだけを作る。
  既存のファイル・フォルダは消さない・上書きしない。
- **場所を変える**：「設定 → 保存先（T_N_E）」の「T_N_E の場所」（config/control.local.toml の `[tne] root`）か `python -m stoppred tne root <場所>`。
  空ならデスクトップの T_N_E（T_N_E があるデスクトップを優先。Windows に聞いた場所も見るので OneDrive に移したデスクトップでも合う）。
- 同じ画面で、取りに行く場所（`read_raw`・`read_in`）と保存するもの（`save_types`・`save_images`）を1つずつ切れる。
- 今の状態は `python -m stoppred tne`（`tne status`）。

## 4. 主なオプション

- `--raw <フォルダ>`: 入力フォルダを直接指定する。
- `--n 10`: 各方向の銘柄数。
- `--dry-run`: 画面に出すだけでファイルを書かない。
- `--strict`: 警告（日付照合・カバー率不足）も停止扱いにする。
- `--allow-missing`: 必須データが足りなくても代用して予想する（2章「足りなくても代用して予想する」。`--strict` とは一緒に使えない）。
- `readiness --date 2026-12-08 [--json]`: 入力の集まり具合（レベル）と、今予想したときの信用度の目安・足りないデータの取得元を出す。
- `doctor [--date 2026-12-10] [--days 5] [--json]`: 運用チェック。直近の営業日ごとに、抽出ロイド君の取得時刻・予想と答え合わせの結果・erume への知らせを確かめる（7章「運用チェック」）。
- `--strategy stop_next_day`: 予想パターン（`strategies/<名前>.toml`）。
- `--out <フォルダ>`: 出力先の親フォルダ（既定は `out/`）。
- `backtest --from 2026-12-01 --to 2026-12-31`: 期間を通して検証し、条件別・r帯別の到達率を出す。

## 5. 終了コード

| コード | 意味 | `_DONE` | 対応 |
| --- | --- | --- | --- |
| 0 | 正常 | 置く | — |
| 1 | 必須ファイルが無い・壊れている・`_READY` が無い（前営業日の夜間PTSがまだ出ていない日など） | 置かない | ログの ✗ 行のファイルを取り直す |
| 2 | 日付照合に失敗（別営業日のデータ。夜間・日中PTSのファイル名の日付が前営業日でないときも） | 置かない | 正しい日のファイルに差し替える |
| 3 | 休場日 | 置かない | 何もしなくてよい |
| 4 | 条件該当が10未満（参考で補った20銘柄は出ている） | 置く | 参考の行を確認し、必要なら手動で差し替える |
| 5 | 入力のレイアウト不一致 | 置かない | `status.json` の列名とファイル名を見て `config/layouts/` に別名を足す |

## 6. 設定ファイル（数字はコードに書かず、ここだけで変える）

| ファイル | 中身 | 担当 |
| --- | --- | --- |
| `strategies/stop_next_day.toml` | 条件①〜④・確度・到達率表・業種上限・補助スコアの加点幅・理由文の形・夜間PTS代金の閾値（`[pts]`） | B |
| `config/features.toml` | 入力側の閾値（照合ゲート・材料の時間帯など） | A |
| `config/sources.toml`・`config/layouts/` | 入力ファイルの名前・列名の対応 | A |
| `config/source_info.toml` | 入力ごとの取得元（サイト名・URL・ファイル名・いつ出るか）・無いときの扱い・集まり具合の重み・信用度の掛け率（メイン画面と `data_quality` に使う。予想の判定には使わない） | — |
| `config/outputs.toml` | 書き出す形式・ファイル名・Excel の列見出し・候補不足でも `_DONE` を置くか・予想提供の許可（`min_confidence`）・予想が出たらすぐ配信（`[notify]`） | B |
| `config/outputs.local.toml` | この PC だけの出力設定（配信先の URL など）。git に入れない | B |
| `config/holidays.csv` | 東証の休場日（平日分）。`python -m stoppred calendar` が作る。臨時休場は手で足してよい | A |
| `config/setup.toml` | 一括セットアップの設定（自動実行の時刻・休場日を何年先まで・抽出ロイド君を探す場所・デスクトップのショートカットと終わったあとメイン画面を開くか） | — |
| `config/collect.local.toml` | この PC だけの上書き（setup が見つけた抽出ロイド君の場所）。git に入れない | — |
| `config/watch.toml` | 自動読み込み（`watch`）の設定: どこまで自動でするか `level`（1 分析／2 予想／3 erume）・見る間隔・パターン・予想する時刻の終わり。この PC だけは `config/watch.local.toml` | — |
| `config/export.toml` | 予想データのダウンロードの既定（形式・最初に印を付ける項目・書き出し先・書き出したらフォルダを開くか）。画面で選んだものは `config/export.local.toml`（git に入れない） | — |
| `config/gui.toml` | メイン画面の設定（「画像」タブで見るフォルダ `image_dirs`・「足りなくても代用して予想する」の最初の状態 `allow_missing`）。無くても動く | — |
| `plugins/` | 補助スコア（新A・C・D・E）。`[scorers]` の加点幅が 0 なら無効 | B |

## 7. 毎日の自動実行

`scripts/` に、毎日の予想と答え合わせを流すスクリプトがある。予想する日は JST の今日で、休場日は終了コード3で何もしない。
結果と終了コードは `out/daily.log` に追記される。
流すパターンは環境変数 `STRATEGIES`（既定 `stop_next_day hold_1week long_term`）。judge は予想が無いパターン（始めの5営業日の hold_1week など）を飛ばす。

| スクリプト | いつ | 中身 |
| --- | --- | --- |
| `daily_predict.sh` / `.bat` | 平日 6:00 | 休場日カレンダーの確認（`calendar --quiet`）→ collect（「予想直前」の終わりを最大30分待つ。`WAIT_MIN`）→ predict。手で置く運用は `COLLECT=0` で、`_READY` か書き終わって必須がそろう（`readiness` が0）のを待つ。`ALLOW_MISSING=1` なら足りなくても代用して予想する（既定は止まる） |
| `daily_judge.sh` / `.bat` | 平日 19:00 | collect --for judge（「大引け後」の jpxquote の終わりを最大200分＝22:20 まで待つ。`JUDGE_WAIT_MIN`）→ judge |
| `weekly_calibrate.sh` / `.bat` | 土曜 9:00 | calibrate（到達率表の更新案を出すだけ） |

どのスクリプトも、setup が作った `.venv` の Python を使う（環境変数 `PYTHON` で変えられる）。
Windows の `.bat` は UTF-8・CRLF で、先頭の `chcp 65001` と `PYTHONUTF8=1` で日本語とログの文字化けを防いでいる（`.bat` を編集するときも UTF-8・CRLF のまま保存する）。

抽出ロイド君側は、設定「自動取得と営業日」の「時刻ごとのモード」（`trigger_plan`）に `[["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]` を入れて `python app.py` を起動しておく（またはタスク スケジューラから `python cli.py run --mode batch_stop_pre` と `--mode batch_stop`）。
erume 側は、毎日の自動実行（erume のフォルダで `npm run schedule -- install`。erume の `config.json` の `schedule`、既定は朝 06:50・夜 22:00）が `scripts/daily.mjs` → `deliver.mjs --from-predictor` を流し、_DONE / _JUDGED を最大30分（`waitMin`）待って予想記録シート・配信画像を作り、確認・承認のうえ配信を登録する（erume の README「仲良し君の予想から自動で配信」）。仲良し君の out フォルダは erume の `config.json` の `predictor.outDir`（既定 `../nakayoshikun/out`）。答え合わせの待ち（`JUDGE_WAIT_MIN` 200分＝22:20 まで）は、erume の夜の待ち（22:00 から30分）に間に合う最後に合わせてある。judge.json には答え合わせの4本値（prev_close・open・high・low・close）も載せ、erume が「一時S高（○円）」などを書くのに使う。

### 予想が出たらすぐ配信する

`config/outputs.toml` の `[notify]` を `enabled = true` にすると、予想を書き終えて `_DONE` を置いた直後に、
`[[notify.targets]]` に並べた送り先へすぐ送る（6:50 の erume の自動実行を待たない）。答え合わせの後も送るなら `kinds = ["predict", "judge"]`。

| type | 送るもの |
| --- | --- |
| `discord` | Discord の Webhook に、上位の銘柄（方向ごとに `top` 件）を文字で |
| `slack` | Slack の Incoming Webhook に、同じ文字を |
| `webhook` | 任意の URL に JSON（文字 `text` と predict.json の中身 `payload`） |
| `command` | 任意のコマンドを起動（例: erume の `deliver.mjs`。`{date}` `{strategy}` `{erume_kind}` `{json}` などが置き換わる） |

- URL・トークンは `outputs.toml` に書かない。環境変数（`url_env` にその名前）か、git に入らない `config/outputs.local.toml` に `[notify]` ごと書く（`outputs.toml` に重なる）。
- 送り先ごとに `strategies`・`kinds` で絞れる（erume は `strategies = ["stop_next_day"]` など）。
- 送れなくても予想・`_DONE`・終了コードは変わらない。結果は `out/日付/パターン/notify.json` と `run.log` に残る。
- 同じ日・同じパターンで送れた送り先には、流し直しても二度送らない（`once = true`）。一時的に止めるなら環境変数 `NAKAYOSHI_NOTIFY=0`。
- 止まった日（`_DONE` なし）は送らない。`on_fail = true` なら「止まりました（終了コード）」を送る。
- erume の起動と Discord を両方使う見本は `config/outputs.local.toml.example`（`config/outputs.local.toml` にコピーして erume の場所を直し、Discord の URL を環境変数 `NAKAYOSHI_DISCORD_WEBHOOK` に入れる）。
- erume をすぐ起動しても、すぐ配信するか 7:00 の一斉配信に登録するかは erume 側の設定しだい。

登録は一括セットアップ（1章）がやる。時刻は `config/setup.toml` の `[schedule]`（変えたら setup をもう一度）。
Windows はタスク スケジューラ（「タスク スケジューラ ライブラリ」の「仲良し君 …」）、macOS / Linux は crontab の
`# >>> nakayoshikun` 〜 `# <<< nakayoshikun <<<` の区画に入る（区画の外の行には触らない）。
手で登録するなら、Linux / macOS は `scripts/crontab.example` を `crontab -e` に貼り、Windows はコマンド プロンプトで次のように実行する（パスは置き換える）。

```
schtasks /Create /TN "仲良し君 予想" /TR "C:\path\to\nakayoshikun\scripts\daily_predict.bat" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 06:00
schtasks /Create /TN "仲良し君 答え合わせ" /TR "C:\path\to\nakayoshikun\scripts\daily_judge.bat" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 19:00
```

### 運用チェック（`python -m stoppred doctor`）

抽出ロイド君 → 仲良し君 → erume はファイルだけでつながっているので、どこかが動いていなくても、それぞれは自分の仕事が終わったと言うだけになる。
運用チェックは、毎日の流れが本当に回っているかを、読むだけで1回で確かめる（何も書き換えない）。
メイン画面の「保守」の「運用チェック」（表示している日まで）か、`python -m stoppred doctor`（今日まで）。結果は画面と `out/doctor.log` に出る。

| 見るところ | 中身 |
| --- | --- |
| この PC の準備 | Python・ライブラリの版（pandas 4 は .xls が読めないので ✗）・休場日カレンダーに今年と来年があるか・抽出ロイド君の場所と取得記録・毎日の自動実行の登録 |
| 営業日ごと（既定は直近5営業日） | 抽出ロイド君の「大引け後」（前営業日 17:30）と「予想直前」（5:30）が何時に動いたか、前営業日の夜間PTS（`FSA四本値_夜`）が何時に取れたか（予想の待ち 6:30 に間に合ったか）、答え合わせ用の当日の4本値が何時までに入ったか（答え合わせの待ち 22:20 に間に合ったか）。仲良し君の予想・答え合わせの終了コードと時刻、自動実行で動いたか（`out/daily.log`）、erume などへの知らせ（`notify.json`）が届いたか |
| erume への受け渡し | out フォルダの場所、`[notify]` の送り先（command の cwd があるか・Webhook の URL があるか）、`config/gui.toml` の `image_dirs` |
| まとめ | ✗（止まっている）・⚠（気をつける）を問題ごとに日付を並べて出し、それぞれの対応を → で書く |

- 終了コードは ✗ が無ければ 0、あれば 1。`--days 10` でさかのぼる日数、`--date` で最後の日、`--json` で機械向け、`--no-schedule` で自動実行の登録を調べない。
- 予想・答え合わせの待ちの時刻より前の日は「まだ」と出し、✗ にしない。使い始める前の日は ✗ が並ぶので、使い始めて数日たってから見る。
- 夜間PTSが朝に間に合うか・4本値が夜に間に合うかは日によって違う（2章の時刻の表・`docs/データ棚卸し_2026-12-08.md`）。⚠ が続くなら、`config/setup.toml` の時刻を変えるか、その日はメイン画面から手で流す。

初回の較正は、過去の運用の予想記録からもできる:
`python -m stoppred calibrate --records tests/fixtures/records/予想記録.csv --from 2026-10-09`
（予想記録と提供スペースの CSV が1本につながったファイルを渡しても、予想記録の部分だけを読む）

## 8. テスト

`python -m pytest` で全部を確かめる。`tests/fixtures/records/` の予想記録680件で確度の再現率（90%以上）と
組み合わせ別到達率を、A の合成データ（`tests/synth.py`）で predict → judge の通しを確かめている。
12/07 の実データ（`tests/fixtures/2026-12-07/`）で提供スペース20行の答え合わせを、12/09 の実ファイル（`tests/fixtures/jpx_json/`）で
`JPX株価_<コード>.json` の読み込みを確かめている。xlrd が入っていないと 12/07 のテストの一部が落ちる（`pip install -e ".[dev]"` で入る）。
GitHub の自動テスト（`.github/workflows/test.yml`）は 2026-12-20 から止めてある（Actions の設定で無効。docs/DECISIONS.md D-29）。PR を出す前に手元で Python 3.11 と 3.13 の全テストを流す（docs/DEVELOPMENT.md 1章）。
