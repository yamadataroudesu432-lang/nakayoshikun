"""過去8日の実データ（日報とJAXマスターだけ、使う列に絞ったもの）で入力側を回帰テストする。

各フォルダは抽出roid君1号の zip（フォルダ名＝予想対象日）から limit_master と jpx_日報 だけを抜いたもの。
日報（前営業日の相場）から出したストップ引けの一覧に、予想記録の「S高引け」「S安引け」が全部入ることを確かめる。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from stoppred.core.discover import discover
from stoppred.core.price_limit import stop_prices
from stoppred.loaders import load_all

ROOT = Path(__file__).resolve().parents[1]
DAYS_DIR = ROOT / "tests" / "fixtures" / "backtest_days"
RECORDS = ROOT / "tests" / "fixtures" / "records" / "予想記録.csv"
DAYS = sorted(p.name for p in DAYS_DIR.iterdir() if p.is_dir()) if DAYS_DIR.exists() else []


@pytest.fixture(scope="module")
def records():
    return pd.read_csv(RECORDS, dtype=str, encoding="utf-8-sig")


@pytest.mark.parametrize("day", DAYS)
def test_stop_closes_contain_records(day, records):
    inv = discover(DAYS_DIR / day, ROOT / "config" / "sources.toml")
    t, ctx = load_all(inv, day, config_dir=ROOT / "config", layout_dir=ROOT / "config" / "layouts",
                      only=["limit_master", "quote_today", "labels_daily"])
    q = t["quote_today"].dropna(subset=["close", "prev_close"])
    assert len(q) > 3900
    # 日報の終値＝この日のマスターの基準値段（ETF・最終気配などの例外は 2% 未満）
    m = q.merge(t["limit_master"][["code", "base_px"]], on="code")
    assert (m["close"] != m["base_px"]).mean() < 0.02
    hi = {c for c, x, p in zip(q["code"], q["close"], q["prev_close"]) if x == stop_prices(p)[0]}
    lo = {c for c, x, p in zip(q["code"], q["close"], q["prev_close"]) if x == stop_prices(p)[1]}
    r = records[records["日付"] == str(ctx.trade_date)]
    rec_hi = set(r.loc[(r["方向"] == "ストップ高") & r["結果"].str.contains("S高引け", na=False), "コード"])
    rec_lo = set(r.loc[(r["方向"] == "ストップ安") & r["結果"].str.contains("S安引け", na=False), "コード"])
    assert rec_hi <= hi, f"{ctx.trade_date}: 記録のS高引けが出ない {rec_hi - hi}"
    assert rec_lo <= lo, f"{ctx.trade_date}: 記録のS安引けが出ない {rec_lo - lo}"
