"""制限値幅（設計書 3.1、E03・E04）。全段・床打ち・マスター優先。"""
import math

import pandas as pd
import pytest

from stoppred.core.price_limit import apply_stops, limit_width, load_table, stop_prices

# 東証の制限値幅表（全段）
TABLE = [(100, 30), (200, 50), (500, 80), (700, 100), (1000, 150), (1500, 300), (2000, 400),
         (3000, 500), (5000, 700), (7000, 1000), (10000, 1500), (15000, 3000), (20000, 4000),
         (30000, 5000), (50000, 7000), (70000, 10000), (100000, 15000), (150000, 30000),
         (200000, 40000), (300000, 50000), (500000, 70000), (700000, 100000), (1000000, 150000),
         (1500000, 300000), (2000000, 400000), (3000000, 500000), (5000000, 700000),
         (7000000, 1000000), (10000000, 1500000), (15000000, 3000000), (20000000, 4000000),
         (30000000, 5000000), (50000000, 7000000)]


@pytest.mark.parametrize("upper,width", TABLE)
def test_every_band(upper, width):
    assert limit_width(upper - 1) == width          # 段の内側
    nxt = dict(TABLE).get(upper)
    assert limit_width(upper) != width or upper == TABLE[-1][0]   # 上限ちょうどは次の段


def test_top_band():
    assert limit_width(50_000_000) == 10_000_000
    assert limit_width(1e12) == 10_000_000


def test_e03_not_truncated_at_50000():
    assert limit_width(60_000) == 10_000             # 打ち切り版は 7,000 だった
    assert limit_width(120_000) == 30_000


def test_known_stocks():
    assert stop_prices(1790) == (2190, 1390)         # 4498 サイバートラスト 12/04
    assert stop_prices(439)[0] == 519                # 3858 ユビキタスAI
    assert stop_prices(163)[0] == 213                # 4260
    assert stop_prices(4045)[0] == 4745              # 338A


def test_floor():
    hi, lo = stop_prices(12)
    assert hi == 42 and lo == 1.0                    # 東証は1円が下限
    assert stop_prices(12, min_low=0.1)[1] == 0.1    # JAX（0.1円刻み）はマスターの値を使う


def test_invalid():
    assert math.isnan(limit_width(0)) and math.isnan(limit_width(float("nan")))


def test_master_wins_e04():
    df = pd.DataFrame({"code": ["1001", "1002"], "base": [500.0, 500.0]})
    master = pd.DataFrame({"code": ["1001"], "base_px": [500.0], "max_px": [660.0], "min_px": [340.0]})
    out = apply_stops(df, "base", master=master)
    assert out.loc[0, "stop_high"] == 660 and out.loc[0, "limit_source"] == "master"   # 値幅拡大
    assert out.loc[1, "stop_high"] == 600 and out.loc[1, "limit_source"] == "table"


def test_table_file_sorted():
    bounds, widths = load_table()
    assert list(bounds) == sorted(bounds) and len(bounds) == len(TABLE) + 1
