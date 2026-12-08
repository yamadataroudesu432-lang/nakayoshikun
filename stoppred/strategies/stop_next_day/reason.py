"""定型の理由文（B）。設計書 4章-11・1章。

条件番号・r・PTS値段と売買代金・材料の有無だけで組み立てる。地合い・外部記事は書かない。
文の形は strategies/stop_next_day.toml の [reason] にある。
"""
from __future__ import annotations

import math
from typing import Any

import pandas as pd


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def fmt_price(v: float) -> str:
    """578 → "578"、10.5 → "10.5"、1234 → "1,234"。"""
    if float(v).is_integer():
        return f"{int(v):,}"
    return f"{v:,.1f}".rstrip("0").rstrip(".")


def fmt_man(yen: float) -> str:
    """円 → 万円（四捨五入・3桁区切り）。15,200,000 → "1,520"。"""
    return f"{int(math.floor(yen / 10000 + 0.5)):,}"


def reason(row: pd.Series, rc: dict[str, Any]) -> str:
    price = _num(row.get("pts"))
    value = _num(row.get("pts_value"))
    traded = bool(row.get("pts_traded", price is not None))
    if price is None or not traded:
        pts = rc["no_pts"]
    else:
        tpl = rc["pts_day_template"] if row.get("pts_session") == "day" else rc["pts_template"]
        pts = tpl.format(price=fmt_price(price), value=fmt_man(value or 0.0))
    material = str(row.get("material") or "")
    material = f"、{material}" if material else ""
    tpl = rc["reference_template"] if bool(row.get("reference")) else rc["template"]
    return tpl.format(conditions=row.get("conditions", ""), r=float(row.get("r", 0.0)),
                      pts=pts, material=material)
