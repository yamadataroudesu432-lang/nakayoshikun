"""jindex 市場指数の 33業種（区分 IndustryType）の前日比率（新A）。

指数名から「TOPIX」「東証」「業種別指数」「指数」などを取り除いて業種名にする。
jpxquote の業種名との突き合わせは features/sector.py が行う。
実ファイル（10/08〜12/07 の全日）で確認: 区分は MainStockIndex・IndustryType（33業種、指数名は「空運業」など業種名そのもの）・
IndustryTypeStockIndex（TOPIX-17）・TseScaleIndex など13種類。33業種は区分が IndustryType の行だけ。
"""
from __future__ import annotations

import re

import pandas as pd

from stoppred.core.freshness import note_day
from stoppred.core.io_utils import nfkc

_INDUSTRY = re.compile(r"industry|業種", re.I)
_STRIP = re.compile(r"(東証|TOPIX|業種別株価指数|業種別指数|業種別|株価指数|指数|\s)", re.I)


def clean_sector_name(name: str) -> str:
    return _STRIP.sub("", nfkc(name))


def load(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    df = ctx.apply(logical, ctx.read_raw(fi, logical), fi, check_known=False).df.copy()
    if "data_time" in df:
        note_day(ctx, logical, df["data_time"])
    exact = df["type"].map(lambda v: nfkc(v).strip().lower() == "industrytype")
    df = df.loc[exact] if exact.any() else df.loc[df["type"].map(lambda v: bool(_INDUSTRY.search(nfkc(v))))]
    if "data_time" in df and df["data_time"].notna().any():
        df = df.sort_values("data_time").drop_duplicates("index_name", keep="last")
    from stoppred.core.reference import canonical_sector
    df["sector33"] = df["index_name"].map(lambda n: canonical_sector(n) or clean_sector_name(n))
    df = df.dropna(subset=["change_pct"])
    if len(df) and len(df) != 33:
        ctx.warnings.append(f"[{logical}] 業種の行が {len(df)} 件（33 のはず）")
    return df[["sector33", "change_pct"]].reset_index(drop=True)
