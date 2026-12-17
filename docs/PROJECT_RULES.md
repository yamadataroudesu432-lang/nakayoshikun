# 資料更新のルール（PROJECT_RULES）

2026-12-13 に導入。目的は、変更のたびに資料の更新を忘れないこと。プログラムの決まり（数字は toml へ、など）は [DEVELOPMENT.md](DEVELOPMENT.md) 2章。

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

- 今の版: 0.1.0（2026-12-13、初期管理ベースライン）。
- 版は `主.副.修正` の3つの数字。
  - 修正: 不具合を直しただけ（ふるまいの仕様は変えない）。
  - 副: 機能を足した・設定の項目を足した・後ろ向きに壊さない変更。
  - 主: predict.json・SQLite・コマンドなど、ほかのアプリや保存データを壊す変更。
- 版を上げるのは配布（zip を作る）とき。PR ごとには上げず、CHANGELOG の「未リリース」にためる。
- `pyproject.toml` の version を合わせるかは、プログラムの変更になるので、そのときに決める（今回は変えていない）。

## 4. PR の本文に入れること

```
## 変更
## 影響（CHANGE_IMPACT の表のどれに当たるか）
## テスト（PASS / FAIL / NOT TESTED / BLOCKED）
## 資料
- 直した: FEATURES.md, USER_MANUAL.md …
- 直さなかった: SPECIFICATION.md（仕様は変えていない） …
```

## 5. このルールの変え方

このファイルを変える PR を出し、[DECISIONS.md](DECISIONS.md) に1行足す。
