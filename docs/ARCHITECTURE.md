# システム構成（ARCHITECTURE）

基準: main `91c86e6`（PR #66 まで）。コードの import と、設定・BAT の中身から描いた。

## 1. 全体（3つのアプリはファイルだけでつながる）

```mermaid
flowchart LR
  subgraph EX["抽出ロイド君（別アプリ・別リポジトリ）"]
    EXO["output/<br/>manifest/*.json（取得記録）<br/>raw/<日付>/ のファイル"]
    EXD["data/・output/ の中の<br/>日付フォルダ（D と T だけ読む）"]
  end
  subgraph TNE["デスクトップの T_N_E（3つのアプリの受け渡し。あるときだけ使う）"]
    TEXO["抽出ロイド君out/<br/>manifest/・Raw/<日付>原本・加工"]
    TIN["仲良し君in/<日付>/"]
    TOUT["仲良し君out/<br/>提供画像/予想画像・結果画像/<日>.png<br/>予想銘柄タイプ<番号>_<名前>/<日>/"]
  end
  subgraph NK["仲良し君（このリポジトリ）"]
    COL["collect"]
    RAW["data/raw/<日付>/"]
    W["watch（常駐・軽い見張り役）"]
    P["predict / judge"]
    DB[("data/store/nakayoshi.sqlite")]
    H["data/history/<パターン>/records.csv"]
    OUT["out/<日付>/<パターン>/<br/>predict.json・_DONE・judge.json・_JUDGED"]
    MON["out/monitor/（状態・出来事）"]
    GUI["メイン画面 gui（tkinter）"]
  end
  subgraph ER["erume（別アプリ・別リポジトリ）"]
    ERS["predictor.outDir を読んで配信"]
  end
  EXO -->|コピー| COL --> RAW
  EXD -->|"コピー（core/dayfolders.py）"| COL
  TEXO -->|コピー| COL
  TIN -->|コピー| COL
  P -->|"写し（tne.py・同じドライブならハードリンク）"| TOUT
  TOUT -->|"<日>.png を読む"| ERS
  USER["手で置く・zip・ドラッグ＆ドロップ"] --> RAW
  RAW --> W --> P
  RAW --> P
  P --> DB
  P --> OUT
  P --> H
  OUT -->|_DONE を見て読む| ERS
  P -.->|"[notify]（既定オフ）<br/>command / Webhook"| ERS
  W --> MON
  GUI -->|"python -m stoppred …<br/>を別プロセスで"| P
  GUI --> MON
```

- ネットワーク・ポートは使わない（[DEPENDENCIES.md](DEPENDENCIES.md) の例外: セットアップ時のダウンロード、任意のローカルAI、任意の Webhook、URL の一括解析）。
- 抽出ロイド君のフォルダには書き込まない（読む・コピーするだけ。自動抽出をオンにしたときだけ、そのフォルダで `python cli.py run` を流す）。
- T_N_E（`stoppred/tne.py`、2026-12-13 ユーザー指定の決まり）: データを渡すときは「ツール名in」に置き、取りに行くときは「ツール名out」を探す。仲良し君が書くのは `仲良し君out/` だけ（セットのときは中のフォルダも作る）。T_N_E のフォルダが無い PC では何もしない（勝手に作らない）。

## 2. プロセス

| プロセス | 起動のしかた | 常駐 | 二重起動の防止 | 止め方 |
|---|---|---|---|---|
| 自動読み込み（watch） | start_all.bat・ログオン時のタスク・`python -m stoppred watch` | する | `out/watch.lock` | stop_all.bat（quit_watch.request → 15 秒後に強制） |
| 分析・予想（watch の子） | watch がファイルの組の変化で起動 | しない（終わればメモリを返す） | — | `python -m stoppred stop`・画面の「分析の中断」 |
| メイン画面（gui） | start_all.bat・main.bat・デスクトップの「仲良し君」 | する（窓） | どこから開いても logs/run/gui.lock と gui.json で防ぐ（2つ目は開いている方を前に出す。2026-12-13、KI-15） | 窓を閉じる・stop_all.bat（どこから開いたものでも） |
| 画面のボタンの処理 | gui が `python -m stoppred …` を子プロセスで | しない | 画面のボタンを押せなくする | ■ 中止 |
| 毎日の自動実行 | タスク スケジューラ（cron）→ scripts/*.bat | しない | — | — |
| launcher | start_all / stop_all / health_check.bat | しない | — | — |

## 3. パッケージの構成（stoppred/）

```mermaid
flowchart TB
  MAIN["__main__.py（CLI 30 コマンド）"] --> API["api.py（predict / judge の入口）"]
  API --> REG["strategies/registry.py"]
  REG --> SND["strategies/stop_next_day"]
  REG --> H1["strategies/hold_1week"]
  REG --> LT["strategies/long_term"]
  SND --> FEAT["features/（特徴量）"]
  FEAT --> LOAD["loaders/（論理名ごとの読み込み）"]
  LOAD --> CORE["core/（discover・layout・gates・calendar・io_utils・unzip・store …）"]
  SND --> PLUG["plugins/（補助スコア）"]
  API --> WR["writers/（json・xlsx・log・status・notify・image・factcheck）"]
  API --> STORE["core/store.py → SQLite"]
  MAIN --> EV["evaluate/（judge・metrics・backtest・calibrate）"]
  MAIN --> TOOLS["tools/（launcher・setup_env・doctor …）"]
  MAIN --> WATCH["watch.py"]
  MAIN --> GUIP["gui/（app・state・settings・dock …）"]
  MAIN --> PT["ptypes/（予想タイプ → SQLite）"]
  MAIN --> MISC["tne・collect・extractor・links・appwatch・trio・autopilot・link・spool・flightcheck・flightreport・export・imaging・scout・urls・factcheck・cleanup・control・monitor・errorcodes"]
  CONTRACT["contracts.py ★（列定義・終了コード・例外）"] -.-> LOAD & FEAT & SND & WR
```

| 層 | フォルダ | 役目 |
|---|---|---|
| 入口 | `__main__.py`・`api.py` | コマンドの解釈・予想と答え合わせの流れ |
| 入力 | `core/`（dayfolders.py を含む）・`loaders/`・`collect.py`・`extractor.py`・`tne.py`（T_N_E の場所・読む先・置く先） | ファイルを探す・確かめる・読む（列は名前と中身で確かめる） |
| 計算 | `features/`・`strategies/`・`plugins/`・`ptypes/`・`scout.py` | 特徴量 → 条件・確度・順位（数字は toml） |
| 出力 | `writers/`・`imaging.py`・`sheet.py`・`export.py` | ファイル・画像・Excel・配信 |
| 評価 | `evaluate/`・`factcheck.py` | 答え合わせ・バックテスト・較正・ファクトチェック |
| 運用 | `watch.py`・`control.py`・`monitor.py`・`links.py`・`appwatch.py`・`trio.py`・`autopilot.py`・`link.py`・`spool.py`・`flightcheck.py`・`flightreport.py`・`erume_deliver.py`・`tools/`・`cleanup.py`・`urls.py` | 自動読み込み・設定・状態・起動終了・セットアップ・点検・3アプリの見守り（appwatch.py が読み、gui/monitor_window.py が描く） |
| 画面 | `gui/` | tkinter の画面。中身を集める `state.py` は tkinter を使わない。`livelog.py` は右側の中身と入れ替わる「実行中ログ」の画面 |

担当の区分（設計書 15.3）: A＝入力側（core・loaders・features）、B＝判定・出力側（strategies・writers・evaluate・__main__）、★＝二人で決める約束（contracts.py・sources.toml の論理名・predict.schema.json・stoppred/strategies/base.py・pyproject.toml）。

## 4. 予想1回の流れ（predict）

0. predict の前に、前日/当日の日付フォルダとファイルを確かめて標準エラーに出す（core/dayfolders.py の check_days、`[folders] daycheck`。止めない）。
1. 休場日を確かめる（core/calendar.py）。
2. `data/raw/<日付>/` を探す（core/datefmt.py・discover.py）。無ければ SQLite から戻す（core/store.py）。zip は展開（core/unzip.py）。
3. 読んでよいか（core/ready.py）→ 論理名ごとにファイルを選ぶ（sources.toml、md5 で重複を落とす）。
4. 読む（loaders/）・列を確かめる（core/layout.py、config/layouts/）・照合ゲート（core/gates.py）。無い・読めない入力があるときだけ、未使用のファイルの見出しを core/autosub.py で調べ、当てはまったものを同じローダー・同じ検証で読む（何を何で代用したかは out/substitute/代用の記録.csv）。
5. 特徴量（features/）→ パターンの計算（strategies/）→ 補助スコア（plugins/）。
6. 書き出し（writers/、outputs.toml の formats の順。status が最後に _DONE）→ すぐ配信（notify、オンのとき）。提供画像・予想タイプの結果は、T_N_E があれば `仲良し君out/` にも写す（tne.py）。
7. 読んだ表を SQLite に（core/store.py）。悪いファイルの修復プロンプト（core/diagnose.py）。

## 5. 保存場所

| 場所 | 中身 | git |
|---|---|---|
| `config/`・`strategies/`・`schemas/` | 設定・閾値・約束 | 入る（`*.local.toml` は入らない） |
| `data/raw/` | 入力（日付フォルダ） | 入らない |
| `data/history/` | 答え合わせの記録・長期用の TDnet 台帳 | 入らない |
| `data/store/nakayoshi.sqlite` | 入力ファイルの圧縮コピー・読んだ表・予想タイプ | 入らない |
| `out/` | 出力・ログ・状態・修復プロンプト・カレンダー HTML | 入らない |
| `logs/` | 起動・終了の記録・実行中ログ.log | README.txt だけ入る |
| デスクトップの `T_N_E/` | 3つのアプリの受け渡し（[tne] root で場所を変えられる） | リポジトリの外 |
| `assets/fonts/` | 画像用フォント（setup が取る） | 入らない |
| `.venv/` | Python 環境 | 入らない |
