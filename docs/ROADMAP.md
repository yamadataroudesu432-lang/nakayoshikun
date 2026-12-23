# 今後の改善計画（ROADMAP）

この計画は、**リポジトリ・PR・資料に根拠が書かれているものだけ**を集めた候補です。ユーザーが日程や優先順位を決めた記録は無いので、時期は書いていません。
順番を決めたら、この表に「決めた日・決めた人」を足してください。

## 1. いま進んでいるもの

| 候補 | 根拠 | 状態 |
|---|---|---|
| 見つけた問題（KNOWN_ISSUES）を直す | 2026-12-13 に別の作業として進めることになった（このスレッドの外） | 進行中。直ったら [TODO.md](TODO.md) TD-10 のとおり資料を直す |

（PR #62・#64・#66 の日付フォルダ取り込み・実行中ログ・T_N_E は 2026-12-13 にマージ済み。[CHANGELOG.md](CHANGELOG.md)）

## 2. 根拠のある改善候補

| 候補 | 根拠 | 関係する資料 |
|---|---|---|
| Windows 実機で setup・一括起動/終了・自動実行・ショートカットを通して確かめる | 検証の記録が無い（KI-08）。2026-12-22〜23 に大半を実機で確認、残りは TODO TD-04 | [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) |
| 1週間保有・長期目線の閾値を答え合わせの記録で見直す（v0-draft → 検証済み） | strategies/hold_1week.toml・long_term.toml の「最初の値は検証前の仮置き」 | KI-11 |
| 補助スコア（新A・C・D・E）の加点幅を較正の結果で決める | plugins/README.md「加点幅は較正の結果を見て人が決める」、prev_stop_follow.py「根拠が1日分しか無いので 0 のまま様子を見る」 | KI-11 |
| 信用度の掛け率（source_info.toml の keep）を測り直す | README 2章「日数が少ないので、データが増えたら測り直す」 | CONFIGURATION.md |
| 予想タイプの「部品あり」「未着手」のタイプを実装する、G1〜G11 をデータがたまったら動かす | config/predict_types.toml の status 列、docs/予想タイプ一覧.md | FEATURES.md 1章 |
| 抽出ロイド君の保存先を仲良し君から変えられるようにする | PR #63 の「まだのこと」（抽出ロイド君側で決め打ち）。#66 で T_N_E の `抽出ロイド君out` を読むようになったが、抽出ロイド君の側が T_N_E に書くかは別リポジトリ | — |
| T_N_E を抽出ロイド君・erume と一緒に Windows で通して確かめる | erume が読む名前は #66 で erume の scripts/lib/tne.py に合わせた（`提供画像/予想画像/<予想日>.png`）。通しの確認の記録は無い | [KNOWN_ISSUES.md](KNOWN_ISSUES.md) 未確認事項 |
| ~~別スレッドから画面を触る所を直す~~ 済（PR #67） | KI-18 | — |
| ~~テストを tkinter の無い環境・Tk 9.0 でも通るようにする~~ 済（PR #67） | KI-01・KI-02 | TEST_REPORT.md |
| ~~setup.sh も「足りないときだけ入れる」にそろえる~~ 済（PR #67） | KI-03 | — |
| ~~CI に Windows のジョブを足す~~ 済（PR #67） | KI-12 | DEVELOPMENT.md |
| ~~バージョンを上げる運用を始める~~ 済（0.2.0＝PR #88・0.3.0＝PR #91） | KI-09・[PROJECT_RULES.md](PROJECT_RULES.md) | VERSION |
