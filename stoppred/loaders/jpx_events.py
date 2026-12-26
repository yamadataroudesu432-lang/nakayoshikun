"""JPX の出来事: 売買停止・自己株式立会外買付・立会外分売・注意喚起・新規上場・
市場区分変更・上場廃止・権利落（→ jpx_events）と、制限値幅_該当銘柄（→ limit_hits）。"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from stoppred.core.freshness import note_day
from stoppred.core.io_utils import nfkc
from stoppred.core.layout import apply_layout

EVENT_COLS = ["code", "event", "date", "end_date", "text"]
HIT_COLS = ["code", "date", "direction", "allocation", "consecutive_days"]
_FALSY = {"", "-", "－", "—", "0", "なし", "無", "×", "false", "False", "nan", "None"}


def _ex_rights(ctx, logical: str) -> pd.DataFrame:
    """権利落: シート名＝YYYYMMDD。全シートを読み、日付列が無ければシート名を日付にする。"""
    frames = []
    spec = ctx.layout(logical)
    for fi in ctx.inventory.get(logical):
        for sh in ctx.sheets(fi, logical):
            raw = ctx.read_raw(fi, logical, sh)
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
    if "direction" in df:
        df["direction"] = df["direction"].map(direction)
    elif "type" in df:
        # JPX の「ストップ情報種別」: 1 ストップ高・2 ストップ安・3 ストップ高気配・4 ストップ安気配
        kind = {"1": "up", "2": "down", "3": "up", "4": "down"}
        df["direction"] = df["type"].map(lambda v: kind.get(re.sub(r"\.0$", "", nfkc(v)), "") or direction(v))
    else:
        df["direction"] = ""
    if "date" not in df:
        df["date"] = pd.Timestamp(ctx.trade_date)
    else:
        note_day(ctx, logical, df["date"])
    df["date"] = pd.to_datetime(df["date"], errors="coerce").fillna(pd.Timestamp(ctx.trade_date))
    if "consecutive_days" not in df:
        df["consecutive_days"] = np.nan
    df["allocation"] = df["allocation"].astype(bool)
    return df[HIT_COLS].reset_index(drop=True)


def _halt_times(df: pd.DataFrame) -> pd.DataFrame:
    """売買停止: 「日付」と「開始時刻」「再開時刻」が別の列なら日時にする。"""
    from stoppred.core.io_utils import to_datetime
    if "date" not in df:
        return df
    day = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    if "start_time" in df:
        st = [to_datetime(t, default_date=d) if pd.notna(d) else pd.NaT
              for d, t in zip(day, df["start_time"])]
        df["date"] = pd.to_datetime(pd.Series(st, index=df.index), errors="coerce").fillna(day)
    if "resume_time" in df and ("end_date" not in df or df["end_date"].isna().all()):
        rt = [to_datetime(t, default_date=d) if pd.notna(d) else pd.NaT
              for d, t in zip(day, df["resume_time"])]
        df["end_date"] = pd.to_datetime(pd.Series(rt, index=df.index), errors="coerce")
    return df


def load(ctx, logical: str) -> pd.DataFrame:
    if logical == "limit_hits":
        return _limit_hits(ctx, logical)
    if logical == "ex_rights":
        df = _ex_rights(ctx, logical)
    else:
        from dataclasses import replace
        files = ctx.inventory.get(logical)
        spec = ctx.layout(logical)
        if len(files) > 1:
            spec = replace(spec, min_rows=0)          # 分かれた表（_1・_2）は1本ずつだと行数が少ない
        df = pd.concat([ctx.apply(logical, ctx.read_raw(fi, logical), fi, spec=spec,
                                  check_known=False, check_rows=len(files) == 1).df
                        for fi in files], ignore_index=True)
    if logical == "halt":
        df = _halt_times(df)
    df["event"] = logical
    for c in ("date", "end_date"):
        df[c] = pd.to_datetime(df[c], errors="coerce") if c in df else pd.NaT
    if "text" not in df:
        df["text"] = ""
    df["text"] = df["text"].fillna("").astype(str)
    return df[EVENT_COLS].reset_index(drop=True)
