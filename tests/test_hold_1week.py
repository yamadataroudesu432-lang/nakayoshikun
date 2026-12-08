"""1週間保有パターン（B）。設計書 13章。見本の特徴量（b_sample）と合成データで確かめる。"""
import copy
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from b_sample import row, table
from stoppred.strategies.base import LABEL_COLUMNS, PREDICTION_COLUMNS
from stoppred.strategies.hold_1week import ConfigError, check_params
from stoppred.strategies.registry import load_strategy

B = 100_000_000


@pytest.fixture
def st():
    return load_strategy("hold_1week")


def feats():
    return table([
        # 当日 +8%・代金5億・業種上位・好材料 → 一番上
        row("1001", sector33="電気機器", close=1080, value=5 * B, r_up=0.3, sector_rank_up=1,
            material_good=True, material_text="好材料: 上方修正"),
        # 当日 +4%・代金2億
        row("1002", sector33="化学", close=1040, value=2 * B, r_up=0.1, sector_rank_up=20),
        # 売り長で売残増
        row("1003", sector33="化学", close=1030, value=1.5 * B, short_long_ratio=0.8,
            short_change=1000, sector_rank_up=20),
        # 代金が足りない
        row("1004", close=1100, value=0.5 * B),
        # 下げた
        row("1005", close=980, value=3 * B),
        # 終値S高は外す
        row("1006", close=1150, value=3 * B, closed_stop_high=True),
        # 悪材料は外す
        row("1007", close=1050, value=3 * B, material_bad=True),
        # PTS で下げている（r<0）
        row("1008", close=1050, value=3 * B, r_up=-0.2),
        # universe 外
        row("1009", close=1050, value=3 * B, in_universe=False),
        # 同じ業種4つ目以降は落ちる
        row("1010", sector33="化学", close=1020, value=1.2 * B),
        row("1011", sector33="化学", close=1010, value=1.1 * B),
    ])


def test_select_filters(st):
    c = st.select(feats(), st.cfg)
    assert set(c["code"]) == {"1001", "1002", "1003", "1010", "1011"}
    assert (c["direction"] == "up").all()


def test_score_order_columns_and_caps(st):
    p = st.score(st.select(feats(), st.cfg), st.cfg)
    assert list(p.columns[:len(PREDICTION_COLUMNS)]) == list(PREDICTION_COLUMNS)
    assert p.iloc[0]["code"] == "1001" and p.iloc[0]["rank"] == 1
    assert "業種" in p.iloc[0]["conditions"] and "材料" in p.iloc[0]["conditions"]
    assert (p["sector"] == "化学").sum() == 3                 # max_per_sector
    assert p["confidence"].isin(["◎", "○", "△"]).all()
    assert p["hit_rate"].between(0, 1).all()
    assert p.iloc[0]["reason"].startswith("【1週間保有】当日 +8.0%")
    assert st.few_candidates                                 # 4 < 10


def test_deterministic(st):
    f = feats()
    a = st.score(st.select(f, st.cfg), st.cfg)
    b = st.score(st.select(f.sample(frac=1, random_state=3), st.cfg), st.cfg)
    pd.testing.assert_frame_equal(a, b)


def test_label_entry_open_and_exit_close(st):
    p = st.score(st.select(feats(), st.cfg), st.cfg)
    prices = pd.DataFrame({
        "code": ["1001", "1002", "1003", "1001", "1002", "1003"],
        "trade_date": pd.to_datetime(["2026-12-08"] * 3 + ["2026-12-14"] * 3),
        "prev_close": [1080, 1040, 1030, 1150, 1000, 1000],
        "open": [1100, 1050, float("nan"), 1150, 1000, 1000],
        "high": [1120, 1060, 1040, 1250, 1000, 1000],
        "low": [1090, 1030, 1020, 1100, 990, 990],
        "close": [1110, 1045, 1035, 1210, 1080, 1000],
    })
    lab = st.label(p, prices).set_index("code")
    assert list(lab.columns[:len(LABEL_COLUMNS) - 1]) == [c for c in LABEL_COLUMNS if c != "code"]
    assert lab.loc["1001", "return"] == pytest.approx(1210 / 1100 - 1)      # ◎（+10%）
    assert lab.loc["1001", "mark"] == "◎" and lab.loc["1001", "pnl_100"] == pytest.approx(11000)
    assert lab.loc["1002", "mark"] == "〇"                                    # 1080/1050 = +2.9%
    assert lab.loc["1003", "mark"] in ("〇", "×")                              # 始値なし → 前日終値で建て
    assert lab.loc["1003", "entry_px"] == 1030
    assert lab.loc["1010", "mark"] == "－" and not lab.loc["1010", "reached"]


@pytest.mark.parametrize("sec,key,val", [
    ("select", "max_day_return", -0.5), ("judge", "big_return", 0.01),
    ("confidence", "mid_score_min", 9.0), ("hit_rate", "◎", 1.5)])
def test_check_params_rejects(st, sec, key, val):
    p = copy.deepcopy(st.cfg.params)
    p[sec][key] = val
    with pytest.raises(ConfigError):
        check_params(p)


def test_predict_writes_hold_1week_folder(synth_raw, tmp_path):
    from stoppred import api
    now = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)
    res = api.run_predict("2026-12-08", "hold_1week", raw_dir=synth_raw, out_root=tmp_path / "out",
                          history_dir=tmp_path / "hist", now=now)
    d = tmp_path / "out" / "2026-12-08" / "hold_1week"
    assert res.exit_code in (0, 4)
    for f in ("predict.json", "predict.xlsx", "status.json", "_DONE"):
        assert (d / f).exists(), f
    j = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    assert j["strategy"] == "hold_1week" and j["stop_low"] == []
    assert len(j["stop_high"]) <= 10       # 合成データは代金が小さく0件でも、出力一式は必ず出る（終了コード4）
