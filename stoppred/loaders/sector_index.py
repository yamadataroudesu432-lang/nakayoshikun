"""jindex 市場指数の 33業種（区分 IndustryType）の前日比率（新A）。

指数名から「TOPIX」「東証」「業種別指数」「指数」などを取り除いて業種名にする。
jpxquote の業種名との突き合わせは features/sector.py が行う。要確認: 実ファイルの区分の値・指数名。
"""
from __future__ import annotations

import re

import pandas as pd

from stoppred.core.io_utils import nfkc

_INDUSTRY = re.compile(r"industry|業種", re.I)
_STRIP = re.compile(r"(東証|TOPIX|業種別株価指数|業種別指数|業種別|株価指数|指数|\s)", re.I)


def clean_sector_name(name: str) -> str:
    return _STRIP.sub("", nfkc(name))


def load(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    df = ctx.apply(logical, ctx.read_raw(fi, logical), fi, check_known=False).df.copy()
    df = df.loc[df["type"].map(lambda v: bool(_INDUSTRY.search(nfkc(v))))]
    if "data_time" in df and df["data_time"].notna().any():
        df = df.sort_values("data_time").drop_duplicates("index_name", keep="last")
    df["sector33"] = df["index_name"].map(clean_sector_name)
    df = df.dropna(subset=["change_pct"])
    if len(df) and len(df) != 33:
        ctx.warnings.append(f"[{logical}] 業種の行が {len(df)} 件（33 のはず）")
    return df[["sector33", "change_pct"]].reset_index(drop=True)
