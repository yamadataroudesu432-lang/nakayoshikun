"""9つの評価指標（N-08）。judge.json の metrics に入れる。今までの summary の名前と値は変えない。

summary の direction_rate は☆（途中だけストップ）を全部的中に数える。☆は逆方向で終わることもあるので、
ここでは騰落率（当日終値÷前日終値−1）の向きだけで決める。0% は外れ。

  - 参考（条件外の数合わせ）の行は別に数える（reference）。
  - 分母が 0・材料が足りないときは null にし、理由を reasons に書く（0 にしない）。
  - 寄り付きより後に作った予想は、全部 null にする（事後）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

SCHEMA = "nakayoshi-metrics/1"
MIN_COVERAGE = 0.95      # 見逃し率: 予想の対象銘柄のうち、当日の4本値がある銘柄の割合の下限
KEYS = {"up": "stop_high", "down": "stop_low"}


def _rate(n: int, of: int) -> float | None:
    return round(n / of, 6) if of else None


def _group(rows: pd.DataFrame, *, stops: bool) -> dict[str, Any]:
    """1つのまとまり（上昇だけ・下落だけなど）の数と割合。"""
    ret = pd.to_numeric(rows["return"], errors="coerce")
    judged = rows["mark"].ne("－") & ret.notna()
    up = rows["direction"].eq("up")
    hit = judged & ((up & (ret > 0)) | (~up & (ret < 0)))
    n = int(judged.sum())
    out: dict[str, Any] = {
        "n": len(rows), "judged": n, "unjudged": len(rows) - n,
        "direction_hits": int(hit.sum()), "direction_hit_rate": _rate(int(hit.sum()), n),
        "average_return": round(float(ret[judged].mean()), 6) if n else None,
    }
    if stops:
        close = int((judged & rows["mark"].eq("◎")).sum())
        touch = close + int((judged & rows["mark"].eq("☆")).sum())
        out |= {"stop_reached": touch, "stop_reach_rate": _rate(touch, n),
                "stop_closed": close, "stop_close_rate": _rate(close, n)}
    return out


def _missed(rows: pd.DataFrame, universe: pd.DataFrame | None, prices: pd.DataFrame | None,
            tol: float) -> tuple[dict[str, Any], str]:
    """見逃し: 予想の対象銘柄で実際にストップに届いたのに、その方向の予想（参考を含む）に無かったもの。"""
    if universe is None or universe.empty:
        return {}, "予想のときの対象銘柄の一覧（universe.csv）が無い"
    if prices is None or prices.empty:
        return {}, "当日の全銘柄の4本値が無い"
    px = prices.drop_duplicates("code", keep="first").set_index("code")[["high", "low"]].apply(
        pd.to_numeric, errors="coerce").dropna()
    u = universe.set_index("code").join(px, how="left")
    have = u["high"].notna()
    cover = float(have.mean())
    info: dict[str, Any] = {"universe": len(u), "priced": int(have.sum()), "coverage": round(cover, 6)}
    if cover < MIN_COVERAGE:
        return info, f"対象銘柄の4本値が {cover:.1%} しか無い（{MIN_COVERAGE:.0%} 以上で計算する）"
    for d, key in KEYS.items():
        reached = u.index[have & ((u["high"] >= u["stop_high"] - tol) if d == "up" else (u["low"] <= u["stop_low"] + tol))]
        listed = set(rows.loc[rows["direction"].eq(d), "code"])
        miss = sorted(c for c in reached if c not in listed)
        info[key] = {"reached": len(reached), "missed": len(miss), "miss_rate": _rate(len(miss), len(reached)),
                     "missed_codes": miss}
    return info, ""


def load_universe(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_csv(path, dtype={"code": str}, encoding="utf-8")
    except (OSError, ValueError):
        return None
    return df if {"code", "stop_high", "stop_low"} <= set(df.columns) else None


def compute(pred: pd.DataFrame, labels: pd.DataFrame, *, timing: str, horizon_days: int = 1,
            universe: pd.DataFrame | None = None, prices: pd.DataFrame | None = None,
            tol: float = 0.001) -> dict[str, Any]:
    """timing は 事前／事後／不明（core/versions.for_judge）。"""
    base = {"schema": SCHEMA, "timing": timing}
    if timing != "事前":
        why = "寄り付き（9:00）より後に作った予想" if timing == "事後" else "予想を作った時刻が分からない"
        return {**base, "counted": False, "reasons": [f"{why}なので成績に入れない"], "predictions": 0,
                "excluded_predictions": len(pred)}
    m = pred[["direction", "code", "reference"]].merge(labels[["direction", "code", "mark", "return"]],
                                                     on=["direction", "code"], how="left")
    m["mark"] = m["mark"].fillna("－")
    ref = m["reference"].astype(bool)
    stops = horizon_days <= 1
    reasons: list[str] = []
    out: dict[str, Any] = {**base, "counted": True, "predictions": int((~ref).sum())}

    def block(rows: pd.DataFrame) -> dict[str, Any]:
        return {"all": _group(rows, stops=False),
                **{key: _group(rows.loc[rows["direction"].eq(d)], stops=stops) for d, key in KEYS.items()}}
    out |= block(m.loc[~ref])
    out["reference"] = block(m.loc[ref])
    for key, name in (("all", "全体"), ("stop_high", "上昇"), ("stop_low", "下落")):
        if not out[key]["judged"]:
            reasons.append(f"{name}: 判定できた予想が 0 件")
    if stops:
        out["miss"], why = _missed(m, universe, prices, tol)
        if why:
            reasons.append(f"見逃し率: {why}")
        for d, name in (("stop_high", "ストップ高"), ("stop_low", "ストップ安")):
            if out["miss"].get(d, {}).get("reached") == 0:
                reasons.append(f"見逃し率（{name}）: 実際に届いた銘柄が 0 件")
    else:
        out["miss"] = {}
        reasons.append("ストップの到達率・終値ストップ率・見逃し率: 何日も持つパターンでは数えない")
    return {**out, "reasons": reasons}
