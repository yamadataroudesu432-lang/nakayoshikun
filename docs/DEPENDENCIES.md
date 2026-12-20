# 依存ライブラリ・外部サービス（DEPENDENCIES）

基準: main `91c86e6`（PR #66 まで）の `pyproject.toml`・コードの import・BAT。版は「求める範囲」と「今回の検証で入った版」を分けて書く。

## 1. Python

| 項目 | 内容 |
|---|---|
| 求める版 | 3.11 以上（pyproject.toml `requires-python = ">=3.11"`。`tomllib` を使うため） |
| setup.bat が探す順 | py -3.13 → py -3.12 → py -3.11 → py -3 → python → %LOCALAPPDATA%\Programs\Python\Python3* |
| 無いとき | winget で Python 3.12（`Python.Python.3.12`、ユーザー単位）を入れる |
| CI | 3.11・3.13（ubuntu）と Windows 3.12。2026-12-20 から止めてある（D-29）。代わりに手元で 3.11・3.13 を流す |
| 今回の検証 | 3.13.18（tkinter なし）・3.12.13（Tk 9.0） |
| 仮想環境 | `.venv`（このフォルダ専用。setup が作る） |

## 2. Python ライブラリ

| ライブラリ | 求める版（pyproject） | 必須/任意 | 使い道 | 今回入った版 |
|---|---|---|---|---|
| pandas | >=2.0,<4 | 必須 | 表の読み書きすべて。上限は「pandas 4 は .xls を読む xlrd を外す予定」のため | 3.1.2 |
| openpyxl | >=3.1 | 必須 | .xlsx の読み書き（predict.xlsx・export） | 3.1.5 |
| xlrd | >=2.0 | 必須 | 東証の .xls（空売り規制・権利落ち） | 2.0.2 |
| Pillow | >=10 | 必須 | 提供スペースの画像（描くときだけ読む） | 13.0.0 |
| pytest | >=7（`[dev]`） | 開発用（setup は入れる） | テスト | 9.2.0 |
| tkinterdnd2 | >=0.4（`[dnd]`） | 任意 | 左下のドラッグ＆ドロップ（無ければクリックで選ぶ） | 入れていない |
| odfpy | >=1.4（`[ods]`） | 任意（setup は入れない） | .ods を読む（無いと .ods だけ読めず、原因と入れ方を表示。入れるときは `.venv` の `python -m pip install -e ".[ods]"`） | 入れていない |
| numpy・python-dateutil・tzdata・et_xmlfile | pandas・openpyxl が連れてくる | 間接 | — | 2.5.5 ほか |

標準ライブラリで済ませているもの: tkinter（画面）・sqlite3（DB）・urllib（通信）・tomllib（設定）・zipfile・zlib・hashlib・logging・subprocess・concurrent.futures。

- 入れ方: setup.bat は `launcher deps` で足りないときだけ `pip install -e ".[dev]"`（アップグレードしない）。setup.sh も同じく足りないときだけ入れ、pip 自体もアップグレードしない（2026-12-13 に KI-03 を直した。setup.sh は tkinter の入った Python を先に選ぶ）。
- 版を固定するファイル（requirements.txt・lock）は無い。下限だけの指定なので、入れた日によって版が変わる。

## 3. 外部のプログラム（OS 側）

| もの | 使う所 | 無いとき |
|---|---|---|
| winget | setup.bat（Python が無いとき） | python.org から入れるよう案内 |
| schtasks（タスク スケジューラ） | setup（Windows の自動実行登録） | 登録できないと表示 |
| PowerShell | setup（ショートカット作成）・scripts/*.bat（日本時間の日付） | ショートカットは cscript の予備あり（PR #60） |
| crontab | setup.sh（macOS / Linux の自動実行） | 登録できないと表示 |
| taskkill | stop_all（Windows の強制終了） | — |
| Tcl/Tk | 画面（Python に同梱） | main.bat が原因と対処を表示 |
| Windows のデスクトップの場所（SHGetKnownFolderPath → レジストリ User Shell Folders → %USERPROFILE%） | setup のショートカット・T_N_E の場所（tne.py が tools/setup_env.py の desktop_dir を使う） | ~/Desktop・~/OneDrive/Desktop などの候補で探す |
| ハードリンク（os.link） | T_N_E への写し（同じドライブのとき） | 別ドライブ・作れないときは普通のコピー |

## 4. 外部サービス・アプリ

| 相手 | つながり方 | 必須か |
|---|---|---|
| 抽出ロイド君（extractor-droid-no1、別リポジトリ） | ファイル（output/manifest/*.json と取得したファイル、data・output の中の日付フォルダを読む）。自動抽出オンのときだけ `python cli.py run --mode …` を起動 | 任意（手で置けば不要） |
| erume（別リポジトリ） | ファイル（out/ の _DONE・predict.json を erume が読む。T_N_E があれば `T_N_E/仲良し君out/提供画像/` の画像も）。`[notify]` の command で起動もできる | 任意 |
| T_N_E（デスクトップの受け渡しフォルダ） | ファイル（`抽出ロイド君out`・`仲良し君in` を読み、`仲良し君out` に置く）。フォルダがあるときだけ | 任意（無ければ何もしない） |
| 内閣府の祝日 CSV | HTTPS（calendar） | 任意（取れなければ計算） |
| Google Fonts | HTTPS（fonts） | 任意（無ければ画像のフォントが既定のもの） |
| Discord・Slack・任意の Webhook | HTTPS（`[notify]`、既定オフ） | 任意 |
| Ollama・LM Studio（ローカルAI） | http://127.0.0.1（既定オフ） | 任意 |
| PyPI | setup の pip | 初回だけ |

## 5. 使っていないもの

Web フレームワーク・HTTP サーバー・サーバー型 DB・ORM・機械学習ライブラリ・クラウドの API キーは使っていない（コードの import に無い）。予想に AI は使わない。
