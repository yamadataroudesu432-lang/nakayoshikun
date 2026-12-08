# A（入力側）の引き継ぎメモ — B（判定・出力側）向け

契約の版: `stoppred/contracts.py` の `CONTRACT_VERSION = "1.0"`（案。B の合意で確定）

## B が呼ぶもの

```python
from stoppred.features import build, load_labels

fs = build("2026-12-08")                 # data/raw/2026-12-08/ を読む（raw_dir= で変更可）
fs.table                                 # contracts.FEATURE_COLUMNS の表（1行1銘柄、universe 外も含む）
fs.table[fs.table.in_universe]           # 予想に使う銘柄
fs.warnings                              # predict.json の warnings にそのまま載せる
fs.meta["files"], fs.meta["inventory"], fs.meta["gates"]   # run.log 用（✓ ⚠ ✗）
fs.meta["universe_count"], fs.meta["material_incomplete"]

lab = load_labels("2026-12-08")          # judge 用。contracts.LOADER_TABLES["labels"] の表

from stoppred.evaluate.backtest import run_backtest      # B の Strategy を渡す
from stoppred.core.check_layout import check_layout      # check-layout コマンドの中身
```

止めるときは `contracts.StopPredError` の子クラスを投げる。`e.exit_code` と `e.to_status()`
（status.json の中身）を B の main.py / writers/status.py が使う。

| 例外 | 終了コード |
|---|---|
| MissingInputError（必須欠落・_READY なし・2倍帯） | 1 |
| DateGateError（別営業日、--strict の警告） | 2 |
| HolidayError | 3 |
| （候補不足は B） | 4 |
| LayoutError（必須データのレイアウト不一致） | 5 |

## 特徴量の主な列（詳細は contracts.py）

- 条件①③: `r_up` / `r_down`（予想方向が正。PTS約定なしは 0）、`pts_night_value`（円）、`material_good` / `material_bad`
- 条件②: `closed_stop_high` / `closed_stop_low`（配分も含む）
- 条件④: `short_sale_trigger`（当日0:00〜翌8:00の新規抵触。08:20 繰越は除外。JAXナイト優先）
- v3.3 配分: `allocation_high` / `allocation_low`
- v3.4: `pts_session` が "day" の行は日中PTSで判定した行（到達率見積りを半分にするのは B）
- v3.4 業種上限: `sector33`
- 新A: `sector_change_pct`・`sector_rank_up`・`sector_rank_down`
- 新C: `short_long_ratio`・`short_change`、新D: `lending_restricted`
- 新E: `closed_stop_high`・`touched_stop_high`（前日の終値S高／ザラ場タッチのみ）
- 理由文: `pts_price`・`pts_value`・`material_text`・`base_px`・`stop_high`・`stop_low`

## 設定ファイルの分担

- A: `config/sources.toml`（論理名は★）、`config/layouts/*.toml`、`config/features.toml`（入力側の閾値）、
  `config/material_keywords.toml`、`config/holidays.csv`、`config/price_limit_table.csv`
- B: `strategies/stop_next_day.toml` の判定の閾値（条件・確度・到達率表）、`config/outputs.toml`
- ★: `strategies/stop_next_day.toml`（`[universe]` と `[pts]` は A が読む。判定の閾値も B がここに置く）、`schemas/predict.schema.json`、
  `stoppred/strategies/base.py`、`pyproject.toml`

## 未確定・要確認

1. 実データ（tests/fixtures/2026-12-07/）が未着。列名の別名は設計書・台帳からの推定で、実ファイルで確認が要る
   （特に Japannext FSA四本値、jpx 制限値幅_該当銘柄、jindex、信用残高表、日報の見出し）。
2. jpxquote の「売買代金」の単位（円か千円か）。`config/layouts/quote_today.toml` の scale。
3. 当日のストップ値段は当日のマスターが無いので表で計算している（値幅拡大の日は配分ファイルで補う）。
4. `jpx_制限値幅_該当銘柄.csv` は「配分の公式記録」とみなし、配分列が無ければ全行を配分扱いにしている。
5. 判定の閾値は strategies/stop_next_day.toml に置く（B 案・了承済み）。どのパターンでも同じ入力側の閾値は config/features.toml。v3.4 の夜間PTS代金の閾値はパターンごとに変えるので stop_next_day.toml の [pts]。
