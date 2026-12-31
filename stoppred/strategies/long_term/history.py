"""長期目線パターン用: JPX株価_<コード>.json から1年分の日足と投資指標を読む（B）。

抽出ロイド君が quote_today の元として毎日保存する1銘柄1ファイルの JSON には、
section1.data["<コード>/T"] に次も入っている（いまの features は読んでいない）。
  A_HISTDAYL        … 約1年分の日足。1行 "YYYY/MM/DD,始値,高値,安値,終値,売買高,..." の改行区切り
  INDEX_INFOMATION  … 決算期ごとの EPS・1株純資産・ROE・PER・PBR・1株配当（連結・単体）
  MKCP              … 時価総額（円）
ここではそれを銘柄ごとの長期の指標（12か月の騰落率・値動きの大きさ・平均売買代金・PER・PBR・ROE・
配当利回りなど）にまとめた表にする。閾値は持たない（strategies/long_term.toml が持つ）。
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from stoppred.loaders.jpx_json import is_quote_json

METRIC_COLUMNS: tuple[str, ...] = (
    "code", "hist_days", "hist_last_date", "ret_12m", "ret_12_1", "ret_1m", "vol_60",
    "avg_value_60", "high_52w_ratio", "per", "pbr", "roe", "dividend", "dividend_yield",
    "market_cap", "fiscal_year",
)


def _f(v: Any) -> float:
    if v is None:
        return math.nan
    s = str(v).replace(",", "").strip()
    if s in ("", "-", "--"):
        return math.nan
    try:
        return float(s)
    except ValueError:
        return math.nan


def parse_histdayl(text: str | None) -> pd.DataFrame:
    """A_HISTDAYL → 日付・4本値・売買高の表（日付順、同じ日は後の行）。"""
    rows = []
    for line in (text or "").splitlines():
        p = line.strip().split(",")
        if len(p) < 6 or not re.match(r"^\d{4}/\d{2}/\d{2}$", p[0]):
            continue
        rows.append((p[0], _f(p[1]), _f(p[2]), _f(p[3]), _f(p[4]), _f(p[5])))
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"], format="%Y/%m/%d")
    df = df.dropna(subset=["close"]).drop_duplicates("date", keep="last")
    return df.sort_values("date").reset_index(drop=True)


def _fundamentals(info: Any) -> dict[str, float | str]:
    """INDEX_INFOMATION の一番新しい本決算。PER・PBR・ROE は連結を優先、配当は値のある行。"""
    out: dict[str, float | str] = {"per": math.nan, "pbr": math.nan, "roe": math.nan,
                                   "dividend": math.nan, "fiscal_year": ""}
    if not isinstance(info, list) or not info:
        return out
    rows = [r for r in info if isinstance(r, dict) and r.get("YEAR")]
    final = [r for r in rows if str(r.get("FY", "")) in ("連結", "単体") or "Final" in str(r.get("FYE", ""))]
    rows = final or rows                          # 中間（中連・中間）の行は PER 等が空なので本決算を使う
    if not rows:
        return out
    latest = max(str(r["YEAR"]) for r in rows)
    cur = [r for r in rows if str(r["YEAR"]) == latest]
    cur.sort(key=lambda r: 0 if str(r.get("FY", "")).startswith("連結") else 1)
    out["fiscal_year"] = latest
    for key, col in (("PER", "per"), ("PBR", "pbr"), ("ROE", "roe"), ("DIVD", "dividend")):
        for r in cur:
            v = _f(r.get(key))
            if not math.isnan(v):
                out[col] = v
                break
    return out


def metrics_from_record(code: str, rec: dict, *, trade_date: pd.Timestamp | None = None,
                        windows: dict[str, int] | None = None, hist: pd.DataFrame | None = None) -> dict[str, Any]:
    """hist に parse_histdayl の結果を渡せば、日足を読み直さない（予想タイプが日足を貯めるときに使う）。"""
    w = {"year": 245, "month": 21, "vol": 60, "value": 60, **(windows or {})}
    h = parse_histdayl(rec.get("A_HISTDAYL")) if hist is None else hist
    if trade_date is not None and not h.empty:
        h = h.loc[h["date"] <= trade_date]        # 相場日より後の値は使わない（E20 と同じ考え方）
    m: dict[str, Any] = {c: math.nan for c in METRIC_COLUMNS}
    m["code"] = code
    m["hist_days"] = int(len(h))
    m["hist_last_date"] = h["date"].iloc[-1] if len(h) else pd.NaT
    if len(h) >= 2:
        c = h["close"].to_numpy(float)
        last = c[-1]
        first = c[max(0, len(c) - 1 - w["year"])]
        m["ret_12m"] = last / first - 1
        if len(c) > w["month"]:
            m["ret_1m"] = last / c[-1 - w["month"]] - 1
            m["ret_12_1"] = c[-1 - w["month"]] / first - 1
        lr = np.diff(np.log(c[-(w["vol"] + 1):]))
        if len(lr) >= 2:
            m["vol_60"] = float(np.std(lr, ddof=1) * math.sqrt(245))
        tail = h.tail(w["value"])
        m["avg_value_60"] = float((tail["close"] * tail["volume"]).mean())
        hi = h["high"].tail(w["year"]).max()
        m["high_52w_ratio"] = last / hi if hi and not math.isnan(hi) else math.nan
    m.update(_fundamentals(rec.get("INDEX_INFOMATION")))
    m["market_cap"] = _f(rec.get("MKCP"))
    if len(h) and not math.isnan(m["dividend"]):
        m["dividend_yield"] = m["dividend"] / float(h["close"].iloc[-1])
    return m


FULL_JSON = 1000                # これより多ければ、全銘柄の日足・投資指標がそろった日とみなす
LOOKBACK_DAYS = 12              # 週に1回の全銘柄の取得を、年末年始の休みをはさんでも見つけられる日数


def is_partial(raw_dir: str | Path) -> bool:
    """当日の4本値を TradingView で取った日のフォルダか（JPX株価 JSON は、そこに無い数十銘柄だけ）。"""
    raw = Path(raw_dir)
    if not raw.is_dir() or not any(raw.glob("tvquote_*.csv")):
        return False
    return sum(1 for p in raw.glob("JPX株価_*.json") if is_quote_json(p)) < FULL_JSON


def full_json_dir(raw_dir: str | Path) -> Path | None:
    """全銘柄の JPX株価 JSON があるフォルダ。raw_dir が一部だけの日なら、隣の日付フォルダを新しい順に探す。無ければ None。"""
    from stoppred.core.datefmt import find_date
    raw = Path(raw_dir)
    if not is_partial(raw):
        return raw
    day = find_date(raw.name)
    if day is None:
        return None
    near = [(d, p) for p in raw.parent.iterdir() if p.is_dir() and (d := find_date(p.name))
            and 0 < (day - d).days <= LOOKBACK_DAYS]
    for _d, p in sorted(near, reverse=True):
        if sum(1 for f in p.glob("JPX株価_*.json") if is_quote_json(f)) >= FULL_JSON:
            return p
    return None


def _read(path: Path) -> tuple[str, dict] | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    data = ((obj or {}).get("section1") or {}).get("data")
    if not isinstance(data, dict) or not data:
        return None
    key, rec = next(iter(data.items()))
    if not isinstance(rec, dict):
        return None
    code = str(rec.get("TTCODE2") or key.split("/")[0]).strip()
    return code, rec


def load_metrics(raw_dir: str | Path, *, trade_date: Any = None,
                 windows: dict[str, int] | None = None) -> pd.DataFrame:
    """raw フォルダの JPX株価_<コード>.json（答え合わせ用の __judge は除く）から指標の表を作る。
    同じ銘柄が複数あるときは保存が新しい方。"""
    raw = Path(raw_dir)
    td = pd.Timestamp(trade_date) if trade_date is not None else None
    files = sorted((p for p in raw.glob("JPX株価_*.json") if is_quote_json(p) and "__judge" not in p.name),
                   key=lambda p: (p.stat().st_mtime, p.name))
    recs: dict[str, dict] = {}
    for p in files:
        got = _read(p)
        if got:
            recs[got[0]] = got[1]
    rows = [metrics_from_record(c, r, trade_date=td, windows=windows) for c, r in sorted(recs.items())]
    df = pd.DataFrame(rows, columns=list(METRIC_COLUMNS))
    df["code"] = df["code"].astype(str)
    return df
