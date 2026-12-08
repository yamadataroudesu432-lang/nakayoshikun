"""12/07 の実データ（抽出roid君1号の 2026-12-07 フォルダ）で入力側を確かめる。

このフォルダは 12/07 21:56 ごろの取得で、中身は「12/04 の相場（予想に使う日）」が中心。
ただし日中PTS（pts_Japannext_2026-12-07_FSA四本値_昼.csv）は 12/07 のもので、
12/07 を予想する入力としては日付が合わない（E10）。そのため build はここで止まるのが正しい。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from stoppred.contracts import DateGateError
from stoppred.core.discover import discover
from stoppred.core.price_limit import stop_prices
from stoppred.features import build, load_labels
from stoppred.loaders import LOAD_ORDER, load_all

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "tests" / "fixtures" / "2026-12-07"

pytestmark = pytest.mark.skipif(not (RAW / "jax_JAX_全銘柄_デイ.csv").exists(),
                                reason="12/07 の実データが未配置")


@pytest.fixture(scope="module")
def loaded():
    inv = discover(RAW, ROOT / "config" / "sources.toml")
    assert inv.missing_required() == []
    only = [k for k in LOAD_ORDER if k not in ("pts_day", "short_sale_jpx")]   # どちらも 12/07 分しか無い（E10）
    return load_all(inv, "2026-12-07", config_dir=ROOT / "config",
                    layout_dir=ROOT / "config" / "layouts", only=only)


def test_build_stops_on_day_pts_of_wrong_date(tmp_path):
    with pytest.raises(DateGateError, match="pts_day"):
        build("2026-12-07", RAW, root=ROOT, history_dir=tmp_path)


def test_short_sale_jpx_sheet_of_other_day_is_not_read():
    """空売り（JPX xls）のシートは 1207 だけ。相場日 12/04 のシート 1204 が無いので読まずに止める（答えの日の混入を防ぐ）。"""
    inv = discover(RAW, ROOT / "config" / "sources.toml")
    with pytest.raises(DateGateError, match="1204"):
        load_all(inv, "2026-12-07", config_dir=ROOT / "config", layout_dir=ROOT / "config" / "layouts",
                 only=["limit_master", "short_sale_jpx"])


def test_quote_from_daily_report_matches_master(loaded):
    t, ctx = loaded
    gates = {g["name"]: g for g in ctx.gates}
    assert gates["fallback:quote_today"]["status"] == "warn"
    assert "→ input" in gates["date_gate:quote"]["detail"]
    q = t["quote_today"].merge(t["limit_master"][["code", "base_px"]], on="code")
    traded = q.dropna(subset=["close"])
    assert len(traded) > 4000
    # 終値と翌日の基準値段が違うのは 15 件。14 件は ETF（海外指数連動などで基準値段の決め方が別）、
    # 1 件（9327）は最終気配（ウ192）が基準値段になったもの。どちらも東証の規則どおり。
    # ストップ値段はマスターの base_px から出すので、予想には影響しない。
    diff = traded.loc[traded["close"] != traded["base_px"], "code"]
    assert len(diff) <= 15 and (1 - len(diff) / len(traded)) > 0.995


def test_stop_high_list_of_1204(loaded):
    q = loaded[0]["quote_today"].dropna(subset=["close", "prev_close"])
    hi = [stop_prices(p)[0] for p in q["prev_close"]]
    closed = sorted(q.loc[[c == h for c, h in zip(q["close"], hi)], "code"])
    touched = sorted(q.loc[[x >= h and c < h for x, c, h in zip(q["high"], q["close"], hi)], "code"])
    assert closed == ["3747", "3858", "4260", "4288", "4371", "4395", "4498"]
    assert touched == ["3042", "338A", "3909", "4069"]


def test_other_tables_load(loaded):
    t, ctx = loaded
    assert len(t["pts_night"]) > 1000
    assert len(t["short_sale"]) > 0 and len(t["jpx_events"]) > 0 and len(t["margin"]) > 0
    assert not any("レイアウト不一致" in w for w in ctx.warnings)
    assert len(t["disclosure"]) > 0                       # jpxdetail（空の1本は飛ばす）
    g = {x["name"]: x for x in ctx.gates}["date_gate:pts_night"]
    assert g["status"] == "ok"


def test_labels_1207_from_quote_not_daily_report():
    """答え（12/07 の4本値）は 12/07 大引け後の jpxquote から。日報は 12/04（予想側）なので使わない。"""
    lab = load_labels("2026-12-07", RAW, root=ROOT)
    assert len(lab) >= 20 and (lab["trade_date"] == "2026-12-07").all()
    row = lab.set_index("code").loc["4371"]
    assert row["prev_close"] == 1510 and row["close"] == 1610   # 前日終値＝12/04 終値（S高引け）


def test_space_1207_20_of_20_through_loader():
    """B の test_judge と同じ判定を、A のローダー（load_labels）経由の4本値で行う。"""
    import pandas as pd
    from stoppred.strategies.registry import load_strategy
    space = ROOT / "tests" / "fixtures" / "records" / "提供スペース_20261207.csv"
    exp = pd.read_csv(space, dtype={"コード": str}, encoding="utf-8-sig")
    lab = load_labels("2026-12-07", RAW, root=ROOT)
    m = exp.merge(lab, left_on="コード", right_on="code", how="left")
    assert m["prev_close"].notna().all()
    up = m["方向"] == "上昇"
    stops = [stop_prices(float(b))[0 if u else 1] for b, u in zip(m["prev_close"], up)]
    pred = pd.DataFrame({"direction": up.map({True: "up", False: "down"}), "code": m["コード"],
                         "stop": stops})
    got = load_strategy("stop_next_day").label(pred, lab)
    assert (got["mark"].values == exp["的中"].values).sum() == 20


def test_jindex_old_time_format():
    from stoppred.core.io_utils import to_datetime
    assert str(to_datetime("2026-10-21 16:59:30 JST")) == "2026-10-21 16:59:30"
    assert str(to_datetime("202610291554")) == "2026-10-29 15:54:00"


def test_pts_picks_file_of_trade_date(tmp_path):
    """日付違いの Japannext 夜間ファイルが複数あるとき（11/19 フォルダの実例）は相場日のものを使う。"""
    import shutil
    for f in RAW.iterdir():
        if f.is_file():
            shutil.copy2(f, tmp_path / f.name)
    night = tmp_path / "pts_Japannext_2026-12-04_FSA四本値_夜.csv"
    other = tmp_path / "pts_Japannext_2026-12-03_FSA四本値_夜.csv"
    other.write_bytes(night.read_bytes().replace(b"3265.5", b"3265.4"))   # 中身を変えて md5 重複を避ける
    import os
    os.utime(other, (night.stat().st_mtime + 100,) * 2)                   # 最新は 12/03 の方
    inv = discover(tmp_path, ROOT / "config" / "sources.toml")
    assert len(inv.candidates["pts_night"]) == 2
    t, ctx = load_all(inv, "2026-12-07", config_dir=ROOT / "config",
                      layout_dir=ROOT / "config" / "layouts", only=["limit_master", "pts_night"])
    assert any("2026-12-04_FSA四本値_夜.csv を使う" in w for w in ctx.warnings)
    assert len(t["pts_night"]) > 1000


def test_b_points_labels_without_master(tmp_path):
    """B の指摘3点: ①マスター無しでも load_labels が4本値を返す ②「取得なし」だけの 160554 は飛ばす
    ③ 161649 の ETF（1305・1306、市場区分が空）も前日終値付きで読める。"""
    import shutil
    for f in RAW.glob("*jpxquote*.xlsx"):
        shutil.copy2(f, tmp_path / f.name)
    lab = load_labels("2026-12-07", tmp_path, root=ROOT)
    assert len(lab) >= 20
    etf = lab.set_index("code").loc[["1305", "1306"]]
    assert etf["prev_close"].tolist() == [4163.0, 411.2]
