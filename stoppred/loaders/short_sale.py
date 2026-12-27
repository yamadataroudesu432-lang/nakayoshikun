"""空売り価格規制のトリガー抵触（条件④）。JAX ナイト・JAX デイ・JPX を同じ形にする。

JAX: trigger_time に完全な日時。08:20:00 は前日からの繰越（carried_over=True）。
JPX: .xls のシート名が MMDD、抵触時刻は時刻だけ → 相場日（前営業日）と組み合わせる。
"""
from __future__ import annotations

import pandas as pd

from stoppred.contracts import LayoutError
from stoppred.core.freshness import note_day
from stoppred.core.io_utils import to_datetime

SOURCE = {"short_sale_jax_night": "jax_night", "short_sale_jax_day": "jax_day",
          "short_sale_jpx": "jpx"}
COLS = ["code", "trigger_time", "source", "carried_over"]


def load(ctx, logical: str) -> pd.DataFrame:
    frames = []
    files = ctx.inventory.get(logical)
    if logical == "short_sale_jpx":
        # 再取得で同名の xls が何本もある日（10/29 の実例）は、相場日のシート（MMDD）を持つものを選ぶ
        want = ctx.trade_date.strftime("%m%d")
        cands = ctx.inventory.candidates.get(logical, files)

        def has_day(f) -> bool:
            try:
                return want in ctx.sheets(f, logical)
            except LayoutError:                 # 壊れた1本は候補にしない（使う1本が壊れていれば read_raw が知らせる）
                return False
        hit = [c for c in cands if has_day(c)]
        if hit and not any(has_day(f) for f in files):
            ctx.warnings.append(f"[{logical}] シート {want} がある {hit[-1].name} を使う")
            files = [hit[-1]]
    for fi in files:
        res = ctx.apply(logical, ctx.read_raw(fi, logical), fi)
        df = res.df.copy()
        if logical == "short_sale_jpx":
            base = pd.Timestamp(ctx.trade_date)
            if "trigger_time" in df:
                df["trigger_time"] = df["trigger_time"].map(lambda v: to_datetime(v, default_date=base))
                df["trigger_time"] = pd.to_datetime(df["trigger_time"], errors="coerce").fillna(base)
            else:
                df["trigger_time"] = base
        df["trigger_time"] = pd.to_datetime(df["trigger_time"], errors="coerce")
        t = df["trigger_time"]
        note_day(ctx, logical, t)
        df["carried_over"] = (t.dt.hour == 8) & (t.dt.minute == 20) & (t.dt.second == 0)
        if logical == "short_sale_jpx":
            df["carried_over"] = False
        df["source"] = SOURCE[logical]
        frames.append(df[COLS])
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLS)
    out["carried_over"] = out["carried_over"].astype(bool)
    return out
