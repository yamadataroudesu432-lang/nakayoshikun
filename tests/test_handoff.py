"""抽出roid君1号との受け渡し（B）: collect、値幅マスターのデイ／ナイト選択、TDnet の適時開示。"""
import os
import shutil
from datetime import datetime

import pandas as pd
import pytest

from conftest import ROOT
from stoppred.core.calendar import Calendar
from stoppred.core.price_limit import stop_prices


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


def test_tdnet_disclosure_is_read_with_date_from_file_name(tmp_path):
    from stoppred.features import build
    from synth import make_raw
    raw = make_raw(tmp_path / "raw" / "2026-12-08")
    pd.DataFrame({
        "時刻": ["15:30", "09:00", "18:00"],
        "コード": ["70020", "70050", "70080"],
        "会社名": ["A社", "B社", "C社"],
        "表題": ["業績予想の上方修正に関するお知らせ", "業績予想の上方修正に関するお知らせ",
               "業績予想の下方修正に関するお知らせ"],
    }).to_csv(raw / "tdnet_20261207.csv", index=False, encoding="utf-8-sig")
    fs = build("2026-12-08", raw, history_dir=tmp_path / "hist")
    t = fs.table.set_index("code")
    assert bool(t.loc["7002", "material_good"])          # 前営業日 15:30 → 窓の中
    assert not bool(t.loc["7005", "material_good"])      # 9:00 は窓（15:00〜翌8:00）の外
    assert bool(t.loc["7008", "material_bad"])
    assert not fs.meta["material_incomplete"]            # TDnet が前営業日分そろえば「不完全」にしない
    assert any("TDnet" in g["detail"] for g in _gate(fs, "material_coverage"))
    assert _gate(fs, "tdnet")[0]["status"] == "ok"


# ---------------- collect ----------------

def _touch(p, when: datetime):
    ts = when.timestamp()
    os.utime(p, (ts, ts))


def _extractor_output(tmp_path):
    """抽出roid君1号の output/ を模す: 12/07 大引け後の取得（0時をまたぐ）と 12/08 朝の取り直し。"""
    from synth import make_raw
    src_files = make_raw(tmp_path / "synth", ready=False)
    out = tmp_path / "output"
    eve = out / "raw" / "2026-12-07"
    mid = morn = out / "raw" / "2026-12-08"          # 0時をまたいだ残りと朝の取り直しは同じフォルダ
    for d in (eve, mid):
        d.mkdir(parents=True, exist_ok=True)
    for i, p in enumerate(sorted(src_files.iterdir())):
        if p.name.startswith("抽出roid君1号_jpxquote_"):
            q = out / p.name.replace("_20261207_", "_20261207_17300")       # → _20261207_173000 など
            shutil.copy2(p, q)
            continue
        if p.name.startswith("pts_") and "夜" in p.name:
            continue                                                   # 夜間PTSは朝の取り直しで来る
        d, when = (eve, datetime(2026, 12, 7, 23, 50)) if i % 2 else (mid, datetime(2026, 12, 8, 0, 10))
        shutil.copy2(p, d / p.name)
        _touch(d / p.name, when)
    night = next(src_files.glob("pts_*夜*.csv"))
    shutil.copy2(night, morn / night.name)
    _touch(morn / night.name, datetime(2026, 12, 8, 6, 5))
    # 同じ名前が夕方と朝の両方にある → 朝の方を使う
    trig = "jax_空売り規制トリガー抵触_ナイト.csv"
    (eve / trig).write_text("old", encoding="utf-8")
    _touch(eve / trig, datetime(2026, 12, 7, 23, 0))
    shutil.copy2(src_files / trig, morn / trig)
    _touch(morn / trig, datetime(2026, 12, 8, 6, 1))
    # 時間外（予想する日の大引け後）は集めない
    late = morn / "jpx_注意喚起情報.csv"
    late.write_text("コード\n1301\n", encoding="utf-8")
    _touch(late, datetime(2026, 12, 8, 16, 0))
    return out, src_files


def _collect(out, dest, **kw):
    from stoppred.tools.collect import collect
    return collect(out, "2026-12-08", dest_root=dest, sources_path=ROOT / "config" / "sources.toml",
                   calendar=Calendar.load(ROOT / "config" / "holidays.csv"), **kw)


def test_collect_gathers_two_runs_and_places_ready(tmp_path):
    out, src_files = _extractor_output(tmp_path)
    res = _collect(out, tmp_path / "data" / "raw")
    dest = tmp_path / "data" / "raw" / "2026-12-08"
    assert res.ready and res.exit_code == 0 and (dest / "_READY").exists()
    names = {p.name for p in dest.iterdir()}
    assert any(n.startswith("抽出roid君1号_jpxquote_20261207_1730") for n in names)
    assert any("FSA四本値_夜" in n for n in names)
    assert "jpx_注意喚起情報.csv" not in names
    trig = dest / "jax_空売り規制トリガー抵触_ナイト.csv"
    assert trig.read_bytes() == (src_files / trig.name).read_bytes()      # 朝の方
    # そのまま予想の入力として読める
    from stoppred.features import build
    fs = build("2026-12-08", dest, history_dir=tmp_path / "hist")
    assert len(fs.table) > 0


def test_collect_without_required_does_not_place_ready(tmp_path):
    out, _ = _extractor_output(tmp_path)
    for p in (out / "raw").rglob("pts_*夜*.csv"):
        p.unlink()
    res = _collect(out, tmp_path / "data" / "raw")
    assert not res.ready and res.exit_code == 1 and "pts_night" in res.missing
    assert not (tmp_path / "data" / "raw" / "2026-12-08" / "_READY").exists()


def test_collect_judge_adds_only_result_quote(tmp_path):
    out, src_files = _extractor_output(tmp_path)
    q = next(src_files.glob("抽出roid君1号_jpxquote_*.xlsx"))
    shutil.copy2(q, out / "抽出roid君1号_jpxquote_20261208_172000.xlsx")
    res = _collect(out, tmp_path / "data" / "raw", judge=True)
    assert res.exit_code == 0
    assert [p.name for p in res.copied] == ["抽出roid君1号_jpxquote_20261208_172000.xlsx"]


def test_collect_refuses_holiday(tmp_path):
    from stoppred.contracts import HolidayError
    from stoppred.tools.collect import collect
    with pytest.raises(HolidayError):
        collect(tmp_path, "2026-12-06", dest_root=tmp_path / "d", sources_path=ROOT / "config" / "sources.toml",
                calendar=Calendar.load(ROOT / "config" / "holidays.csv"))


@pytest.mark.skipif(os.name == "nt", reason="bash のスクリプト")
def test_daily_scripts_collect_from_extractor_output(tmp_path):
    import subprocess
    import sys
    out, _ = _extractor_output(tmp_path)
    root = tmp_path / "repo"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures",
                                                              "__pycache__", "*.egg-info"))
    env = {**os.environ, "WAIT_MIN": "0", "PYTHONPATH": str(root), "PYTHON": sys.executable,
           "EXTRACTOR_OUTPUT": str(out), "STRATEGIES": "stop_next_day"}
    p = subprocess.run(["bash", str(root / "scripts" / "daily_predict.sh"), "2026-12-08"], env=env)
    assert (root / "data" / "raw" / "2026-12-08" / "_READY").exists()
    assert p.returncode == 4                                   # 合成データは条件該当が10未満
    # 答え合わせ: 当日大引け後の jpxquote（答え側）が output/ に出たあとで呼ぶ
    from synth import make_raw
    res_dir = make_raw(tmp_path / "synth_res", ready=False, with_result_quote=True)
    for i, r in enumerate(sorted(res_dir.glob("抽出roid君1号_jpxquote_20261208_*.xlsx"))):
        shutil.copy2(r, out / f"抽出roid君1号_jpxquote_20261208_17200{i}.xlsx")
    j = subprocess.run(["bash", str(root / "scripts" / "daily_judge.sh"), "2026-12-08"], env=env)
    assert j.returncode == 0
    assert (root / "out" / "2026-12-08" / "stop_next_day" / "_JUDGED").exists()
    log = (root / "out" / "daily.log").read_text(encoding="utf-8")
    assert "_READY を置いた" in log and "答え合わせ用" in log
