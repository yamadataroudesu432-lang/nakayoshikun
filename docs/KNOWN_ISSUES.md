# 既知の問題（KNOWN_ISSUES）

2026-12-13 の調査（main `4969cd2`。PR #66 のマージ後に main `91c86e6` で見直し、KI-18 を足した）で見つけたもの。**今回の作業では1つも直していない**（プログラム・設定・BAT は変えない決まりのため）。
直すときは別の作業として行い、直したらこの表の状態と [CHANGELOG.md](CHANGELOG.md)・[TEST_REPORT.md](TEST_REPORT.md) を更新する。

重さ: 高＝使う人の作業が止まる ／ 中＝条件しだいで困る ／ 低＝資料・テスト・見た目の食い違い

| ID | 重さ | 問題 | 根拠（どこで見たか） | 影響 | 対処の案（未実施） | 状態 |
|---|---|---|---|---|---|---|
| KI-01 | 低 | 画面のテストの一部が、tkinter の無い Python では skip されずに落ちる。`tests/test_zoom.py` はモジュールの先頭で `stoppred.gui.zoom`（中で `import tkinter`）を読むので、収集の段階で pytest 全体が止まる。`tests/test_gui.py::test_help_covers_every_widget` も `stoppred.gui.app` を import して失敗する | TEST_REPORT T-01・T-01b | tkinter の無い環境（一部の Linux・CI 以外の環境）で `python -m pytest` が赤になる。Windows の python.org 版は tkinter 入りなので通常は起きない | 他の画面テストと同じく `pytest.importorskip("tkinter")` などで飛ばす | 未対応 |
| KI-02 | 低 | Tcl/Tk 9.0 の環境で `tests/test_zoom.py::test_zoom_buttons_keys_and_saved` が失敗（160% でも Treeview の行の高さが 18 のまま） | TEST_REPORT T-02。GitHub の CI（Tk 8.6 系と見られる）では成功 | Tk 9 では表示倍率を上げても表の行の高さが変わらない可能性（画面での目視は未確認） | Tk 9 での行の高さの決まり方を調べる | 未確認（原因） |
| KI-03 | 中 | `setup.sh`（macOS / Linux）は毎回 `pip install --upgrade pip` と `pip install -e ".[dev]"` を流す。Windows の `setup.bat` は「足りないときだけ入れる・アップグレードしない」になっていて、ふるまいが違う | setup.sh 35〜36 行・setup.bat 62〜70 行 | 指示書の「無条件のアップグレード・再インストールは禁止」に macOS / Linux 側が合っていない | setup.bat と同じく `launcher deps` で確かめてから入れる | 未対応 |
| KI-04 | 低 | `.ods`（LibreOffice）を読むには odfpy が要るが、pyproject.toml の依存にも setup にも入っていない。tests/fixtures/2026-12-07 の .ods は読めず、diagnose / check-layout が終了コード5になる | stoppred/loaders/__init__.py 108 行・TEST_REPORT R-18・R-19 | .ods を置いたときだけ「読めない」と出る（予想は他のファイルで続く）。README には「odfpy があれば」と書いてある | 任意の依存として pyproject に書く、または今のまま資料に明記 | 仕様として扱うか未決 |
| KI-05 | 低 | `stoppred/errorcodes.py` の説明文が「tests/test_errorcodes.py が見張る」と書くが、そのファイルは無い。実際の検査は `tests/test_intake_dock_codes.py` | errorcodes.py 9 行 | 資料の食い違いだけ | 説明文のファイル名を直す | 未対応 |
| KI-06 | 低 | `health_check.bat` の説明は「何も起動・終了しない。調べて結果を出すだけ」だが、`data/raw/`・`out/` が無いと作る | TEST_REPORT R-27（「フォルダ data/raw/ を作った」） | 害は無いが、説明と違う | 説明に「足りないフォルダは作る」と書く | 未対応 |
| KI-07 | 中 | ライブラリの説明に Pillow が抜けている所がある（README 1章「pandas・openpyxl・xlrd・pytest」、setup.bat の先頭の説明、setup.sh の表示） | README.md 26 行・setup.bat 6 行・setup.sh 4 行と 34 行 | 資料だけの食い違い（実際は pyproject の依存で Pillow も入る） | 表記に Pillow を足す | 未対応 |
| KI-08 | 中 | Windows 実機での検証の記録が見つからない。一括起動・終了・タスク スケジューラ・ショートカットは Linux で中身の Python を確かめただけ | TEST_REPORT 4章 | Windows だけで起きる不具合が残っている可能性 | [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) の Windows の項目を実機で通す | 未確認 |
| KI-09 | 中 | バージョン番号が 0.1.0 のまま一度も上がっていない。タグ・GitHub Release も無い。配布 zip の名前は「latest_日付」 | pyproject.toml・`git ls-remote --tags` が空 | どの版を使っているか後から分からない | [PROJECT_RULES.md](PROJECT_RULES.md) の版の決まりで今後管理する | 今回から管理開始 |
| KI-10 | 低 | release/ の `nakayoshikun_latest_20261212.zip` は古い版（PR #52 以降が無い）なのに名前に latest が付いている | RELEASE_NOTES.md | 古い方を使ってしまうおそれ | 古い zip の名前を変えるか消す（ユーザーの判断） | 未対応 |
| KI-11 | 中 | 1週間保有（hold_1week）・長期目線（long_term）の閾値は検証前の仮置き（`rule_version = "v0-draft"`）。補助スコア4つは加点幅 0（無効） | strategies/*.toml | これらの予想は根拠が弱い | 答え合わせの記録がたまったら calibrate で見直す | 仕様（未検証） |
| KI-12 | 低 | CI は Linux（ubuntu）だけで、Windows のジョブが無い | .github/workflows/test.yml | Windows だけの不具合を CI で拾えない | windows-latest を足す | 未対応 |
| KI-13 | 低 | README 6章の設定ファイルの表に、control.toml・ai.toml・store.toml・predict_types.toml・marks.toml・collect.toml が無い（それぞれ別の章には説明がある） | README.md 6章 | 一覧から探しにくい | [CONFIGURATION.md](CONFIGURATION.md) に全部まとめた | 資料で補った |
| KI-14 | 低 | 依存の pandas に上限 `<4` がある（pandas 4 で .xls を読む xlrd の扱いが変わる予定のため、とコメント） | pyproject.toml | 将来 pandas 4 にすると東証の .xls が読めなくなるおそれ | pandas 4 が出たら確かめる | 注意として記録 |
| KI-15 | 中 | メイン画面を `main.bat`・デスクトップの「仲良し君」で開くと、起動の記録（logs/run/gui.json）が付かない。そのため `start_all.bat` はその画面に気づかず2つ目を開き、`stop_all.bat` はその画面を止めない（health_check も「止まっている」と出す） | TEST_REPORT R-28（Linux で再現）。launcher.py の find_running は gui の記録が無いと探さない（watch だけは out/monitor/watch.json を見る） | 画面が2つ開く・一括終了しても画面が残る | main.bat も launcher 経由にする、または gui も状態ファイルで見つける | 未対応 |
| KI-16 | 低 | SQLite（data/store/nakayoshi.sqlite）には古い日を消す機能が無い。`cleanup` は data/raw などを保持日数で消すが、SQLite には入力ファイルの圧縮コピーが残り続ける | stoppred/cleanup.py に SQLite の処理が無い。core/store.py の DELETE は同じ日の入れ替えだけ | 長く使うとファイルが大きくなる（今回の試験では 12/07 の1日分と setup の合成データで約 9 MB） | 保持日数を決めて消す機能を足すか、手で消す手順を決める | 未対応 |
| KI-17 | 低 | 既存の資料 `docs/提供スペース画像の仕様.md` が画像 `見本_的中記録_8列_20261208.png` を同じフォルダから表示しようとするが、その画像はリポジトリに無い（プロジェクトの共有フォルダ screenshots/画像見本_仕様どおり/ に `的中記録_8列_20261208.png` という似た名前の画像はある） | 今回の資料のリンク検査（docs/ の全 .md のリンクを辿った） | その資料を開くと画像が出ない | 画像を docs/ に入れるか、リンクを外す | 未対応 |
| KI-18 | 中 | メイン画面の別スレッドから tkinter の `after` を呼んでいる所がある。tkinter は画面を作ったスレッド以外から呼ぶと、まれにプロセスごと落ちる（Segmentation fault） | main `91c86e6` の全テストを xvfb（Python 3.12・Tk 9.0）で流したとき、1回目が tests/test_links.py::test_main_window_shows_links_and_toggle の途中で `Fatal Python error: Segmentation fault`（終了コード 139）で止まった。Python の表示では、落ちたのは別スレッドで動く stoppred/gui/app.py の links_now の work（2919 行 `self.tk.after(0, self._links_poll)`）。2回目の全テストは通り、test_links.py だけを3回流しても3回とも通った（まれに起きる）。同じ形がカレンダーを開く処理（1538・1541 行）にもある。`4969cd2` にも同じコードがあり、PR #62・#64・#66 で入ったものではない | まれに画面が落ちる（つながりの確認・カレンダーを開いたとき）。テストがまれに落ちる | 別スレッドは queue に入れるだけにして、画面側の定期の見回り（今もある `_links_poll`）で受け取る | 未対応 |

## 未確認事項（調べたが確かめられなかったこと）

- Windows 実機での全体の動き（KI-08）。
- 抽出ロイド君・erume と実際につないだときの通しの動き（この環境に無い）。
- T_N_E を抽出ロイド君・erume と一緒に使ったときの通しの動き（仲良し君の側だけを確かめた。erume が `提供画像/予想画像/<予想日>.png` を読むことは erume のリポジトリを見ていないので未確認）。
- OneDrive に移したデスクトップでの T_N_E の場所の決まり方（Windows でしか確かめられない）。
- Tk 9.0 で表示倍率を上げたときの画面の見た目（KI-02）。
- 予想の当たり外れの最新の成績（records.csv は利用者の PC にあり、リポジトリには無い）。
- 実運用の PC にある `config/*.local.toml` の中身（git に入っていない）。
