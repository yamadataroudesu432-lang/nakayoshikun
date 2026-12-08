"""JPX の出来事: 売買停止・自己株式立会外買付・立会外分売・注意喚起・新規上場・
市場区分変更・上場廃止・権利落（→ jpx_events）と、制限値幅_該当銘柄（→ limit_hits）。"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from stoppred.core.io_utils import list_sheets, nfkc, read_excel_raw
from stoppred.core.layout import apply_layout

EVENT_COLS = ["code", "event", "date", "end_date", "text"]
HIT_COLS = ["code", "date", "direction", "allocation", "consecutive_days"]
_FALSY = {"", "-", "－", "—", "0", "なし", "無", "×", "false", "False", "nan", "None"}


def _ex_rights(ctx, logical: str) -> pd.DataFrame:
    """権利落: シート名＝YYYYMMDD。全シートを読み、日付列が無ければシート名を日付にする。"""
    frames = []
    spec = ctx.layout(logical)
    for fi in ctx.inventory.get(logical):
        for sh in list_sheets(fi.path):
            raw = read_excel_raw(fi.path, sh)
            if raw.empty:
                continue
            res = apply_layout(raw, spec, logical=logical, file=f"{fi.name}#{sh}")
            df = res.df.copy()
            if "date" not in df or df["date"].isna().all():
                m = re.search(r"(\d{8})", sh)
                df["date"] = pd.to_datetime(m.group(1), format="%Y%m%d") if m else pd.NaT
            frames.append(df)
        ctx.files.append({"logical": logical, "path": str(fi.path), "name": fi.name, "md5": fi.md5,
                          "rows": int(sum(len(f) for f in frames))})
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["code"])


def _limit_hits(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    res = ctx.apply(logical, ctx.read_raw(fi, logical), fi)
    df = res.df.copy()
    if "allocation" in df:
        df["allocation"] = df["allocation"].map(lambda v: nfkc(v) not in _FALSY)
    else:
        # 台帳 b08: このファイル自体が「ストップ配分の公式記録」。配分列が無ければ全行を配分とみなす
        df["allocation"] = True

    def direction(v) -> str:
        s = nfkc(v)
        if re.search(r"高|上|up|UP", s):
            return "up"
        if re.search(r"安|下|down|DOWN", s):
            return "down"
        return ""
    df["direction"] = df["direction"].map(direction) if "direction" in df else ""
    if "date" not in df:
        df["date"] = pd.Timestamp(ctx.trade_date)
    df["date"] = pd.to_datetime(df["date"], errors="coerce").fillna(pd.Timestamp(ctx.trade_date))
    if "consecutive_days" not in df:
        df["consecutive_days"] = np.nan
    df["allocation"] = df["allocation"].astype(bool)
    return df[HIT_COLS].reset_index(drop=True)


def load(ctx, logical: str) -> pd.DataFrame:
    if logical == "limit_hits":
        return _limit_hits(ctx, logical)
    if logical == "ex_rights":
        df = _ex_rights(ctx, logical)
    else:
        fi = ctx.inventory.get(logical)[0]
        df = ctx.apply(logical, ctx.read_raw(fi, logical), fi, check_known=False).df.copy()
    df["event"] = logical
    for c in ("date", "end_date"):
        df[c] = pd.to_datetime(df[c], errors="coerce") if c in df else pd.NaT
    if "text" not in df:
        df["text"] = ""
    df["text"] = df["text"].fillna("").astype(str)
    return df[EVENT_COLS].reset_index(drop=True)
