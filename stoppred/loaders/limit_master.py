"""jax 全銘柄_デイ: 翌営業日の基準値段・ストップ値段・貸借区分（設計書 3.1）。"""
from __future__ import annotations

import pandas as pd

from stoppred.core.gates import double_band_gate


def load(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    res = ctx.apply(logical, ctx.read_raw(fi, logical), fi, check_known=False)
    df = res.df.drop_duplicates("code", keep="last").reset_index(drop=True)
    g = ctx.cfg["gates"]
    info = double_band_gate(df, ratio=g["double_band_ratio"], tolerance=g["double_band_tolerance"],
                            sample=int(g["double_band_sample"]), share=g["double_band_share"])
    ctx.gate("double_band", "ok",
             f"東証表との幅比 中央値 {info['ratio_median']:.2f}（2倍 {info['double']}/{info['checked']}）")
    for c in ("name", "margin_class"):
        if c not in df:
            df[c] = None
    for c in ("lot_size",):
        if c not in df:
            df[c] = float("nan")
    return df[["code", "name", "margin_class", "lot_size", "base_px", "max_px", "min_px"]]
