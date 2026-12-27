"""呼値の切り上げを見た ◎ の判定（KI-36）。計算のストップ値段と終値は実際の日報の値、ほかの列は形をそろえるための値。"""
import pandas as pd
import pytest

from stoppred import factcheck
from stoppred.core import marks as MK
from stoppred.core.ticks import closed_at_stop, round_up, tick_size
from stoppred.strategies.registry import load_strategy

TOL = 0.001


@pytest.mark.parametrize("price, tick", [
    (999, 1), (3000, 1), (3001, 5), (5000, 5), (5001, 10), (30000, 10), (30001, 50), (50001, 100),
    (300001, 500), (500001, 1000), (3000001, 5000), (5000001, 10000), (30000001, 50000), (50000001, 100000)])
def test_tick_table(price, tick):
    assert tick_size(price) == tick


def test_round_up():
    assert round_up(3467) == 3470 and round_up(3470) == 3470 and round_up(2690) == 2690
    assert round_up(0.1 * 3 * 10) == 3                      # 小数の誤差で1段上げない


# (方向, 計算のストップ値段, 前日終値, 高値, 安値, 終値, 記号)
CASES = [
    ("up", 3467, 2967, 3470, 2990, 3470, "◎"),             # 3778 10/29
    ("up", 3066, 2566, 3070, 2600, 3070, "◎"),             # 4994 11/10
    ("up", 3491, 2991, 3495, 3000, 3495, "◎"),             # 212A
    ("up", 3298, 2798, 3300, 2800, 3300, "◎"),             # 674A
    ("up", 3398, 2898, 3400, 2900, 3350, "☆"),             # 338A 11/19（高値 3,400・終値 3,350）
    ("up", 3131, 2627, 3610, 2700, 3610, "☆"),             # 4847（値幅の拡大。離れた値段は ◎ にしない）
    ("up", 2690, 2190, 2690, 2200, 2690, "◎"),             # 端数なしは今までどおり
    ("up", 2690, 2190, 2689, 2200, 2689, "〇"),
    ("down", 6451, 7451, 7400, 6458, 6460, "〇"),           # 6890 の形（S安は切り上げない）
    ("down", 6451, 7451, 7400, 6451, 6451, "◎"),
]


@pytest.mark.parametrize("d, stop, prev, high, low, close, want", CASES)
def test_label_factcheck_and_custom_marks_agree(d, stop, prev, high, low, close, want):
    st = load_strategy("stop_next_day")
    pred = pd.DataFrame({"direction": [d], "code": ["1"], "stop": [stop]})
    px = pd.DataFrame({"code": ["1"], "prev_close": [prev], "open": [prev], "high": [high], "low": [low],
                       "close": [close]})
    got = st.label(pred, px).iloc[0]
    assert got["mark"] == want and bool(got["reached"]) is (want in "◎☆")
    row = {"direction": d, "stop": stop, "prev_close": prev, "high": high, "low": low, "close": close}
    assert factcheck.expected_mark(row, {"stop_tolerance": TOL, "lot": 100})[0] == want
    assert MK.row_values(row)["終値ストップ"] is (want == "◎")


def test_missing_values_are_not_a_stop():
    nan = float("nan")
    assert not closed_at_stop(None, 100, True, TOL) and not closed_at_stop(100, None, True, TOL)
    assert not closed_at_stop(nan, 100, True, TOL) and not closed_at_stop(100, nan, True, TOL)
