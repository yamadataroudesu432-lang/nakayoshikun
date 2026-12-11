"""代用して予想する（predict --allow-missing）ときの、当日の4本値（quote_today）の作り方。

当日の4本値（JPX株価 JSON・jpxquote・jpx 日報）がどれも無い・使えない日でも、次から終値と前日終値は作れる。
  - 当日終値   … JAX 全銘柄_ナイトの基準値段（夜間取引が始まった後は当日終値。12/08 の取得で 99.8% 一致）。
                  ナイトが無ければ夜間PTSの「前日終値」（Japannext の close − change ＝東証終値）
  - 前日終値   … 日中PTSの「前日終値」（相場日の日中PTSの close − change ＝前営業日の東証終値）。
                  無ければ JAX 全銘柄_デイの基準値段（夜に取ったデイは当日用＝基準値段が前日終値）
  - 市場区分・33業種・銘柄名 … config/stock_reference.csv（無い銘柄はマスターの名前）
始値・高値・安値・売買代金は分からないので空（NaN）。なので一時ストップ（☆）は見ない。終値ストップ（②）は
前日終値が分かる銘柄だけ見る。どの元を使ったかは ctx.gate と warnings に残す。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stoppred.core.reference import apply_reference, load_reference

NIGHT = "limit_master_night"


def _master(ctx, logical: str) -> pd.DataFrame | None:
    if logical not in ctx.inventory.sources or not ctx.inventory.get(logical):
        return None
    from stoppred.loaders.limit_master import _read
    try:
        return _read(ctx, logical, ctx.inventory.get(logical)[0])
    except Exception:  # noqa: BLE001  読めなければ使わないだけ
        return None


def _pts(parts: dict, key: str) -> pd.DataFrame | None:
    dfs = [d for d in parts.get(key, []) if d is not None and len(d)]
    if not dfs:
        return None
    df = pd.concat(dfs, ignore_index=True).drop_duplicates("code", keep="last")
    return df if df["prev_close"].notna().any() else None


def quote_from_masters(ctx, parts: dict) -> pd.DataFrame | None:
    """contracts.LOADER_TABLES['quote_today'] の形の表。作れなければ None。"""
    night_m, day_m = _master(ctx, NIGHT), _master(ctx, "limit_master")
    pts_night, pts_day = _pts(parts, "pts_night"), _pts(parts, "pts_day")

    if night_m is not None and len(night_m):
        close = night_m.set_index("code")["base_px"]
        close_src = "JAX 全銘柄_ナイトの基準値段"
    elif pts_night is not None:
        close = pts_night.set_index("code")["prev_close"]
        close_src = "夜間PTSの前日終値"
    else:
        return None
    close = close.astype(float)
    close = close[close > 0]

    prev = pd.Series(np.nan, index=close.index)
    prev_src = []
    if pts_day is not None:
        p = pts_day.set_index("code")["prev_close"].astype(float)
        prev = prev.fillna(close.index.to_series().map(p))
        prev_src.append("日中PTSの前日終値")
    if day_m is not None and len(day_m):
        d = day_m.set_index("code")["base_px"].astype(float)
        both = close.index.intersection(d.index)
        same = float((np.abs(d.reindex(both) - close.reindex(both)) < 1e-6).mean()) if len(both) else 1.0
        if same < 0.8:          # デイが当日用（基準値段＝前日終値）のときだけ使う。朝に取ったデイは翌日用で終値と同じ
            prev = prev.fillna(close.index.to_series().map(d))
            prev_src.append("JAX 全銘柄_デイの基準値段")

    names = None
    for m in (night_m, day_m):
        if m is not None and "name" in m:
            names = m.set_index("code")["name"] if names is None else names.combine_first(m.set_index("code")["name"])
    q = pd.DataFrame({"code": close.index.astype(str)})
    q["name"] = q["code"].map(names) if names is not None else None
    q["market"] = None
    q["sector33"] = None
    q["prev_close"] = q["code"].map(prev).astype(float)
    q["close"] = q["code"].map(close).astype(float)
    for c in ("open", "high", "low", "volume", "value"):
        q[c] = np.nan
    q["change"] = q["close"] - q["prev_close"]
    q["trade_date"] = pd.Timestamp(ctx.trade_date)
    ref = load_reference(ctx.layout_dir.parent)
    q, n_ref = apply_reference(q, ref)
    n_prev = int(q["prev_close"].notna().sum())
    detail = (f"終値＝{close_src}（{len(q)} 銘柄）・前日終値＝{'→'.join(prev_src) or 'なし'}（{n_prev} 銘柄）・"
              f"市場区分と業種＝銘柄参照表（{n_ref} 銘柄）。始値・高値・安値・代金は不明")
    ctx.gate("substitute:quote_today:how", "warn", detail)
    ctx.warnings.append(f"[quote_today] 代わりに作った4本値: {detail}")
    cols = ["code", "name", "market", "sector33", "prev_close", "open", "high", "low", "close",
            "change", "volume", "value", "trade_date"]
    return q[cols].sort_values("code").reset_index(drop=True)
