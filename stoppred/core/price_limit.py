"""制限値幅とストップ値段（設計書 3.1、E03・E04）。

第一ソースは jax 全銘柄_デイ の max_px／min_px（値幅拡大・権利落ち・下限の床打ちが反映済み）。
東証の制限値幅表（config/price_limit_table.csv）はマスターに無い銘柄と過去日の予備。
表は 5,000万円以上まで最後の段まで持つ（E03: 50,000円で打ち切られて 83 銘柄不一致だった）。
"""
from __future__ import annotations

import bisect
import csv
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_TABLE = Path(__file__).resolve().parents[2] / "config" / "price_limit_table.csv"
MIN_LOW_PX = 1.0   # 東証のストップ安値段の下限（マスターがあればそちらを優先）


@lru_cache(maxsize=4)
def load_table(path: str | Path = DEFAULT_TABLE) -> tuple[tuple[float, ...], tuple[float, ...]]:
    bounds, widths = [], []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            bounds.append(float(row["upper_exclusive"]))
            widths.append(float(row["width"]))
    if bounds != sorted(bounds) or bounds[-1] != float("inf"):
        raise ValueError(f"{path}: 上限が昇順でない、または最後の段（inf）が無い")
    return tuple(bounds), tuple(widths)


def limit_width(base: float, table: str | Path = DEFAULT_TABLE) -> float:
    """基準値段に対する制限値幅（円）。"""
    if base is None or not np.isfinite(base) or base <= 0:
        return float("nan")
    bounds, widths = load_table(str(table))
    return widths[bisect.bisect_right(bounds, base)]


def stop_prices(base: float, *, table: str | Path = DEFAULT_TABLE,
                min_low: float = MIN_LOW_PX) -> tuple[float, float]:
    """表から (ストップ高値段, ストップ安値段)。S安は min_low で床打ち。"""
    w = limit_width(base, table)
    if not np.isfinite(w):
        return float("nan"), float("nan")
    return base + w, max(base - w, min_low)


def apply_stops(df: pd.DataFrame, base_col: str, *, master: pd.DataFrame | None = None,
                table: str | Path = DEFAULT_TABLE, min_low: float = MIN_LOW_PX,
                prefix: str = "") -> pd.DataFrame:
    """df に {prefix}stop_high / {prefix}stop_low / {prefix}limit_source を付ける。

    master（limit_master の表）があり、code が一致し base_px が df[base_col] と同じなら
    max_px/min_px を使う（source="master"）。それ以外は表で計算（source="table"）。
    """
    out = df.copy()
    hi = out[base_col].map(lambda b: stop_prices(b, table=table, min_low=min_low)[0])
    lo = out[base_col].map(lambda b: stop_prices(b, table=table, min_low=min_low)[1])
    src = pd.Series("table", index=out.index, dtype=object)
    if master is not None and len(master):
        m = master.drop_duplicates("code").set_index("code")
        mb = out["code"].map(m["base_px"])
        use = mb.notna() & (np.abs(mb - out[base_col]) < 1e-6)
        hi = hi.where(~use, out["code"].map(m["max_px"]))
        lo = lo.where(~use, out["code"].map(m["min_px"]))
        src = src.where(~use, "master")
    out[f"{prefix}stop_high"] = hi.astype(float)
    out[f"{prefix}stop_low"] = lo.astype(float)
    out[f"{prefix}limit_source"] = src
    return out
