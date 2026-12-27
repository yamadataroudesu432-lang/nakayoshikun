"""取組比率の単位（KI-56）。JPX の表は％（売残÷買残×100）、使う側は倍。本物の 2026-12-07 の表で確かめる。"""
import copy
from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from b_sample import row, table
from conftest import FIXTURES
from stoppred.features.supply import build_supply, ratio_times
from stoppred.loaders import margin as M

D = date(2026, 12, 8)


def _ctx(df):
    return SimpleNamespace(inventory=SimpleNamespace(get=lambda k: ["x"]), read_raw=lambda fi, k: None,
                           apply=lambda k, raw, fi: SimpleNamespace(df=df))


@pytest.fixture(scope="module")
def real():
    from stoppred.core.io_utils import read_csv_raw
    raw, _ = read_csv_raw(FIXTURES / "2026-12-07" / "jpx_個別銘柄信用取引残高表.csv", ["utf-8-sig", "cp932"])
    df = raw.iloc[1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[0]]
    num = lambda c: pd.to_numeric(df[c].astype(str).str.replace(",", ""), errors="coerce")  # noqa: E731
    return pd.DataFrame({"code": df["証券コード"].astype(str), "short_balance": num("合計売残高"),
                         "long_balance": num("合計買残高"), "short_change": num("合計売残高_前日比"),
                         "short_long_ratio": num("取組比率")}).reset_index(drop=True)


def test_real_table_is_percent_and_features_are_times(real):
    m = M.load(_ctx(real), "margin_balance")
    assert m["short_long_ratio"].tolist() == real["short_long_ratio"].tolist()      # 貯める表は JPX のまま
    t = ratio_times(m)
    own = (real["short_balance"] / real["long_balance"].replace(0, np.nan)).set_axis(real["code"])
    ok = own.notna()
    assert ok.sum() > 300 and (t.reindex(own.index)[ok] - own[ok]).abs().max() < 0.001
    assert t["1563"] == pytest.approx(0.021)                                       # 売残 1,112・買残 51,819
    f = build_supply(real["code"], None, m, trade_date=date(2026, 12, 7), target_date=D)
    up = f[(f["short_long_ratio"] >= 1.0) & (f["short_change"] > 0)]
    assert len(up) == 9                                                            # ％を倍と読んでいたときは 40


def test_same_unit_when_the_column_is_missing_or_already_times(real):
    want = ratio_times(M.load(_ctx(real), "margin_balance"))
    both = real["short_balance"] > 0
    keep = real.loc[both, "code"]
    no_col = ratio_times(M.load(_ctx(real.drop(columns="short_long_ratio")), "margin_balance"))
    times = ratio_times(M.load(_ctx(real.assign(short_long_ratio=real["short_long_ratio"] / 100)), "margin_balance"))
    for got in (no_col, times):
        assert (got.reindex(keep) - want.reindex(keep)).abs().max() < 0.001


def test_hold_1week_gives_the_point_to_short_heavy_stocks():
    from stoppred.strategies.registry import load_strategy
    st = load_strategy("hold_1week")
    p = st.score(st.select(table([
        row("1001", close=1050, value=5e8, short_long_ratio=1.5, short_change=100.0),    # 売り長で売残増
        row("1002", close=1050, value=5e8, short_long_ratio=0.005, short_change=100.0),  # 売残がほとんど無い
        row("1003", close=1050, value=5e8, short_long_ratio=1.5, short_change=-100.0),   # 売残が減った
    ]), st.cfg), st.cfg)
    got = {r["code"]: "売り長" in r["reason"] for _, r in p.iterrows()}
    assert got == {"1001": True, "1002": False, "1003": False}
    params = copy.deepcopy(st.cfg.params)                      # 前の版の toml（supply_ratio_max だけ）でも止まらない
    params["score"].pop("supply_ratio_min")
    params["score"]["supply_ratio_max"] = 1.0
    from stoppred.strategies.hold_1week import check_params
    check_params(params)


def test_types_read_rows_saved_by_the_old_version(tmp_path, monkeypatch):
    """前の版が貯めた t_margin・t_features は％。どちらも倍に直して使い、貯めた行は書き換えない。"""
    monkeypatch.setenv("NAKAYOSHI_STORE", "1")
    from stoppred.core.store import save_table
    from stoppred.ptypes.runner import Context, connect, load_inputs
    con = connect(tmp_path)
    f = table([row("1001", short_long_ratio=150.0), row("1002", short_long_ratio=2.1)])
    m = pd.DataFrame({"code": ["1001", "1002"], "short_long_ratio": [150.0, 2.1],
                      "short_change": [1.0, 1.0], "lending_restricted": [False, False]})
    q = pd.DataFrame({"code": ["1001"], "trade_date": ["2026-12-07"]})
    for name, df in (("features", f), ("margin", m), ("quote_today", q)):
        save_table(con, name, D, df)
    con.commit()
    got, tables, td = load_inputs(tmp_path, D, con, None, [])
    assert got.set_index("code")["short_long_ratio"].to_dict() == pytest.approx({"1001": 1.5, "1002": 0.021})
    ctx = SimpleNamespace(con=con, t=D)
    h = Context.margin_history(ctx, 120)
    assert h.set_index("code")["short_long_ratio"].to_dict() == pytest.approx({"1001": 1.5, "1002": 0.021})
    assert con.execute('SELECT MAX(short_long_ratio) FROM "t_margin"').fetchone()[0] == 150.0
    con.close()
