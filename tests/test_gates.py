"""照合ゲート（E01 別日混入・E02 2倍帯・E05 コード破損・E20 同日測定）。"""
from datetime import date

import pandas as pd
import pytest

from stoppred.contracts import DateGateError, MissingInputError, SameDayLeakError
from stoppred.core.gates import assert_forward, classify_quote, double_band_gate, match_rate
from stoppred.core.price_limit import stop_prices
from synth import settle


def master(n=300, mult=1.0):
    rows = []
    for i in range(n):
        b = 200.0 + i * 13
        hi, lo = stop_prices(b)
        rows.append({"code": str(3000 + i), "base_px": b, "max_px": b + (hi - b) * mult,
                     "min_px": lo})
    return pd.DataFrame(rows)


def test_double_band_e02():
    double_band_gate(master())
    with pytest.raises(MissingInputError):
        double_band_gate(master(mult=2.0))
    m = master()
    m.loc[:5, "max_px"] = m.loc[:5, "base_px"] + (m.loc[:5, "max_px"] - m.loc[:5, "base_px"]) * 2
    double_band_gate(m)                              # 値幅拡大の数銘柄では止まらない


def test_classify_quote_e01():
    m = master()
    inp = pd.DataFrame({"code": m["code"], "prev_close": m["base_px"] - 5, "close": m["base_px"]})
    res = pd.DataFrame({"code": m["code"], "prev_close": m["base_px"], "close": m["base_px"] + 7})
    old = pd.DataFrame({"code": m["code"], "prev_close": m["base_px"] - 9, "close": m["base_px"] - 5})
    assert classify_quote(inp, m, min_rate=0.5, tol=0.5)[0] == "input"
    assert classify_quote(res, m, min_rate=0.5, tol=0.5)[0] == "result"
    assert classify_quote(old, m, min_rate=0.5, tol=0.5)[0] == "unknown"    # 1日古い


def test_stale_quote_stops_exit2(tmp_path):
    """jpxquote が1日古い（日報 263/3,879 の事例）→ 終了コード2。"""
    from synth import make_raw
    from stoppred.features import build
    raw = make_raw(tmp_path / "r")
    m = pd.read_csv(raw / "jax_全銘柄_デイ.csv", dtype={"symbol": str})
    m["base_px"] = m["base_px"] + 3            # マスターが別の日
    m["max_px"] = m["max_px"] + 3
    m["min_px"] = m["min_px"] + 3
    m.to_csv(raw / "jax_全銘柄_デイ.csv", index=False, encoding="utf-8-sig")
    (raw / "jax_全銘柄_デイ (1).csv").unlink()
    settle(raw)
    with pytest.raises(DateGateError) as e:
        build("2026-12-08", raw, history_dir=tmp_path / "h")
    assert e.value.exit_code == 2


def test_corrupt_ranking_like_code_column(tmp_path):
    """E05: 推奨データのコード列が壊れていたら、その表を使わずに続行。"""
    from synth import make_raw
    from stoppred.features import build
    raw = make_raw(tmp_path / "r")
    pd.DataFrame({"コード": ["10135", "27600", "9999"] * 5, "理由": ["x"] * 15}).to_csv(
        raw / "jax_PTS信用取引禁止銘柄.csv", index=False, encoding="cp932")
    settle(raw)
    fs = build("2026-12-08", raw, history_dir=tmp_path / "h")
    assert any("lending_restriction" in w and "不使用" in w for w in fs.warnings)


def test_match_rate():
    a = pd.DataFrame({"code": ["1", "2", "3"], "x": [1.0, 2.0, 3.0]})
    b = pd.DataFrame({"code": ["1", "2", "4"], "y": [1.0, 2.6, 9.0]})
    assert match_rate(a, "x", b, "y", 0.5) == (0.5, 2)


def test_same_day_e20():
    assert_forward(date(2026, 12, 4), date(2026, 12, 7))
    with pytest.raises(SameDayLeakError):
        assert_forward(date(2026, 12, 7), date(2026, 12, 7))
