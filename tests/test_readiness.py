"""データの集まり具合・信用度（core/readiness.py）と、足りなくても代用して予想する（predict --allow-missing）。"""
import json
import os
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import api
from stoppred.__main__ import main
from stoppred.core.calendar import Calendar
from stoppred.core.discover import load_sources
from stoppred.core.readiness import LEVEL_TEXT, assess, level_of, load_info, score

NOW = datetime(2026, 12, 7, 17, 10, tzinfo=timezone.utc)      # 2026-12-08 02:10 JST
T = date(2026, 12, 8)


def _cal():
    return Calendar.load(ROOT / "config" / "holidays.csv")


def _drop(raw: Path, *globs: str) -> None:
    for g in globs:
        for p in raw.glob(g):
            p.unlink()


def _predict(raw: Path, tmp_path: Path, **kw):
    return api.run_predict("2026-12-08", raw_dir=raw, out_root=tmp_path / "out", now=NOW,
                           history_dir=tmp_path / "hist", **kw)


# ---------------------------------------------------------------------------
# source_info.toml
# ---------------------------------------------------------------------------
def test_source_info_covers_every_input():
    info = load_info(ROOT)
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    for k, s in sources.items():
        assert k in info, f"config/source_info.toml に [{k}] が無い"
        i = info[k]
        for key in ("label", "site", "url", "file", "when", "substitute"):
            assert str(i.get(key, "")).strip(), f"[{k}] {key} が空"
        assert str(i["url"]).startswith("https://"), k
        assert float(i.get("weight", 0)) >= 0
        assert 0.0 <= float(i.get("keep", 1.0)) <= 1.0
        assert 0.0 <= float(i.get("keep_fallback", 1.0)) <= 1.0
    # 必須はどれも数える（重み > 0）。代わりの元（labels_daily・JAX ナイト）は数えない
    for k, s in sources.items():
        if s.required and k not in ("limit_master_night",):
            assert float(info[k]["weight"]) > 0, k
    assert float(info["labels_daily"]["weight"]) == 0
    assert info["measured"]["days"], "keep を測った日が書いていない"


def test_score_and_levels():
    info = {"a": {"weight": 3, "keep": 0.5}, "b": {"weight": 1, "keep": 0.8, "keep_fallback": 0.9},
            "c": {"weight": 0}}
    req = {"a": True, "b": False, "c": True}
    full = score({"a": "ok", "b": "ok", "c": "missing"}, req, info, True)      # c は数えない
    assert (full["level"], full["coverage"], full["confidence"]) == (5, 1.0, 1.0)
    rec = score({"a": "ok", "b": "missing", "c": "ok"}, req, info, True)
    assert rec["level"] == 4 and rec["coverage"] == 0.75 and rec["confidence"] == 0.8
    fb = score({"a": "ok", "b": "fallback", "c": "ok"}, req, info, True)
    assert fb["confidence"] == 0.9 and fb["level"] == 4
    sub = score({"a": "missing", "b": "ok", "c": "ok"}, req, info, True)
    assert sub["level"] == 2 and sub["confidence"] == 0.5 and sub["level_text"] == LEVEL_TEXT[2]
    none = score({"a": "missing", "b": "ok"}, req, info, False)
    assert none["level"] == 0 and none["confidence"] == 0.0
    assert [level_of(False, False, c, True) for c in (0.7, 0.69, 0.4, 0.39)] == [3, 2, 2, 1]


# ---------------------------------------------------------------------------
# 予想を流す前の見積もり
# ---------------------------------------------------------------------------
def test_assess_full_synthetic(synth_raw):
    r = assess(synth_raw, T, ROOT, cal=_cal())
    assert r.exists and r.ready and r.can_predict and r.can_substitute
    st = {x.logical: x.status for x in r.rows}
    assert st["quote_today"] == st["limit_master"] == st["pts_night"] == "ok"
    assert r.level >= 4 and r.confidence > 0.9
    assert r.trade_date == date(2026, 12, 7)


def test_assess_missing_and_wrong_day(synth_raw):
    _drop(synth_raw, "*FSA四本値_夜.csv")
    (synth_raw / "pts_Japannext_2026-12-03_FSA四本値_昼.csv").write_bytes(b"x")
    _drop(synth_raw, "pts_Japannext_20261207_FSA四本値_昼.csv")
    r = assess(synth_raw, T, ROOT, cal=_cal())
    rows = {x.logical: x for x in r.rows}
    assert rows["pts_night"].status == "missing" and rows["pts_night"].mark == "✗"
    assert rows["pts_day"].status == "wrongday" and "12/07" in rows["pts_day"].note
    assert not r.can_predict and r.can_substitute and not r.ready
    assert "書き込み中" in r.note
    info = load_info(ROOT)
    assert r.confidence == pytest.approx(info["pts_night"]["keep"] * info["pts_day"]["keep"], abs=0.02)
    assert 1 <= r.level <= 3
    assert r.missing and all(x.status != "ok" for x in r.missing)


def test_assess_no_folder(tmp_path):
    r = assess(tmp_path / "nope", T, ROOT, cal=_cal())
    assert not r.exists and r.level == 0 and not r.can_substitute
    assert "まだ無い" in r.summary()


# ---------------------------------------------------------------------------
# 代用して予想する
# ---------------------------------------------------------------------------
def test_allow_missing_predicts_without_night_pts(synth_raw, tmp_path):
    _drop(synth_raw, "*FSA四本値_夜.csv")
    stopped = _predict(synth_raw, tmp_path, write=False)           # 今までどおりなら止まる
    assert stopped.exit_code not in (0, 3, 4)
    res = _predict(synth_raw, tmp_path, allow_missing=True)
    assert res.exit_code in (0, 4)
    d = tmp_path / "out" / "2026-12-08" / "stop_next_day"
    assert (d / "_DONE").exists()
    pj = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    dq = pj["data_quality"]
    assert "pts_night" in dq["substituted"]
    assert dq["level"] in (1, 2, 3) and dq["confidence"] < 1.0
    item = next(i for i in dq["items"] if i["logical"] == "pts_night")
    assert item["status"] == "substituted" and item["url"].startswith("https://www.japannext.co.jp/")
    assert item["how"] and item["file"]
    log = (d / "run.log").read_text(encoding="utf-8")
    assert "代用" in log and "データ: レベル" in log
    st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    assert st.get("data_quality", {}).get("level") == dq["level"]


def test_unreadable_recommended_file_is_reported_after_predict(synth_raw, tmp_path):
    """予想の前の見積もりはファイルの有無だけを見るので「あり」。読んでみて使えなかった推奨データは
    data_quality に dropped とわけ（reason）で残り、画面（level_view）は「足りない」側に数える。"""
    from synth import settle
    from stoppred.gui.state import level_view
    (synth_raw / "jpx_注意喚起情報.csv").write_text("foo,bar\n1,2\n", encoding="utf-8")   # 見出しの読めない表
    settle(synth_raw)
    r = assess(synth_raw, T, ROOT, cal=_cal())
    assert next(x for x in r.rows if x.logical == "alert").status == "ok"        # 見積もりでは「あり」
    res = _predict(synth_raw, tmp_path, write=False)
    dq = res.payload["data_quality"]
    item = next(i for i in dq["items"] if i["logical"] == "alert")
    assert item["status"] == "dropped" and "読めない" in item["reason"]
    assert "alert" in dq["dropped"] and "alert" not in dq["substituted"]
    assert dq["confidence"] <= r.confidence
    v = level_view(r, {"data_quality": dq}, pred_mtime=1e12, raw_latest=0.0)
    assert v["actual"] and "alert" in v["unused"] and "alert" not in v["subs"]
    assert v["unused"]["alert"] == item["reason"] and v["estimate"] == r.confidence


def test_allow_missing_builds_quote_from_masters(synth_raw, tmp_path):
    _drop(synth_raw, "抽出roid君1号_jpxquote_20261207_*.xlsx")
    res = _predict(synth_raw, tmp_path, allow_missing=True, write=False)
    dq = res.payload["data_quality"]
    assert "quote_today" in dq["substituted"]
    assert res.payload["stop_high"] or res.payload["stop_low"]
    assert any("代用" in w for w in res.payload["warnings"])


def test_allow_missing_computes_limits_without_master(synth_raw, tmp_path):
    _drop(synth_raw, "jax_全銘柄_デイ*.csv")
    res = _predict(synth_raw, tmp_path, allow_missing=True, write=False)
    assert "limit_master" in res.payload["data_quality"]["substituted"]
    assert res.payload["stop_high"]
    assert any("値幅表で計算" in w for w in res.payload["warnings"])


def test_allow_missing_without_ready(synth_raw, tmp_path):
    os.utime(next(synth_raw.glob("*.csv")))                  # いま書いたばかり
    res = _predict(synth_raw, tmp_path, allow_missing=True, write=False)
    assert res.payload["data_quality"]["ready"] is False
    assert any("集め終わったか" in w for w in res.payload["warnings"])


def test_full_data_quality_is_level_4_or_5(synth_raw, tmp_path):
    res = _predict(synth_raw, tmp_path, write=False)
    dq = res.payload["data_quality"]
    assert dq["substituted"] == [] and dq["level"] >= 4


def test_cli_strict_and_allow_missing_are_exclusive(capsys):
    with pytest.raises(SystemExit) as e:
        main(["predict", "--date", "2026-12-08", "--strict", "--allow-missing"])
    assert e.value.code == 2


def test_cli_readiness(synth_raw, capsys):
    code = main(["readiness", "--date", "2026-12-08", "--raw", str(synth_raw)])
    out = capsys.readouterr().out
    assert code == 0 and "レベル" in out and "信用度" in out
    _drop(synth_raw, "*FSA四本値_夜.csv")
    code = main(["readiness", "--date", "2026-12-08", "--raw", str(synth_raw), "--json"])
    d = json.loads(capsys.readouterr().out)
    assert code == 4 and d["can_substitute"] and not d["can_predict"]
    night = next(i for i in d["inputs"] if i["logical"] == "pts_night")
    assert night["status"] == "missing" and night["site"] and night["url"] and night["file"]


# ---------------------------------------------------------------------------
# keep を測って書く道具
# ---------------------------------------------------------------------------
def test_measure_write_keep(tmp_path):
    from stoppred.tools.measure_confidence import Result, write_keep
    p = tmp_path / "source_info.toml"
    p.write_text((ROOT / "config" / "source_info.toml").read_text(encoding="utf-8"), encoding="utf-8")
    write_keep(p, {"pts_night": Result("pts_night", overlaps=[0.5, 0.3]),
                   "quote_today@fallback": Result("quote_today@fallback", overlaps=[0.9]),
                   "halt": Result("halt")},                          # 測れなかったものは書かない
               ["2026-12-01", "2026-12-02"], "テストの計測")
    d = tomllib.loads(p.read_text(encoding="utf-8"))
    assert d["pts_night"]["keep"] == 0.4
    assert d["quote_today"]["keep_fallback"] == 0.9
    assert d["quote_today"]["keep"] == load_info(ROOT)["quote_today"]["keep"]
    assert d["halt"]["keep"] == load_info(ROOT)["halt"]["keep"]
    assert d["measured"]["days"] == ["2026-12-01", "2026-12-02"] and d["measured"]["note"] == "テストの計測"
