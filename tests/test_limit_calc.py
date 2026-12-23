"""JAX の値幅表が無い日に、東証の決まりで値幅を計算する（loaders/limit_calc.py、[substitute] jax_missing）。"""
from __future__ import annotations

import pandas as pd
import pytest

from conftest import ROOT
from stoppred import api
from stoppred.core.calendar import Calendar
from stoppred.core.discover import discover
from stoppred.core.readiness import assess
from stoppred.features import build
from stoppred.loaders import limit_calc, load_all
from synth import settle
from test_quote_substitute import NOW, T, _drop

FIX = ROOT / "tests" / "fixtures"
DAYS = ["2026-10-21", "2026-10-29", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10",
        "2026-11-19", "2026-12-07"]
# 値幅が拡大されていた銘柄（JAX の実データと、東証のお知らせ 2026-11-06・11-09 で確認）。当時の
# 制限値幅_該当銘柄.csv は残っていないので、載っていたはずの行を書く。318A は ETF（別の表。予想の対象外）
EXPANDED = {"2026-11-04": ("6370", "down"), "2026-11-05": ("6262", "up"), "2026-11-09": ("7600", "down"),
            "2026-11-10": ("2914", "down")}
# 基準値段が当日終値と違う銘柄の数（配当落ち・分割・最終気配。10/29 は10月末の権利落ち）
BASE_DIFF = {"2026-10-29": 69, "2026-11-09": 32}


def _hits(rows, day):
    return pd.DataFrame([{"code": c, "date": pd.Timestamp(day), "direction": d, "allocation": True,
                          "consecutive_days": float(n)} for c, d, n in rows])


@pytest.mark.parametrize("day", DAYS)
def test_calculated_table_matches_jax(day):
    """JAX がある過去の日で突き合わせる。基準値段が合った銘柄は、値幅の上限・下限も全部合う。"""
    raw = FIX / day if day == "2026-12-07" else FIX / "backtest_days" / day
    inv = discover(raw, ROOT / "config" / "sources.toml", require_ready=False)
    t, ctx = load_all(inv, day, config_dir=ROOT / "config", layout_dir=ROOT / "config" / "layouts",
                      only=["limit_master", "quote_today"])
    q, jax = t["quote_today"], t["limit_master"]
    hits = _hits([(*EXPANDED[day], 2)], ctx.trade_date) if day in EXPANDED else None
    m = limit_calc.compute(q, hits, trade_date=ctx.trade_date, last_quote=limit_calc._last_quote(ctx, q))
    x = jax.merge(m, on="code", suffixes=("", "_c"))
    x = x[x["code"].isin(q.dropna(subset=["close"])["code"])]
    assert len(x) > 4000
    same = x["base_px"].sub(x["base_px_c"]).abs() < 0.01
    assert (~same).sum() <= BASE_DIFF.get(day, 14)
    x = x[same & (x["code"] != "318A")]
    assert (x["max_px"].sub(x["max_px_c"]).abs() > 0.01).sum() == 0
    # 下限は JAX が 0.1 円、東証が 1 円（基準値段 30 円以下の銘柄だけ。100 円未満は予想の対象外）
    low = x[x["min_px"].sub(x["min_px_c"]).abs() > 0.01]
    assert (low["base_px"] <= 30).all() and (low["min_px_c"] == 1).all()


def _q(*rows):
    return pd.DataFrame(rows, columns=["code", "prev_close", "close"]).assign(name="x")


def test_expansion_is_four_times_on_one_side():
    nan = float("nan")
    q = _q(("7600", 452, 372), ("2216", 1150, 1450), ("3628", 1011, 1311), ("9001", 500, nan), ("9002", 500, nan))
    m = limit_calc.compute(q, _hits([("7600", "down", 2), ("2216", "up", 1), ("3628", "", 2), ("9001", "up", 1)],
                                    "2026-12-11"), trade_date="2026-12-11").set_index("code")
    assert tuple(m.loc["7600", ["base_px", "max_px", "min_px"]]) == (372, 452, 52)       # 東証のお知らせ 11/06
    assert tuple(m.loc["2216", ["base_px", "max_px", "min_px"]]) == (1450, 1750, 1150)   # 1日目は拡大されない（JAX 12/11 夜）
    assert tuple(m.loc["3628", ["base_px", "max_px", "min_px"]]) == (1311, 2511, 1011)   # 東証のお知らせ 12/02
    assert m.loc["9001", "base_px"] == 600                       # 約定なしのストップ高気配 → 当日のストップ高値段
    assert m.loc["9002", "base_px"] == 500                       # 約定なし → 前日の終値


def test_old_day_in_hits_is_ignored():
    m = limit_calc.compute(_q(("7600", 452, 372)), _hits([("7600", "down", 2)], "2026-12-10"), trade_date="2026-12-11")
    assert m["min_px"][0] == 292


def _no_jax(raw):
    _drop(raw, "jax_*.csv")


def _predict(raw, tmp_path, **kw):
    return api.run_predict("2026-12-08", raw_dir=raw, out_root=tmp_path / "out", now=NOW,
                           history_dir=tmp_path / "hist", **kw)


def _set(raw, tmp_path):
    fs = build("2026-12-08", raw, history_dir=tmp_path / "h", save_history=False)
    return fs, fs.table.set_index("code")


def test_predicts_without_any_jax_file(synth_raw, tmp_path):
    full = _predict(synth_raw, tmp_path / "a")
    _no_jax(synth_raw)
    cal = Calendar.load(ROOT / "config" / "holidays.csv")
    r = assess(synth_raw, T, ROOT, cal=cal)
    assert r.can_predict and r.level == 3
    res = _predict(synth_raw, tmp_path / "b")
    assert res.context.error is None and res.exit_code == full.exit_code
    for k in ("stop_high", "stop_low"):
        assert [(x["code"], x["base"]) for x in res.payload[k]] == [(x["code"], x["base"]) for x in full.payload[k]]
    dq = res.payload["data_quality"]
    assert {"limit_master", "short_sale_jax_night"} <= set(dq["substituted"]) and dq["confidence"] < 1
    how = next(i["how"] for i in dq["items"] if i["logical"] == "limit_master")
    assert "東証の値幅表で計算した" in how
    rec = (tmp_path / "b" / "out" / "substitute" / "代用の記録.csv").read_text(encoding="utf-8-sig")
    assert "東証の値幅表で計算した" in rec


def test_features_are_the_same_as_with_jax(synth_raw, tmp_path):
    _, a = _set(synth_raw, tmp_path)
    _drop(synth_raw, "jax_全銘柄_デイ*.csv")
    _, b = _set(synth_raw, tmp_path)
    cols = ["base_px", "stop_high", "stop_low", "r_up", "r_down", "in_universe"]
    pd.testing.assert_frame_equal(a[cols], b[cols])
    assert set(b["limit_source"]) == {"table"}


def test_second_day_and_split(synth_raw, tmp_path):
    _no_jax(synth_raw)
    (synth_raw / "jpx_制限値幅_該当銘柄.csv").write_text(
        "日付(date),銘柄コード(code),ストップ情報種別(type of closing price),"
        "ストップ配分連続日(consecutive business date)\n2026/12/07,7008,1,2\n2026/12/07,7001,1,1\n", encoding="cp932")
    with pd.ExcelWriter(synth_raw / "jpx_権利落_価格調整.xlsx") as w:
        pd.DataFrame({"権利落日（普通取引）": ["2026-12-08"] * 3 + ["2026-12-09"], "銘柄コード": ["70020", "70090", "13050", "13060"],
                      "備考": ["分割", "配当", "臨時総会", "分割"]}).to_excel(w, sheet_name="20261207", index=False)
    settle(synth_raw)
    fs, t = _set(synth_raw, tmp_path)
    assert (t.loc["7008", "stop_high"], t.loc["7008", "stop_low"]) == (519 + 400, 519 - 100)
    assert t.loc["7001", "stop_high"] == 2190 + 500
    assert t.loc["7002", "exclude_reason"] == "基準値段なし" and pd.isna(t.loc["7002", "stop_high"])
    assert t.loc[["7009", "1305", "1306"], "base_px"].notna().all()
    assert any("7002 権利落ち（分割）" in w for w in fs.warnings)


def test_pts_outside_the_range_is_dropped(synth_raw, tmp_path):
    """権利落ちの一覧が無くても、夜間PTSが計算した値幅の外なら（分割など）、まちがったストップ安予想にしない。"""
    _no_jax(synth_raw)
    p = next(synth_raw.glob("*FSA四本値_夜.csv"))
    d = pd.read_csv(p, encoding="cp932", dtype={"銘柄コード": str})
    d.loc[d["銘柄コード"] == "7009", ["終値", "VWAP", "売買代金"]] = [242, 242, 50_000_000]
    d.to_csv(p, index=False, encoding="cp932")
    settle(synth_raw)
    _, t = _set(synth_raw, tmp_path)
    assert not t.loc["7009", "in_universe"] and t.loc["7009", "r_down"] == 0


def test_undated_quote_of_another_day_stops(synth_raw, tmp_path):
    """値幅表が無いと日付を確かめられない4本値は、夜間PTSと離れていたら使わない（E01）。"""
    _no_jax(synth_raw)
    _drop(synth_raw, "抽出roid君1号_jpxquote_20261208*")          # 答え側の4本値
    p = next(synth_raw.glob("*FSA四本値_夜.csv"))
    d = pd.read_csv(p, encoding="cp932", dtype={"銘柄コード": str})
    d[["終値", "VWAP"]] *= 1.03
    d.to_csv(p, index=False, encoding="cp932")
    settle(synth_raw)
    res = _predict(synth_raw, tmp_path, write=False)
    assert res.exit_code == 2 and "別の日" in res.context.error["message"]


def test_setting_off_stops_as_before(synth_raw, tmp_path, monkeypatch):
    monkeypatch.setattr(limit_calc, "enabled", lambda root: False)
    _no_jax(synth_raw)
    res = _predict(synth_raw, tmp_path, write=False)
    assert res.exit_code == 1 and "limit_master" in res.context.error["message"]


def test_jpx_short_sale_is_still_required(synth_raw, tmp_path):
    _no_jax(synth_raw)
    _drop(synth_raw, "jpx_空売り規制*")
    assert _predict(synth_raw, tmp_path, write=False).exit_code == 1
