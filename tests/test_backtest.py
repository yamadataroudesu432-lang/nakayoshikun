"""バックテストの骨組み（A）。パターンは見本の簡易版（B の stop_next_day ができたら差し替え）。"""
import pandas as pd
import pytest

from stoppred.contracts import SameDayLeakError
from stoppred.evaluate.backtest import _band, run_backtest
from stoppred.strategies.base import LABEL_COLUMNS, PREDICTION_COLUMNS, Strategy, StrategyConfig
from conftest import ROOT


class DummyStrategy(Strategy):
    """r_up 上位を S高、r_down 上位を S安 とするだけの見本。"""
    name = "stop_next_day"

    def select(self, f, cfg):
        up = f.assign(direction="up", r=f["r_up"], stop=f["stop_high"])
        dn = f.assign(direction="down", r=f["r_down"], stop=f["stop_low"])
        return pd.concat([up, dn])

    def score(self, c, cfg):
        out = []
        for d, g in c.groupby("direction"):
            g = g.sort_values(["r", "code"], ascending=[False, True]).head(cfg.n).copy()
            g["rank"] = range(1, len(g) + 1)
            out.append(g)
        p = pd.concat(out)
        p = p.assign(base=p["base_px"], pts=p["pts_price"], conditions="見本", confidence="△",
                     hit_rate=0.1, material=p["material_text"], sector=p["sector33"],
                     reference=False, reason="")
        return p[list(PREDICTION_COLUMNS)].reset_index(drop=True)

    def label(self, pred, after):
        m = pred.merge(after, on="code", how="left")
        up = m["direction"] == "up"
        close_hit = (m["close"] == m["stop"])
        touch = (m["high"] >= m["stop"]) & up | (m["low"] <= m["stop"]) & ~up
        ret = m["close"] / m["prev_close"] - 1
        right = (ret > 0) & up | (ret < 0) & ~up
        mark = pd.Series("×", index=m.index).mask(right, "〇").mask(touch, "☆").mask(close_hit, "◎")
        return pd.DataFrame({"direction": m["direction"], "code": m["code"], "mark": mark,
                             "return": ret, "pnl_100": (m["close"] - m["prev_close"]) * 100,
                             "reached": mark.isin(["◎", "☆"])})[list(LABEL_COLUMNS)]

    def reason(self, row):
        return ""


def cfg(n=5):
    return StrategyConfig(name="stop_next_day", title="t", horizon_days=1,
                          directions=["up", "down"], n=n)


def test_backtest_one_day(tmp_path):
    from synth import make_raw
    raw_root = tmp_path / "raw"
    make_raw(raw_root / "2026-12-08", with_result_quote=True)
    res = run_backtest("2026-12-07", "2026-12-08", DummyStrategy(cfg()), root=ROOT,
                       raw_root=raw_root, history_dir=tmp_path / "h")
    assert len(res.rows) == 10
    assert {s["date"] for s in res.skipped} == {"2026-12-07"}
    top = res.rows.loc[(res.rows.direction == "up") & (res.rows["rank"] == 1)].iloc[0]
    assert top.code == "7001" and top.mark == "◎" and top.reached
    assert res.by_conditions.loc[0, "n"] == 10
    assert set(res.by_r_band.columns) == {"r_band", "n", "reach_rate", "direction_rate"}
    paths = res.write(tmp_path / "out", "t")
    assert all(p.exists() for p in paths)


def test_backtest_skips_day_whose_compose_folder_is_missing(tmp_path, monkeypatch):
    """組み合わせ表に載っている日のフォルダが手元に無くても、その日を飛ばして残りの日を続ける。"""
    from synth import make_raw
    import stoppred.evaluate.backtest as bt
    raw_root = tmp_path / "raw"
    make_raw(raw_root / "2026-12-08", with_result_quote=True)
    monkeypatch.setattr(bt, "load_compose", lambda root: {"2026-12-07": {"quote_today": "2026-12-06"}})
    res = run_backtest("2026-12-07", "2026-12-08", DummyStrategy(cfg()), root=ROOT,
                       raw_root=raw_root, history_dir=tmp_path / "h")
    assert len(res.rows) == 10
    assert [s["date"] for s in res.skipped] == ["2026-12-07"] and "2026-12-06" in res.skipped[0]["reason"]


def test_same_day_guard(tmp_path, monkeypatch):
    """正解に特徴量と同じ相場日のデータが来たら止める（E20）。"""
    from synth import make_raw
    import stoppred.evaluate.backtest as bt
    raw_root = tmp_path / "raw"
    make_raw(raw_root / "2026-12-08", with_result_quote=True)
    real = bt.labels_for

    def leak(day, *a, **k):
        lab = real(day, *a, **k)
        return lab.assign(trade_date=pd.Timestamp("2026-12-07"))
    monkeypatch.setattr(bt, "labels_for", leak)
    with pytest.raises(SameDayLeakError):
        run_backtest("2026-12-08", "2026-12-08", DummyStrategy(cfg()), root=ROOT,
                     raw_root=raw_root, history_dir=tmp_path / "h")


def test_band():
    b = [1.0, 0.9, 0.5, 0.25, 0.0]
    assert _band(1.2, b) == "1.00以上"
    assert _band(0.95, b) == "0.90〜1.00"
    assert _band(0.1, b) == "0.00〜0.25"
    assert _band(-0.1, b) == "0.00未満"


def test_check_layout(synth_raw):
    from stoppred.core.check_layout import check_layout
    ok, lines = check_layout(synth_raw, "2026-12-08")
    assert ok
    assert any(l.startswith("✓ limit_master") for l in lines)


def test_compose_and_price_table_substitute(tmp_path):
    """組み合わせ表で別の日のフォルダから取る・マスターが無い日は値幅表で代用して印を付ける。"""
    import shutil
    from stoppred.core.calendar import Calendar
    from stoppred.evaluate.backtest import compose_dir
    raw = tmp_path / "raw"
    src = ROOT / "tests" / "fixtures" / "2026-12-07"
    a = raw / "2026-12-07"; a.mkdir(parents=True)
    b = raw / "2026-12-06"; b.mkdir()
    for f in src.iterdir():
        if f.is_file() and "全銘柄_デイ" not in f.name:      # a はマスター無し
            shutil.copy2(f, a / f.name)
    shutil.copy2(src / "pts_Japannext_2026-12-04_FSA四本値_夜.csv",
                 b / "pts_Japannext_2026-12-04_FSA四本値_昼.csv")
    from datetime import date
    out, pv = compose_dir(date(2026, 12, 7), a, raw, {"2026-12-07": {"pts_day": "2026-12-06"}},
                          ROOT, tmp_path / "tmp")
    names = {f.name for f in out.iterdir()}
    assert "pts_Japannext_2026-12-04_FSA四本値_昼.csv" in names
    assert "pts_Japannext_2026-12-07_FSA四本値_昼.csv" not in names
    assert pv["sources_from"]["pts_day"].startswith("2026-12-06/")
    assert pv["price_table_substitute"] is True
    m = pd.read_csv(out / "jax_JAX_全銘柄_デイ__値幅表代用.csv", dtype={"symbol": str}).set_index("symbol")
    assert m.loc["4371", "base_px"] == 1510 and m.loc["4371", "max_px"] == 1910
