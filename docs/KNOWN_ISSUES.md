# 既知の問題（KNOWN_ISSUES）

2026-12-13 の調査（main `4969cd2`）で見つけたもの。調査のときは1つも直していない（プログラム・設定・BAT は変えない決まりのため）。
同じ日の修正の作業（PR #67、基準 main `91c86e6`）で、安全に直せるものは直した。状態の列の「解決」は実際に動かして確かめたもの（[TEST_REPORT.md](TEST_REPORT.md) 8章）。
残したものは、残した理由を状態の列に書いた。直したら、この表の状態と [CHANGELOG.md](CHANGELOG.md)・[TEST_REPORT.md](TEST_REPORT.md) を更新する。

重さ: 高＝使う人の作業が止まる ／ 中＝条件しだいで困る ／ 低＝資料・テスト・見た目の食い違い

| ID | 重さ | 問題 | 根拠（どこで見たか） | 影響 | 対処の案（調査のとき） | 状態 |
|---|---|---|---|---|---|---|
| KI-01 | 低 | 画面のテストの一部が、tkinter の無い Python では skip されずに落ちる。`tests/test_zoom.py` はモジュールの先頭で `stoppred.gui.zoom`（中で `import tkinter`）を読むので、収集の段階で pytest 全体が止まる。`tests/test_gui.py::test_help_covers_every_widget` も `stoppred.gui.app` を import して失敗する | TEST_REPORT T-01・T-01b | tkinter の無い環境（一部の Linux・CI 以外の環境）で `python -m pytest` が赤になる。Windows の python.org 版は tkinter 入りなので通常は起きない | 他の画面テストと同じく `pytest.importorskip("tkinter")` などで飛ばす | **解決**（PR #67）: 2つのテストを `pytest.importorskip("tkinter")` で飛ばすようにした。tkinter の無い Python 3.13 で全体が流れることを確かめた（TEST_REPORT U-02） |
| KI-02 | 低 | Tcl/Tk 9.0 の環境で `tests/test_zoom.py::test_zoom_buttons_keys_and_saved` が失敗（160% でも Treeview の行の高さが 18 のまま） | TEST_REPORT T-02。GitHub の CI（Tk 8.6 系と見られる）では成功 | Tk 9 では表示倍率を上げても表の行の高さが変わらない可能性（画面での目視は未確認） | Tk 9 での行の高さの決まり方を調べる | 未確認（原因）: 今回の環境は Tk 8.6 で再現できない。Tk 9 の Python を使う PC で目視が要る。Windows の python.org 版 3.12 は Tk 8.6 なので、今は影響しない見込み |
| KI-03 | 中 | `setup.sh`（macOS / Linux）は毎回 `pip install --upgrade pip` と `pip install -e ".[dev]"` を流す。Windows の `setup.bat` は「足りないときだけ入れる・アップグレードしない」になっていて、ふるまいが違う | setup.sh 35〜36 行・setup.bat 62〜70 行 | 指示書の「無条件のアップグレード・再インストールは禁止」に macOS / Linux 側が合っていない | setup.bat と同じく `launcher deps` で確かめてから入れる | **解決**（PR #67）: setup.sh も `launcher deps` で確かめ、足りないときだけ入れる。pip のアップグレードをやめた。tkinter の入った Python を先に選ぶ。2回目は「そろっています（入れ直しはしません）」になるのを確かめた（U-03） |
| KI-04 | 低 | `.ods`（LibreOffice）を読むには odfpy が要るが、pyproject.toml の依存にも setup にも入っていない。tests/fixtures/2026-12-07 の .ods は読めず、diagnose / check-layout が終了コード5になる | stoppred/loaders/__init__.py 108 行・TEST_REPORT R-18・R-19 | .ods を置いたときだけ「読めない」と出る（予想は他のファイルで続く）。README には「odfpy があれば」と書いてある | 任意の依存として pyproject に書く、または今のまま資料に明記 | **解決**（仕様として）: pyproject に任意の依存 `[ods]`（odfpy）を足し、読めないときの表示に入れ方を出す。setup は入れない（.ods を使う人だけ入れる＝軽い） |
| KI-05 | 低 | `stoppred/errorcodes.py` の説明文が「tests/test_errorcodes.py が見張る」と書くが、そのファイルは無い。実際の検査は `tests/test_intake_dock_codes.py` | errorcodes.py 9 行 | 資料の食い違いだけ | 説明文のファイル名を直す | **解決**（PR #67）: 説明文のファイル名を tests/test_intake_dock_codes.py に直した |
| KI-06 | 低 | `health_check.bat` の説明は「何も起動・終了しない。調べて結果を出すだけ」だが、`data/raw/`・`out/` が無いと作る | TEST_REPORT R-27（「フォルダ data/raw/ を作った」） | 害は無いが、説明と違う | 説明に「足りないフォルダは作る」と書く | **解決**（PR #67）: health_check.bat の説明に「足りない out・logs・data/raw のフォルダだけは作る」と書いた |
| KI-07 | 中 | ライブラリの説明に Pillow が抜けている所がある（README 1章「pandas・openpyxl・xlrd・pytest」、setup.bat の先頭の説明、setup.sh の表示） | README.md 26 行・setup.bat 6 行・setup.sh 4 行と 34 行 | 資料だけの食い違い（実際は pyproject の依存で Pillow も入る） | 表記に Pillow を足す | **解決**（PR #67）: README・setup.bat・setup.sh・CI の説明に Pillow を足した |
| KI-08 | 中 | Windows 実機での検証の記録が見つからない。一括起動・終了・タスク スケジューラ・ショートカットは Linux で中身の Python を確かめただけ | TEST_REPORT 4章 | Windows だけで起きる不具合が残っている可能性 | [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) の Windows の項目を実機で通す | 未確認: Windows 実機はこの環境に無い。代わりに GitHub の CI に Windows のジョブを足した（KI-12）。BAT・タスク スケジューラ・ショートカットは利用者の PC で [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) を通す必要がある |
| KI-09 | 中 | バージョン番号が 0.1.0 のまま一度も上がっていない。タグ・GitHub Release も無い。配布 zip の名前は「latest_日付」 | pyproject.toml・`git ls-remote --tags` が空 | どの版を使っているか後から分からない | [PROJECT_RULES.md](PROJECT_RULES.md) の版の決まりで今後管理する | 今回から管理開始（版を上げるのは配布のとき。PR #67 は CHANGELOG の「未リリース」にためた） |
| KI-10 | 低 | release/ の `nakayoshikun_latest_20261212.zip` は古い版（PR #52 以降が無い）なのに名前に latest が付いている | RELEASE_NOTES.md | 古い方を使ってしまうおそれ | 古い zip の名前を変えるか消す（ユーザーの判断） | ユーザーの判断待ち: 共有フォルダの配布物の名前を変える・消すのは利用者の持ち物なので、勝手にしない |
| KI-11 | 中 | 1週間保有（hold_1week）・長期目線（long_term）の閾値は検証前の仮置き（`rule_version = "v0-draft"`）。補助スコア4つは加点幅 0（無効） | strategies/*.toml | これらの予想は根拠が弱い | 答え合わせの記録がたまったら calibrate で見直す | 仕様（未検証）: 閾値は答え合わせの記録がたまってから calibrate で見直すもので、今決められない |
| KI-12 | 低 | CI は Linux（ubuntu）だけで、Windows のジョブが無い | .github/workflows/test.yml | Windows だけの不具合を CI で拾えない | windows-latest を足す | **対応**（PR #67）: CI に `pytest-windows`（windows-latest・Python 3.12）を足した。結果は TEST_REPORT U-07 |
| KI-13 | 低 | README 6章の設定ファイルの表に、control.toml・ai.toml・store.toml・predict_types.toml・marks.toml・collect.toml が無い（それぞれ別の章には説明がある） | README.md 6章 | 一覧から探しにくい | [CONFIGURATION.md](CONFIGURATION.md) に全部まとめた | 資料で補った |
| KI-14 | 低 | 依存の pandas に上限 `<4` がある（pandas 4 で .xls を読む xlrd の扱いが変わる予定のため、とコメント） | pyproject.toml | 将来 pandas 4 にすると東証の .xls が読めなくなるおそれ | pandas 4 が出たら確かめる | 注意として記録（pandas 4 が出たら確かめる） |
| KI-15 | 中 | メイン画面を `main.bat`・デスクトップの「仲良し君」で開くと、起動の記録（logs/run/gui.json）が付かない。そのため `start_all.bat` はその画面に気づかず2つ目を開き、`stop_all.bat` はその画面を止めない（health_check も「止まっている」と出す） | TEST_REPORT R-28（Linux で再現）。launcher.py の find_running は gui の記録が無いと探さない（watch だけは out/monitor/watch.json を見る） | 画面が2つ開く・一括終了しても画面が残る | main.bat も launcher 経由にする、または gui も状態ファイルで見つける | **解決**（PR #67）: メイン画面がどこから開いても自分でロック `logs/run/gui.lock` を持ち、記録 `logs/run/gui.json` を書く。2つ目は開かず、開いている画面を前に出す。start_all は2つ目を開かず、stop_all・health_check が見つける。Linux で main.sh → start_all → main.sh → stop_all を確かめた（U-04）。Windows 実機は未確認（KI-08） |
| KI-16 | 低 | SQLite（data/store/nakayoshi.sqlite）には古い日を消す機能が無い。`cleanup` は data/raw などを保持日数で消すが、SQLite には入力ファイルの圧縮コピーが残り続ける | stoppred/cleanup.py に SQLite の処理が無い。core/store.py の DELETE は同じ日の入れ替えだけ | 長く使うとファイルが大きくなる（今回の試験では 12/07 の1日分と setup の合成データで約 9 MB） | 保持日数を決めて消す機能を足すか、手で消す手順を決める | **解決**（PR #67）: `[cleanup] store_keep_days`（設定 → オプション）を足した。既定 0＝消さない（安全側）。1 以上なら「いらないデータの削除」で古い日の files・loads・t_<表> を消して VACUUM。試して 4.0 MB → 0.2 MB を確かめた（U-05） |
| KI-17 | 低 | 既存の資料 `docs/提供スペース画像の仕様.md` が画像 `見本_的中記録_8列_20261208.png` を同じフォルダから表示しようとするが、その画像はリポジトリに無い（プロジェクトの共有フォルダ screenshots/画像見本_仕様どおり/ に `的中記録_8列_20261208.png` という似た名前の画像はある） | 今回の資料のリンク検査（docs/ の全 .md のリンクを辿った） | その資料を開くと画像が出ない | 画像を docs/ に入れるか、リンクを外す | ユーザーの判断待ち: 資料が指す「見本」は利用者が渡した仕様の画像で、リポジトリにも共有フォルダにも同じ名前の物が無い。共有フォルダの似た名前の画像は仲良し君が描いた見本なので、取り違えないよう差し替えていない。元の画像を docs/ に置くか、リンクを外すかを決めてほしい |
## 未確認事項（調べたが確かめられなかったこと）

- Windows 実機での全体の動き（KI-08）。
- 抽出ロイド君・erume と実際につないだときの通しの動き（この環境に無い）。
- Tk 9.0 で表示倍率を上げたときの画面の見た目（KI-02）。
- 予想の当たり外れの最新の成績（records.csv は利用者の PC にあり、リポジトリには無い）。
- 実運用の PC にある `config/*.local.toml` の中身（git に入っていない）。
