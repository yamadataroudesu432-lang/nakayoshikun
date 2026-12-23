"""JAX の値幅表（limit_master）が無い日に、翌営業日の値幅を東証の公式の決まりで計算する。

  基準値段   … 当日の終値。日報に最終気配（ｳ＝売・ｶ＝買）があればその値段。約定が無い日は、ストップ気配なら
               そのストップ値段、それも無ければ前日の終値
  制限値幅   … 東証の区分表（config/price_limit_table.csv）
  値幅の拡大 … jpx_制限値幅_該当銘柄.csv の連続日が 2 以上の銘柄は、当たった側だけ 4 倍（反対側は通常のまま）。
               この表には1日目（連続日 1）の銘柄も載るが、1日目は拡大されない（2026-12-11 の4銘柄を JAX で確認）
https://www.jpx.co.jp/equities/trading/domestic/06.html と、JAX の実データ9日分（tests/test_limit_calc.py）で確かめた。

計算では正しい基準値段を出せない銘柄（株式分割・併合などの権利落ち日。比率のデータが無い）は、まちがった値幅で
予想しないように外す（ctx.extra["limit_unknown"] → features が基準値段を空にし、対象外になる）。
配当落ちの銘柄は配当の額が分からないので当日終値のまま使い、件数を警告に残す。
使うかどうかは config/control.toml の [substitute] jax_missing（既定 true）。
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from stoppred.contracts import DateGateError
from stoppred.core.io_utils import nfkc, to_number
from stoppred.core.price_limit import MIN_LOW_PX, limit_width

EXPAND = 4                # 値幅の拡大の倍率
COLS = ["code", "name", "margin_class", "lot_size", "base_px", "max_px", "min_px"]
# 権利落ちの備考のうち、基準値段が当日終値から大きくは動かないもの。ほか（分割・併合・その他）は計算できない
_SAME_BASE = re.compile(r"^(配当|(臨時|定時)?(株主)?総会)$")
PTS_SLACK = 0.005         # 呼値の切り上げ分。PTS の値段がこれより外なら計算した値幅を疑う


def enabled(root) -> bool:
    """config/control.toml [substitute] jax_missing（既定 true）。読めなければ true。"""
    try:
        from stoppred.control import load_control
        return bool((load_control(root).get("substitute") or {}).get("jax_missing", True))
    except Exception:  # noqa: BLE001
        return True


def compute(quote: pd.DataFrame, hits: pd.DataFrame | None = None, *, trade_date=None,
            last_quote: pd.Series | None = None) -> pd.DataFrame:
    """当日の4本値（code・name・close・prev_close）から翌営業日の値幅表を作る。列は COLS と expanded（up / down / 空）。

    hits は contracts.LOADER_TABLES["limit_hits"]、last_quote は 日報の最終気配（code → 円）。"""
    q = quote.drop_duplicates("code", keep="last").set_index("code")
    close, prev = q["close"].astype(float), q["prev_close"].astype(float)
    hit = pd.Series("", index=q.index, dtype=object)       # 当日ストップだった側
    side = hit.copy()                                       # 翌営業日の値幅が拡大される側
    days = pd.Series(np.nan, index=q.index)
    if hits is not None and len(hits):
        h = hits
        if trade_date is not None:
            h = h.loc[h["date"].isna() | (h["date"].dt.normalize() == pd.Timestamp(trade_date).normalize())]
        h = h.drop_duplicates("code", keep="last").set_index("code")
        days = q.index.to_series().map(h["consecutive_days"]).astype(float)
        hit = q.index.to_series().map(h["direction"]).fillna("")
        guess = q.index.isin(h.index) & (hit == "") & close.notna() & prev.notna()
        hit = hit.mask(guess & (close > prev), "up").mask(guess & (close < prev), "down")
        side = hit.where(days >= 2, "")

    base = close.copy()
    if last_quote is not None and len(last_quote):
        lq = q.index.to_series().map(last_quote).astype(float)
        base = lq.where(lq > 0, base)
    # 約定なしのストップ気配: 基準値段は当日のストップ値段。3日目からは当日の値幅も拡大されている
    none = base.isna() & (prev > 0) & (hit != "")
    w0 = prev.map(limit_width) * np.where(days >= 3, EXPAND, 1)
    base = base.mask(none & (hit == "up"), prev + w0)
    base = base.mask(none & (hit == "down"), (prev - w0).clip(lower=MIN_LOW_PX))
    base = base.fillna(prev)

    w = base.map(limit_width)
    out = pd.DataFrame({
        "code": q.index.astype(str), "name": q["name"].values if "name" in q else None,
        "margin_class": None, "lot_size": np.nan, "base_px": base.values,
        "max_px": (base + w * np.where(side == "up", EXPAND, 1)).values,
        "min_px": (base - w * np.where(side == "down", EXPAND, 1)).clip(lower=MIN_LOW_PX).values,
        "expanded": side.values})
    return out[out["base_px"] > 0].reset_index(drop=True)


def _last_quote(ctx, quote: pd.DataFrame) -> pd.Series | None:
    """日報の最終気配（同じ日の日報だけ）。無ければ None。"""
    if "labels_daily" not in ctx.inventory.sources or not ctx.inventory.get("labels_daily"):
        return None
    from stoppred.core.gates import match_rate
    from stoppred.core.layout import apply_layout
    from stoppred.loaders.labels import to_ohlc
    fi = ctx.inventory.get("labels_daily")[0]
    try:
        df = to_ohlc(apply_layout(ctx.read_raw(fi, "labels_daily"), ctx.layout("labels_daily"),
                                  logical="labels_daily", file=fi.name, target_date=ctx.trade_date).df)
    except Exception:  # noqa: BLE001  補いなので、読めなければ使わないだけ
        return None
    g = ctx.cfg["gates"]
    if "last_quote" not in df or match_rate(df, "close", quote, "close", g["price_match_tolerance"])[0] < g["date_match_min"]:
        return None
    s = df.drop_duplicates("code").set_index("code")["last_quote"]
    return s.map(lambda v: to_number(re.sub(r"^[^\d]+", "", nfkc(v)))).dropna()


def _table(parts: dict, key: str) -> pd.DataFrame | None:
    dfs = [d for d in parts.get(key, []) if d is not None and len(d)]
    return pd.concat(dfs, ignore_index=True) if dfs else None


def _check_day(ctx) -> None:
    """値幅表が無いと、日付の書いていない4本値が相場日のものか確かめられない。夜間PTSの値段と離れていたら止める（E01）。"""
    if not ctx.extra.get("quote_undated"):
        return
    g = next((g for g in ctx.gates if g["name"] == "date_gate:pts_night"), None)
    if g is None:
        ctx.warnings.append("[limit_master] 当日の4本値に日付が無く、夜間PTSとも比べられないので、相場日のものか確かめていない")
    elif g["status"] == "warn" and not ctx.allow_missing:
        raise DateGateError(f"当日の4本値に日付が無く、夜間PTSの値段と離れている（{g['detail']}）。別の日のデータかもしれない"
                            "ので、値幅表の計算に使わない", logical="quote_today")


def fill(ctx, parts: dict) -> pd.DataFrame | None:
    """読み終えた入力から値幅表を作り、何で代用したかと計算できない銘柄を ctx に残す。"""
    quote = _table(parts, "quote_today")
    if quote is None:
        return None
    _check_day(ctx)
    hits = _table(parts, "limit_hits")
    m = compute(quote, hits, trade_date=ctx.trade_date, last_quote=_last_quote(ctx, quote))
    unknown: dict[str, str] = {}
    notes = []

    hits_file = bool("limit_hits" in ctx.inventory.sources and ctx.inventory.get("limit_hits")
                     and "limit_hits" not in ctx.extra.get("dropped", []))
    n_exp = int((m["expanded"] != "").sum())
    if hits_file:
        notes.append(f"値幅の拡大（4倍）{n_exp} 銘柄")
    else:
        notes.append("値幅の拡大は分からない（制限値幅の該当銘柄が無い）")
        ctx.warnings.append("[limit_master] 制限値幅の該当銘柄が無いので、値幅が拡大される銘柄を通常の値幅で計算した")

    ev = _table(parts, "jpx_events")
    ex = ev.loc[(ev["event"] == "ex_rights") & (ev["date"].dt.normalize() == pd.Timestamp(ctx.target_date))] \
        if ev is not None else None
    if ev is None or not (ev["event"] == "ex_rights").any():
        ctx.warnings.append("[limit_master] 権利落ちの一覧が無いので、株式分割などで基準値段が変わる銘柄を見分けられない")
    else:
        kind = ex["text"].map(nfkc)
        same = kind.map(lambda t: not t or bool(_SAME_BASE.match(t)))
        for c, t in zip(ex.loc[~same, "code"], kind[~same]):
            unknown[c] = f"権利落ち（{t}）"
        n_div = int(ex.loc[kind == "配当", "code"].isin(set(m["code"])).sum())
        if n_div:
            notes.append(f"配当落ち {n_div} 銘柄は配当の分だけ基準値段が高い")

    pts = _table(parts, "pts_night")
    if pts is not None:
        p = m["code"].map(pts.drop_duplicates("code").set_index("code")["close"]).astype(float)
        slack = m["base_px"] * PTS_SLACK
        out = (p > m["max_px"] + slack) | (p < m["min_px"] - slack)
        for c in m.loc[out, "code"]:
            unknown.setdefault(c, "夜間PTSの値段が計算した値幅の外")
    unknown = {c: t for c, t in unknown.items() if c in set(m["code"])}
    if unknown:
        notes.append(f"計算できない {len(unknown)} 銘柄は予想から外す")
        head = "・".join(f"{c} {t}" for c, t in list(unknown.items())[:10])
        ctx.warnings.append(f"[limit_master] 基準値段を計算できないので予想から外す: {head}"
                            + (f" ほか {len(unknown) - 10} 銘柄" if len(unknown) > 10 else ""))
    m = m[~m["code"].isin(unknown)].reset_index(drop=True)
    ctx.extra["limit_unknown"] = set(unknown)
    ctx.extra["limit_calculated"] = True

    how = f"当日の終値と東証の値幅表で計算した {len(m):,} 銘柄（" + "・".join(notes) + "）"
    for x in ctx.extra.get("substitutes", []):
        if x["logical"] == "limit_master":
            x["how"], x["rows"] = how, int(len(m))
    ctx.gate("limit_master:calc", "warn", how)
    ctx.warnings.append(f"[limit_master] JAX の値幅表が無いので計算した: {how}")
    return m[COLS]
