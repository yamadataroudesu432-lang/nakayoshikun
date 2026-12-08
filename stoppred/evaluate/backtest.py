"""バックテスト（設計書 8章 工程6）: 日付別フォルダを順に流し、前日情報 → 翌日結果で到達率を集計。

  from stoppred.evaluate.backtest import run_backtest
  res = run_backtest("2026-12-01", "2026-12-31", strategy)
  res.rows        # 1行 = 1予想（日付・方向・コード・条件・r・確度・記号・到達）
  res.by_conditions / res.by_r_band / res.skipped

予想・正解の定義はパターン（strategies/base.py の select/score/label）から受け取る。
正解の相場日が特徴量の相場日より後でなければ SameDayLeakError（E20）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from stoppred.contracts import StopPredError
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.gates import assert_forward
from stoppred.features import ROOT, build, load_labels
from stoppred.loaders import load_toml
from stoppred.strategies.base import Strategy


@dataclass
class BacktestResult:
    rows: pd.DataFrame
    by_conditions: pd.DataFrame
    by_r_band: pd.DataFrame
    by_direction: pd.DataFrame
    skipped: list[dict] = field(default_factory=list)

    def write(self, out_dir: str | Path, tag: str) -> list[Path]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        paths = []
        for name, df in (("rows", self.rows), ("by_conditions", self.by_conditions),
                         ("by_r_band", self.by_r_band), ("by_direction", self.by_direction),
                         ("skipped", pd.DataFrame(self.skipped))):
            p = out / f"backtest_{tag}_{name}.csv"
            df.to_csv(p, index=False, encoding="utf-8-sig")
            paths.append(p)
        return paths


def labels_for(day: date, raw_root: Path, cal: Calendar, root: Path) -> pd.DataFrame:
    """day の4本値。raw/<day>/ の答え側 jpxquote・日報 → 無ければ raw/<翌営業日>/ の予想側 jpxquote。"""
    lab = pd.DataFrame()
    d_dir = raw_root / day.isoformat()
    if d_dir.is_dir():
        try:
            lab = load_labels(day, d_dir, root=root)
        except StopPredError:
            lab = pd.DataFrame()
    if len(lab):
        return lab
    nxt = cal.next_business_day(day)
    n_dir = raw_root / nxt.isoformat()
    if not n_dir.is_dir():
        return lab
    from stoppred.core.discover import discover
    from stoppred.loaders import load_all
    inv = discover(n_dir, root / "config" / "sources.toml", require_ready=False)
    tables, _ = load_all(inv, nxt, calendar=cal, config_dir=root / "config",
                         layout_dir=root / "config" / "layouts", only=["limit_master", "quote_today"])
    q = tables["quote_today"]
    q = q.loc[q["trade_date"].dt.normalize() == pd.Timestamp(day)]
    return q[["code", "trade_date", "prev_close", "open", "high", "low", "close"]].dropna(
        subset=["prev_close", "close"]).reset_index(drop=True)


def _band(r: float, bands: list[float]) -> str:
    edges = sorted(bands, reverse=True)
    for i, lo in enumerate(edges):
        if r >= lo:
            return f"{lo:.2f}以上" if i == 0 else f"{lo:.2f}〜{edges[i - 1]:.2f}"
    return f"{edges[-1]:.2f}未満"


def _summary(rows: pd.DataFrame, key: str) -> pd.DataFrame:
    if rows.empty:
        return pd.DataFrame(columns=[key, "n", "reach_rate", "direction_rate"])
    r = rows.assign(_dir=rows["mark"].isin(["◎", "☆", "〇"]))
    g = r.groupby(key, dropna=False)
    out = pd.DataFrame({
        "n": g.size(),
        "reach_rate": g["reached"].mean(),
        "direction_rate": g["_dir"].mean(),
    }).reset_index()
    return out.sort_values("n", ascending=False).reset_index(drop=True)


def run_backtest(start: date | str, end: date | str, strategy: Strategy, *,
                 root: str | Path = ROOT, raw_root: str | Path | None = None,
                 history_dir: str | Path | None = None) -> BacktestResult:
    root = Path(root)
    raw_root = Path(raw_root) if raw_root else root / "data" / "raw"
    cal = Calendar.load(root / "config" / "holidays.csv")
    bands = list(load_toml("features.toml", root / "config")["backtest"]["r_bands"])
    cfg = strategy.cfg
    rows: list[pd.DataFrame] = []
    skipped: list[dict] = []

    for d in cal.business_days_between(to_date(start), to_date(end)):
        d_dir = raw_root / d.isoformat()
        if not d_dir.is_dir():
            skipped.append({"date": d.isoformat(), "reason": "入力フォルダなし"})
            continue
        try:
            fs = build(d, d_dir, strategy=cfg.name, root=root, history_dir=history_dir,
                       require_ready=False)
        except StopPredError as e:
            skipped.append({"date": d.isoformat(), "reason": f"exit {e.exit_code}: {e}"})
            continue
        feats = fs.table.loc[fs.table["in_universe"]].reset_index(drop=True)
        pred = strategy.score(strategy.select(feats, cfg), cfg)
        if pred.empty:
            skipped.append({"date": d.isoformat(), "reason": "予想なし"})
            continue
        label_day = cal.add_business_days(d, cfg.horizon_days - 1)
        lab = labels_for(label_day, raw_root, cal, root)
        if lab.empty:
            skipped.append({"date": d.isoformat(), "reason": f"{label_day} の正解データなし"})
            continue
        assert_forward(fs.trade_date, lab["trade_date"].max())       # E20
        res = strategy.label(pred, lab)
        m = pred.merge(res, on=["direction", "code"], how="left")
        m.insert(0, "date", d.isoformat())
        rows.append(m)

    allrows = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(
        columns=["date", "direction", "code", "conditions", "r", "confidence", "mark", "reached"])
    if len(allrows):
        allrows["reached"] = allrows["reached"].fillna(False).astype(bool)
        allrows["r_band"] = allrows["r"].astype(float).map(lambda r: _band(r, bands))
    else:
        allrows["r_band"] = []
    return BacktestResult(
        rows=allrows,
        by_conditions=_summary(allrows, "conditions"),
        by_r_band=_summary(allrows, "r_band"),
        by_direction=_summary(allrows, "direction"),
        skipped=skipped,
    )
