"""業種の特徴量（新A）: 33業種指数の前日比率と順位。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stoppred.core.io_utils import nfkc


def _key(name) -> str:
    from stoppred.core.reference import canonical_sector
    return canonical_sector(name) or nfkc(name).replace(" ", "")


def _match(name: str, table: dict[str, float]) -> float:
    n = _key(name)
    if not n:
        return np.nan
    if n in table:
        return table[n]
    hits = [v for k, v in table.items() if k and (k in n or n in k)]
    return hits[0] if len(hits) == 1 else np.nan


def build_sector(feat: pd.DataFrame, sector_index: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    out = pd.DataFrame({"code": feat["code"].values})
    warnings: list[str] = []
    if sector_index is None or sector_index.empty:
        out["sector_change_pct"] = np.nan
        out["sector_rank_up"] = np.nan
        out["sector_rank_down"] = np.nan
        return out, warnings
    table = {_key(k): float(v)
             for k, v in zip(sector_index["sector33"], sector_index["change_pct"])}
    ranks_up = pd.Series(table).rank(ascending=False, method="min")
    ranks_dn = pd.Series(table).rank(ascending=True, method="min")
    pct = feat["sector33"].map(lambda s: _match(s, table))
    out["sector_change_pct"] = pct.values
    up_map = {table[k]: r for k, r in ranks_up.items()}
    dn_map = {table[k]: r for k, r in ranks_dn.items()}
    out["sector_rank_up"] = pct.map(up_map).astype(float).values
    out["sector_rank_down"] = pct.map(dn_map).astype(float).values
    unmatched = sorted(set(feat.loc[pct.isna().values, "sector33"].dropna()) - {""})
    if unmatched:
        warnings.append(f"業種指数と突き合わせできない業種: {unmatched[:5]}{'…' if len(unmatched) > 5 else ''}")
    return out, warnings
