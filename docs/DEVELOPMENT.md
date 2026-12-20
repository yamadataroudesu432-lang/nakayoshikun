# 開発・保守手順（DEVELOPMENT）

基準: main `91c86e6`（PR #66 まで）。リポジトリ `yamadataroudesu432-lang/nakayoshikun`。

## 1. 開発環境を作る

```bash
git clone https://github.com/yamadataroudesu432-lang/nakayoshikun.git
cd nakayoshikun
python -m venv .venv                      # Python 3.11 以上
.venv/bin/python -m pip install -e ".[dev]"   # Windows は .venv\Scripts\python
.venv/bin/python -m pytest -q
```

- 画面のテストは tkinter と画面（DISPLAY）が要る。Linux なら Xvfb（`xvfb-run -a python -m pytest`）。tkinter の無い Python では画面のテストだけ飛ばす（skip）。
- フォントを使う画像のテストは `python -m stoppred fonts` のあとに流すと skip されない。
- テストは SQLite に書かず、本物のデスクトップの T_N_E にも触らない（conftest.py が `NAKAYOSHI_STORE=0`・`NAKAYOSHI_TNE=0`・`STOPPRED_TNE_ROOT` を一時フォルダに）。
- 画面のコードで別スレッドを使うときは、別スレッドから tkinter（`after`・`configure`・`messagebox` など）を呼ばない。結果は queue か入れ物に置き、画面のスレッドの定期の見回りで受け取る（呼ぶとまれにプロセスごと落ちた。KI-18）。
- GitHub の CI（`.github/workflows/test.yml`、Linux 3.11・3.13 と Windows 3.12）は 2026-12-20 から止めてある（Actions の設定で無効。D-29）。PR を出す前に手元で全テストを流す: Linux の Python 3.11 と 3.13（CI と同じ形）、画面に関わるなら tkinter のある Python で Xvfb。結果は PR の本文と [TEST_REPORT.md](TEST_REPORT.md) に書く。Windows は実機で流すまで NOT TESTED。

## 2. 決まり（コードとコメント・資料から読み取ったもの）

| 決まり | 根拠 |
|---|---|
| 数字（閾値）はコードに書かず `config/*.toml`・`strategies/*.toml` に置く | 設計書 15.2・config の各ファイルの先頭 |
| 入力の列は「位置」でなく「名前と値の中身」で確かめる（config/layouts/） | core/layout.py |
| ★ の約束（contracts.py・sources.toml の論理名・predict.schema.json・stoppred/strategies/base.py・pyproject.toml）は A と B の両方で決める | 設計書 15.3・各ファイルの先頭 |
| predict.json の項目を足したら schema_version を上げる | schemas/predict.schema.json の title |
| 閾値を変えたら rule_version を上げる | strategies/*.toml |
| 軽さ: 常駐（watch）は pandas を読まない。重い処理は低い優先度の別プロセス。画面から呼ぶモジュールは pandas を読まない | watch.py・ptypes/__init__.py・gui/state.py の説明 |
| 書く CSV は UTF-8 BOM（io_utils.write_csv の1か所） | tests/test_encoding.py |
| .bat は UTF-8・CRLF、1行目 ASCII、1〜7行目で chcp 65001 にしてから新しい cmd で読み直す（コード ページ 932 で途中から切り替えると日本語の行を読み違える） | .gitattributes・tests/test_encoding.py |
| 機能を足したら操作ガイド（docs/guide/index.html）に `<section data-title data-new>` を1つ足す | プロジェクトの記録（project-conventions）・tests/test_guide.py |
| README を変えたら docs/manual/index.html も直す | README 冒頭 |
| エラーコードを足したら errorcodes.py に1行 | errorcodes.py の説明 |
| 秘密（URL・トークン）はリポジトリに書かない | writers/notify.py・.gitignore |
| ユーザーの常設ルール: 一番動作が重たくならない設計・既存ファイルを勝手に消さない・推測で補わない・試していない項目を成功と書かない | プロジェクトの指示 |

これからは、上に加えて [PROJECT_RULES.md](PROJECT_RULES.md)（資料の更新）に従う。

## 3. 変更の流れ

1. main から作業用のブランチを切る（今までの PR は `claude/project-thread-…` などのブランチから出ている）。
2. コードと設定を変える。数字は toml へ。
3. テストを足す・流す（`python -m pytest -q`。画面に関わるなら xvfb で）。
4. [CHANGE_IMPACT.md](CHANGE_IMPACT.md) で影響する所を確かめ、[PROJECT_RULES.md](PROJECT_RULES.md) の表どおりに資料を直す。作業前・実装時・実装後にやることは PROJECT_RULES 5章（ユーザーの「03 既存機能保護・機能追加・改修指示書」）。
5. PR を出す。本文は雛形 `.github/pull_request_template.md`（変更前・変更後・変更理由・変更ファイル・影響範囲・テスト結果・未確認・版の判定）を埋める（PROJECT_RULES 6章）。CI は止めてある（1章・D-29）ので、手元の全テストの結果を本文の「テスト結果」に書く。
6. マージは人が決める。
7. 配布するときは [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md)。

## 4. よくある保守作業

| 作業 | 手順 |
|---|---|
| 取得元の表の列名が変わった（終了コード5） | `python -m stoppred check-layout --raw <フォルダ>` → `config/layouts/<名前>.toml` に別名を足す → tests/test_layout.py |
| 新しい入力ファイルを読む | `config/sources.toml` に論理名・パターン → `config/layouts/` → `stoppred/loaders/<名前>.py` の `load(ctx, logical)` → contracts.LOADER_TABLES → `config/source_info.toml` |
| 予想パターンを足す | `strategies/<名前>.toml` と `stoppred/strategies/<名前>/`（stoppred/strategies/base.py の型）。manual/index.html の「新しいパターン」の章 |
| 補助スコアを足す | `plugins/<名前>.py` の `score()` → `[scorers]` に加点幅 |
| 休場日を足す | `python -m stoppred calendar`、臨時休場は `config/holidays.csv` に手で1行 |
| 到達率表を見直す | `python -m stoppred calibrate` → `out/calibrate_*_compare.csv` を見て人が `strategies/stop_next_day.toml` を直す → rule_version |
| 信用度の掛け率を測り直す | `python -m stoppred.tools.measure_confidence --raw-root <親> --write` |
| 銘柄の参照表を作り直す | `python -m stoppred.tools.build_reference <jquote/jpxquote の xlsx…>` |

## 5. 配布物の作り方

確かめられた配布物は、共有フォルダ release/ の `nakayoshikun_latest_<日付>.zip`（中に `nakayoshikun/` フォルダ、Git に入っているファイルだけ）。作り方の手順書・スクリプトはリポジトリに無い（未確認）。`git archive --prefix=nakayoshikun/ -o <zip> HEAD` で同じ形になる見込みだが、今回は試していない。

## 6. 担当の区分（設計書 15.3）

| 区分 | 範囲 |
|---|---|
| A（入力側） | core/・loaders/・features/・config/sources.toml・layouts/・features.toml・material_keywords.toml・holidays.csv・price_limit_table.csv |
| B（判定・出力側） | strategies/・writers/・evaluate/・__main__.py・api.py・config/outputs.toml |
| ★（二人で決める） | contracts.py・sources.toml の論理名・schemas/predict.schema.json・stoppred/strategies/base.py・pyproject.toml |
