# 資料更新のルール（PROJECT_RULES）

2026-12-13 に導入。目的は、変更のたびに資料の更新を忘れないこと。プログラムの決まり（数字は toml へ、など）は [DEVELOPMENT.md](DEVELOPMENT.md) 2章。

2026-12-19 に、ユーザーの「03｜既存機能保護・機能追加・改修指示書」を 5章・6章として組み込んだ。**機能の追加・改修・不具合の修正のどれでも、5章の手順と6章の報告の形を守る。** GitHub の画面で PR を作ると [.github/pull_request_template.md](../.github/pull_request_template.md) の欄が本文に入るので、それを埋める（コマンドや API で PR を作るときは、雛形の欄を写して書く）。

## 1. 変更の種類ごとに直す資料

| 変更 | 必ず直す資料 | あわせて見る資料 |
|---|---|---|
| 機能を足した | [FEATURES.md](FEATURES.md) | USER_MANUAL・SCREEN_REFERENCE・SPECIFICATION・docs/guide/index.html（章を1つ足す） |
| 仕様を変えた | [SPECIFICATION.md](SPECIFICATION.md) | CONFIGURATION・DECISIONS・docs/設計書.md |
| 操作を変えた（ボタン・メニュー・BAT・手順） | [USER_MANUAL.md](USER_MANUAL.md) | SCREEN_REFERENCE・TROUBLESHOOTING・FAQ・README.md・docs/guide |
| ファイルを足した・消した・動かした | [FILE_REFERENCE.md](FILE_REFERENCE.md) と [ARCHITECTURE.md](ARCHITECTURE.md) | CHANGE_IMPACT |
| 動いたときに作る・書き換えるファイル（out/・data/・logs/・config/*.local.toml・T_N_E）の名前・場所・中身を足した・変えた | [GENERATED_FILES.md](GENERATED_FILES.md) | API_REFERENCE（ほかのアプリが読むもの）・BACKUP_RESTORE・cleanup の対象 |
| 抽出ロイド君の取得一覧の新しい版が来た | docs/抽出ロイド君1号_取得一覧_<日付>.md・取得一覧の差分_<日付>.md・tests/test_extractor_list_<月日>.py | GENERATED_FILES 4章 |
| 不具合を直した | [CHANGELOG.md](CHANGELOG.md) と [TEST_REPORT.md](TEST_REPORT.md) | KNOWN_ISSUES（状態を「解決」に） |
| DB（SQLite の表・列、records.csv の列）を変えた | [DATABASE.md](DATABASE.md) と [MIGRATIONS.md](MIGRATIONS.md) | BACKUP_RESTORE |
| API（Python の関数・predict.json・_DONE・out/monitor・[notify]・コマンドの引数）を変えた | [API_REFERENCE.md](API_REFERENCE.md) | TECHNICAL_REFERENCE・CHANGE_IMPACT |
| バージョンを変えた | [VERSION](VERSION) と [CHANGELOG.md](CHANGELOG.md) | — |
| リリースした | [RELEASE_NOTES.md](RELEASE_NOTES.md) | RELEASE_CHECKLIST・PROJECT_STATUS |
| やり残しが出た | [TODO.md](TODO.md) | ROADMAP |
| 設定の項目・既定値を変えた | [CONFIGURATION.md](CONFIGURATION.md) | — |
| 依存ライブラリを変えた | [DEPENDENCIES.md](DEPENDENCIES.md) | VERSION |
| 秘密・通信・権限に関わる変更 | [SECURITY.md](SECURITY.md) | — |
| 設計の判断をした | [DECISIONS.md](DECISIONS.md) | — |
| 問題を見つけた（直さない） | [KNOWN_ISSUES.md](KNOWN_ISSUES.md) | TODO |

## 2. 毎回やること

1. 変更に関係する資料を上の表で全部確かめる。
2. **更新が要らない資料は、その理由を記録する**。記録する場所は PR の本文の「資料」の欄と、[CHANGE_IMPACT.md](CHANGE_IMPACT.md) の「変更の記録」の行（例: 「USER_MANUAL: 画面・操作の変更が無いので更新不要」）。
3. 資料の中の「基準: main `<コミット>`」を、確かめたコミットに直す。
4. 試していないことを「確認済み」「PASS」と書かない。確かめられないことは「未確認」。
5. 推測で日付・履歴を作らない。

## 3. バージョンの決まり

- 今の版: 0.7.0（2027-01-01 配布。前は 2026-12-28 の 0.6.3・0.6.2・0.6.1・0.6.0・0.5.0 と 0.4.0＝同じ日の朝、0.3.0＝2026-12-22、0.2.0＝2026-12-20、0.1.0＝2026-12-13 の初期管理ベースライン）。
- 版を上げるときは docs/VERSION・`pyproject.toml`・`stoppred/__init__.py` の `__version__`・docs/manual のフッターをそろえる（0.2.0 から。D-31）。
- 版は `主.副.修正` の3つの数字。
  - 修正: 不具合を直しただけ（ふるまいの仕様は変えない）。
  - 副: 機能を足した・設定の項目を足した・後ろ向きに壊さない変更。
  - 主: predict.json・SQLite・コマンドなど、ほかのアプリや保存データを壊す変更。
- 版を上げるのは配布（zip を作る）とき。PR ごとには上げず、CHANGELOG の「未リリース」にためる。
- `pyproject.toml` の version を合わせるかは、プログラムの変更になるので、そのときに決める（今回は変えていない）。

- **版の判定は PR ごとにする**（上げるのは配布のとき）。PR の本文と CHANGELOG の「未リリース」の行に「版の判定: 修正／副／主」を書く。配布するときは、未リリースの中でいちばん大きい判定で上げる（主が1つでもあれば主）。

## 4. PR の本文に入れること

[.github/pull_request_template.md](../.github/pull_request_template.md) が PR の本文の雛形。6章の報告の形と同じ欄が並ぶ。

```
## 変更前
## 変更後
## 変更理由
## 変更ファイル
## 影響範囲（CHANGE_IMPACT の表のどれに当たるか・DB・API・他機能・起動終了）
## テスト結果（PASS / FAIL / NOT TESTED / BLOCKED）
## 未確認のこと
## 版の判定（修正／副／主）
## 資料
- 直した: FEATURES.md, USER_MANUAL.md …
- 直さなかった: SPECIFICATION.md（仕様は変えていない） …
```

## 5. 改修の手順（03｜既存機能保護・機能追加・改修指示書）

ユーザーの指示書（2026-12-19）の項目と、このリポジトリで実際にやることの対応。左の項目は指示書の言葉のまま。

### 5.1 作業前（調べてから書く）

| 指示書の項目 | このリポジトリでやること |
|---|---|
| 現在のソースコードを調査する | main を取り込んでから始める（`git fetch origin main`）。触るファイルとそれを import している所を `grep` で実際に読む。存在しないファイルを前提にしない |
| 既存機能を把握する | [FEATURES.md](FEATURES.md) で関係する行を探し、その「主なファイル」と「動作確認」を読む |
| 関連ファイルを特定する | [CHANGE_IMPACT.md](CHANGE_IMPACT.md) 1章の表と [FILE_REFERENCE.md](FILE_REFERENCE.md) |
| データベースへの影響を調査する | SQLite（data/store/nakayoshi.sqlite）・records.csv・out/ の書き出し → [DATABASE.md](DATABASE.md)・[MIGRATIONS.md](MIGRATIONS.md) |
| APIへの影響を調査する | Python の関数・predict.json（schema）・_DONE/_JUDGED・out/monitor・[notify]・コマンドの引数 → [API_REFERENCE.md](API_REFERENCE.md)。**erume・抽出ロイド君が読むもの**は CHANGE_IMPACT 1章の太字 |
| 他機能への影響を調査する | CHANGE_IMPACT 1章の「影響する所」と「一緒に確かめるテスト」 |
| 起動・終了処理への影響を調査する | tools/launcher.py・*.bat・watch.py・trio.py・setup_env.py に触れるか。触れるなら test_launcher・test_trio・test_setup・test_encoding を流す |

### 5.2 実装時

| 指示書の項目 | このリポジトリでやること |
|---|---|
| 既存機能を壊さない | 既定の設定でのふるまいを変えない。新しいふるまいは設定（toml）でオン・オフできるようにし、既定は前と同じにする（変えるならユーザーに決めてもらう） |
| 不要なコードを削除しない | 使わなくなった所も、消すのはユーザーが決めたときだけ。使わないものは FEATURES の「7. 廃止・使わないもの」に書く。既存のファイルを勝手に消さない・上書きしない |
| 既存データとの互換性を維持する | 設定の項目を足すときは「無くても既定で動く」ようにする（古い *.local.toml・gui.local.toml でも動く）。SQLite・records.csv・predict.json の項目は足すだけにし、消す・意味を変えるのは「主」の変更として MIGRATIONS に書く |
| 同じ処理を重複実装しない | 書く前に同じことをする関数を探す（例: CSV は io_utils.write_csv、日付は core/datefmt.py・jp_calendar、T_N_E のパスは tne.py、エラーコードは errorcodes.py） |
| エラー処理を実装する | 失敗したら原因と対処を画面・ログに出す。エラーコードを足したら errorcodes.py に1行（[TROUBLESHOOTING.md](TROUBLESHOOTING.md)） |
| ログを適切に残す | logs/ と run.log（writers/log.py）に残す。秘密（URL・トークン）は出さない |
| 必要なテストを追加する | tests/ に足す。Windows の CI でも通る形にする（本物のデスクトップに聞かない・パスを / で比べない） |
| 将来の拡張性を考慮する | 数字は toml、表の列は config/layouts、予想タイプは config/predict_types.toml のように、コードを変えずに足せる形にする。あわせて「一番動作が重たくならない設計」（[DEVELOPMENT.md](DEVELOPMENT.md) 2章の軽さの決まり） |

### 5.3 実装後

| 指示書の項目 | このリポジトリでやること |
|---|---|
| 追加機能をテストする | 足したテストを流す。画面なら Xvfb で実際に開いて確かめる |
| 関連する既存機能を再テストする | CHANGE_IMPACT 1章の「一緒に確かめるテスト」を流す |
| 回帰テストを実施する | 全テスト `python -m pytest -q`（GitHub の CI は止めてある（D-29）ので手元で Linux 3.11・3.13。Windows は実機で流すまで NOT TESTED）。落ちたら、この変更の前の main でも落ちるかを確かめて書き分ける |
| ドキュメントを更新する | 1章の表どおり。直さない資料は理由を書く（2章） |
| バージョン番号を判定する | 3章の決まりで「修正／副／主」を判定し、PR の本文と CHANGELOG に書く |
| CHANGELOG.mdを更新する | 「未リリース」の表に1行（いつも） |
| FEATURES.mdを更新する | 機能が増えた・変わった・状態や動作確認が変わったら直す。機能に変わりが無ければ、その理由を「資料」の欄に書く |
| TEST_REPORT.mdを更新する | 流したテストと結果を1行（いつも）。試していないことは NOT TESTED、この環境でできないことは BLOCKED |
| 必要に応じてREADMEや操作説明書も更新する | 操作が変わったら README.md・[USER_MANUAL.md](USER_MANUAL.md)・docs/guide/index.html（機能を足したら `<section data-title data-new>` を1つ）。README を変えたら docs/manual/index.html も |

あわせて [CHANGE_IMPACT.md](CHANGE_IMPACT.md) 2章「変更の記録」に1行足す（2章）。

## 6. 変更内容の報告

PR の本文と、ユーザーへの完了の報告には、次の6つを必ず書く。

| 欄 | 書くこと |
|---|---|
| 変更前 | 変える前のふるまい（どの画面・コマンド・ファイルで、どうなっていたか） |
| 変更後 | 変えた後のふるまい |
| 変更理由 | なぜ変えたか（ユーザーの依頼・不具合・既知の問題の番号） |
| 変更ファイル | 変えた・足したファイルの一覧（`git diff origin/main --stat`） |
| 影響範囲 | 5.1 で調べた結果（DB・API・他機能・起動終了・erume・抽出ロイド君）。影響が無いと判断したものはその根拠 |
| テスト結果 | 流したテストと件数、PASS / FAIL / NOT TESTED / BLOCKED |

- **既存機能への影響が確認できない場合は、完了にしない。「未確認」の欄に書いて報告する**（例: Windows 実機でしか確かめられないこと）。
- 既存機能の保護と新機能の正常動作の両方が確かめられたときだけ「完了」と書く。

## 7. このルールの変え方

このファイルを変える PR を出し、[DECISIONS.md](DECISIONS.md) に1行足す。
