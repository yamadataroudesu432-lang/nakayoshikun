"""照合ゲート（設計書 4章・6章 E01 E02 E05 E20）。

  date_gate        … 当日データと翌日マスターが同じ相場日の流れか（E01）
  double_band_gate … 2倍値幅帯を掴んでいないか（E02）
  code_ratio       … コード列が壊れていないか（E05）
  assert_forward   … 検証で同日の値を特徴量と正解の両方に使っていないか（E20）
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from stoppred.contracts import DateGateError, MissingInputError, SameDayLeakError
from stoppred.core.price_limit import limit_width


def match_rate(left: pd.DataFrame, lcol: str, right: pd.DataFrame, rcol: str,
               tol: float = 0.5) -> tuple[float, int]:
    """code で突き合わせ、left[lcol] と right[rcol] の差が tol 以下の割合と件数。"""
    a = left[["code", lcol]].dropna().drop_duplicates("code")
    b = right[["code", rcol]].dropna().drop_duplicates("code")
    m = a.merge(b, on="code", suffixes=("_l", "_r"))
    if m.empty:
        return 0.0, 0
    lc = lcol if lcol != rcol else f"{lcol}_l"
    rc = rcol if lcol != rcol else f"{rcol}_r"
    ok = (np.abs(m[lc].astype(float) - m[rc].astype(float)) <= tol)
    return float(ok.mean()), int(len(m))


def classify_quote(quote: pd.DataFrame, master: pd.DataFrame, *, min_rate: float,
                   tol: float) -> tuple[str, float, float]:
    """jpxquote 1本が予想側（当日終値＝翌日基準値段）か答え側（前日終値＝基準値段）かを判定。

    戻り値 (role, close_rate, prev_rate)。role は "input" / "result" / "unknown"。
    """
    close_rate, _ = match_rate(quote, "close", master, "base_px", tol)
    prev_rate, _ = match_rate(quote, "prev_close", master, "base_px", tol)
    if close_rate >= min_rate and prev_rate >= min_rate and abs(close_rate - prev_rate) < 0.2:
        return "unknown", close_rate, prev_rate       # どちらとも言えない（値動きがほぼ無い表）
    if close_rate >= min_rate and close_rate >= prev_rate:
        return "input", close_rate, prev_rate
    if prev_rate >= min_rate:
        return "result", close_rate, prev_rate
    return "unknown", close_rate, prev_rate


def date_gate(rate: float, *, min_rate: float, what: str, strict: bool = True) -> str:
    """一致率が min_rate 未満なら DateGateError（終了コード2）。戻り値は ✓/⚠ の状態。"""
    if rate < min_rate:
        msg = f"{what}: 一致率 {rate:.1%} < {min_rate:.0%}（別営業日のデータ）"
        if strict:
            raise DateGateError(msg)
        return "warn"
    return "ok"


def double_band_gate(master: pd.DataFrame, *, ratio: float = 2.0, tolerance: float = 0.15,
                     sample: int = 200, share: float = 0.5) -> dict:
    """E02: マスターの幅（max_px − base_px）を東証表と比べる。比が 2.0 の銘柄が
    サンプルの share を超えたら止める（値幅拡大措置の銘柄は少数なので混ざっても止まらない）。"""
    m = master.dropna(subset=["base_px", "max_px"]).sort_values("code").head(sample)
    if m.empty:
        return {"checked": 0, "double": 0, "ratio_median": float("nan")}
    w = m["base_px"].map(limit_width)
    r = (m["max_px"] - m["base_px"]) / w
    dbl = int((np.abs(r - ratio) <= tolerance).sum())
    res = {"checked": int(len(m)), "double": dbl, "ratio_median": float(r.median())}
    if dbl / len(m) > share:
        raise MissingInputError(
            f"値幅が東証の {ratio} 倍の銘柄が {dbl}/{len(m)}（2倍値幅帯のファイル。使用禁止）",
            logical="limit_master")
    return res


def code_ratio(df: pd.DataFrame, known: set[str]) -> float:
    if df is None or df.empty:
        return 1.0
    return float(df["code"].isin(known).mean())


def assert_forward(feature_trade_date: date | str, label_trade_date: date | str) -> None:
    """E20: 正解の相場日は特徴量の相場日より後でなければならない。"""
    f = pd.Timestamp(feature_trade_date).normalize()
    l_ = pd.Timestamp(label_trade_date).normalize()
    if not l_ > f:
        raise SameDayLeakError(
            f"同日測定: 特徴量の相場日 {f.date()} と正解の相場日 {l_.date()}（前日情報→翌日結果のみ）")
