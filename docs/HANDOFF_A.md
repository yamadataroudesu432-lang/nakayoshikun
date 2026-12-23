# A（入力側）の引き継ぎメモ — B（判定・出力側）向け

> 2026-12-08 時点のメモ（A と B は PR 1 で main に統合済み）。今の使い方は [README](../README.md)、入力ファイルの実際は [データ棚卸し](データ棚卸し_2026-12-08.md) の最後の章を見る。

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
| MissingInputError（必須欠落・まだ集め終わっていない・2倍帯） | 1 |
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

## 確定したこと（2026-12-08、抽出roid君 zip 53本の実データで確認）

1. 列名の別名は実ファイルに合わせ済み（docs/データ棚卸し_2026-12-08.md）。Japannext FSA四本値・制限値幅・jindex・信用残高表・日報とも読める。
2. jpxquote の「売買代金」は**円**、「売買高」は**株**（12/07・12/08 の実ファイルで 売買代金÷(売買高×現在値) の中央値 1.00）。scale は 1。
3. jindex の33業種は区分 **IndustryType** の行だけ（指数名は「空運業」など業種名そのもの）。以前は TOPIX-17（IndustryTypeStockIndex）も混ざって50行になっていた。
4. 夜間PTS の stock_type は **Common Stock** と **Investment Trust** の2種（全日の夜間ファイル）。universe は Common Stock だけ残す。
5. jpx 日報の「業種」は抽出の段階でずれがある（サービス業→「不動産業」、証券・商品先物→「小売業」、ETF も市場が「プライム市場」）。
   日報で代用する日は config/stock_reference.csv（jquote・jpxquote・jpxdetail から作った 4,484 銘柄の参照表）で市場区分・業種を上書きする。
   作り直しは `python -m stoppred.tools.build_reference <jquote/jpxquote/jpxdetail の xlsx…>`。
6. 空売り（JPX xls）は相場日のシート（MMDD）が無ければ読まずに止める（E10）。zip を当日夜に取るとシートが当日分になり、答えの日の情報が混ざるため。
7. バックテストの組み合わせ表は `python -m stoppred.tools.plan_compose <raw_root> --write` で中身の日付から作る（config/backtest_compose.toml）。

## まだ残っていること

1. jpxdetail（適時開示）が日々の zip に入っていないので、材料（条件③）が過去日では効かない（material_coverage 0%）。
2. 当日のストップ値段は当日のマスターが無いので表で計算している（値幅拡大の日は配分ファイルで補う）。
3. `jpx_制限値幅_該当銘柄.csv` は「配分の公式記録」とみなし、配分列が無ければ全行を配分扱いにしている。
4. 判定の閾値は strategies/stop_next_day.toml（B）。入力側共通は config/features.toml。夜間PTS代金の閾値は stop_next_day.toml の [pts]。
