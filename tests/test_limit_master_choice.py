"""値幅マスターのデイ／ナイト選択（jpxquote の終値と基準値段の一致率で翌日用を選ぶ）。"""
import json

import pandas as pd
import pytest

from conftest import ROOT
from stoppred.core.price_limit import stop_prices
from synth import settle


def _wrong_master(path):
    """当日用（基準値段＝前日終値）のマスターを模す: 基準値段をずらして作り直す。"""
    m = pd.read_csv(path, encoding="utf-8-sig", dtype={"symbol": str})
    m["base_px"] = (m["base_px"] * 0.9).round()
    hi, lo = zip(*[stop_prices(b) for b in m["base_px"]])
    m["max_px"], m["min_px"] = hi, lo
    return m


def _gate(fs, name):
    return [g for g in fs.meta["gates"] if g["name"] == name]


def _raw_with_masters(tmp_path, *, day_ok: bool | None, night_ok: bool | None):
    from synth import make_raw
    raw = make_raw(tmp_path / "raw" / "2026-12-08")
    good = raw / "jax_全銘柄_デイ.csv"
    good_df = pd.read_csv(good, encoding="utf-8-sig", dtype={"symbol": str})
    bad_df = _wrong_master(good)
    good.unlink()
    (raw / "jax_全銘柄_デイ (1).csv").unlink()
    if day_ok is not None:
        (good_df if day_ok else bad_df).to_csv(raw / "jax_JAX_全銘柄_デイ.csv", index=False, encoding="utf-8-sig")
    if night_ok is not None:
        (good_df if night_ok else bad_df).to_csv(raw / "jax_JAX_全銘柄_ナイト.csv", index=False,
                                                 encoding="utf-8-sig")
    settle(raw)
    return raw, good_df


@pytest.mark.parametrize("day_ok,night_ok,want", [
    (False, True, "ナイト"),     # 夜に取った: デイは当日用、ナイトが翌日用
    (True, False, "デイ"),       # 朝に取った: デイが翌日用
    (None, True, "ナイト"),      # ナイトだけ
])
def test_limit_master_picks_next_day_table(tmp_path, day_ok, night_ok, want):
    from stoppred.features import build
    raw, good = _raw_with_masters(tmp_path, day_ok=day_ok, night_ok=night_ok)
    fs = build("2026-12-08", raw, history_dir=tmp_path / "hist")
    g = _gate(fs, "limit_master:choose")
    assert g and g[0]["status"] == "ok" and f"全銘柄_{want}" in g[0]["detail"].split("→")[-1]
    used = [f["name"] for f in fs.meta["files"] if f["logical"] in ("limit_master", "limit_master_night")]
    assert used == [f"jax_JAX_全銘柄_{want}.csv"]
    t = fs.table.set_index("code")
    assert t.loc["7001", "base_px"] == float(good.set_index("symbol").loc["7001", "base_px"])


def test_night_master_is_no_longer_ignored(tmp_path):
    from stoppred.core.discover import discover
    (tmp_path / "jax_JAX_全銘柄_ナイト.csv").write_text("symbol,base_px\n1301,100\n", encoding="utf-8")
    inv = discover(tmp_path, ROOT / "config" / "sources.toml", require_ready=False)
    assert [f.name for f in inv.get("limit_master_night")] == ["jax_JAX_全銘柄_ナイト.csv"]
    assert inv.missing_required().count("limit_master") == 0        # ナイトだけでも必須を満たす


def test_collect_pin_wins_over_match_rate(tmp_path):
    """collect.json で固定したマスターは、一致率に関係なくそのまま使う（collect の判断が優先）。"""
    from stoppred.features import build
    raw, _ = _raw_with_masters(tmp_path, day_ok=True, night_ok=True)
    (raw / "collect.json").write_text(json.dumps({"pins": {"limit_master": "jax_JAX_全銘柄_ナイト.csv"}}),
                                      encoding="utf-8")
    fs = build("2026-12-08", raw, history_dir=tmp_path / "hist")
    used = [f["name"] for f in fs.meta["files"] if f["logical"] in ("limit_master", "limit_master_night")]
    assert used == ["jax_JAX_全銘柄_ナイト.csv"]
    assert not _gate(fs, "limit_master:choose")
