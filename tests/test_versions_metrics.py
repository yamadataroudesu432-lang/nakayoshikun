"""予想の前の版（N-04）・証拠（N-09）・9つの指標（N-08）。合成データだけ。"""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from stoppred import api
from stoppred.core import versions as V
from stoppred.evaluate import metrics as M
from stoppred.evaluate.judge import run_judge

JST = timezone(timedelta(hours=9))
DAY = "2026-12-08"


def at(h, m=0, s=0):
    return datetime(2026, 12, 8, h, m, s, tzinfo=JST)


def predict(raw, tmp, now, **kw):
    return api.run_predict(DAY, raw_dir=raw, out_root=tmp / "out", history_dir=tmp / "hist", now=now, **kw)


def judge(raw, tmp):
    return run_judge(DAY, raw_dir=raw, out_root=tmp / "out", history_dir=tmp / "hist", now=at(19))


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out" / DAY / "stop_next_day"


def test_three_runs_keep_the_two_before(synth_raw, tmp_path, out):
    bodies = []
    for m, n in ((0, 10), (10, 5), (20, 3)):
        predict(synth_raw, tmp_path, at(6, m), n=n)
        bodies.append((out / "predict.json").read_bytes())
    vs = sorted((out / "versions").iterdir())
    assert [v.name for v in vs] == ["001_20261208-060000", "002_20261208-061000"]
    assert [(v / "predict.json").read_bytes() for v in vs] == bodies[:2]
    assert (vs[0] / "_DONE").exists() and (vs[0] / "evidence.json").exists()
    assert (out / "predict.json").read_bytes() == bodies[2] and (out / "_DONE").exists()
    # 版の中身は、証拠の SHA-256 と合う（配信に使った版が、あとから分かる）
    for i, v in enumerate([*vs, out], 1):
        e = load(v / "evidence.json")
        assert e["version"] == i
        assert e["predict"]["sha256"] == hashlib.sha256((v / "predict.json").read_bytes()).hexdigest()


def test_failed_run_leaves_everything(synth_raw, tmp_path, out):
    predict(synth_raw, tmp_path, at(6))
    before = (out / "predict.json").read_bytes()
    assert predict(tmp_path / "無い", tmp_path, at(6, 30)).exit_code == 1
    assert (out / "predict.json").read_bytes() == before and not (out / "versions").exists()


def test_broken_archive_does_not_stop(synth_raw, tmp_path, out, monkeypatch):
    predict(synth_raw, tmp_path, at(6))

    def boom(*a, **k):
        raise OSError("ディスクがいっぱい")
    monkeypatch.setattr(V.shutil, "copy2", boom)
    r = predict(synth_raw, tmp_path, at(6, 30))
    assert r.exit_code in (0, 4) and any("versions/" in w for w in r.context.warnings)


def test_evidence(synth_raw, tmp_path, out):
    r = predict(synth_raw, tmp_path, at(8, 30))
    e = load(out / "evidence.json")
    assert e["timing"] == "事前" and e["deliverable_time"] is True
    assert e["rule_version"] == r.payload["rule_version"] and e["generated_at"] == r.payload["generated_at"]
    names = {x["name"]: x["sha256"] for x in e["inputs"]}
    assert names["jax_全銘柄_デイ.csv"] == V.sha256(synth_raw / "jax_全銘柄_デイ.csv")
    assert all(x["sha256"] for x in e["inputs"])
    assert "evidence" not in r.payload and "metrics" not in r.payload          # predict.json の形は変えない
    # 入力を1つ変えると、その入力だけ SHA-256 が変わる
    p = synth_raw / "pts_Japannext_20261208_FSA四本値_夜.csv"
    st = p.stat()
    p.write_bytes(p.read_bytes() + b"\r\n")
    import os
    os.utime(p, (st.st_atime, st.st_mtime))
    predict(synth_raw, tmp_path, at(8, 31))
    e2 = load(out / "evidence.json")
    changed = {x["name"] for x in e2["inputs"] if x["sha256"] != names[x["name"]]}
    assert changed == {p.name}
    assert e2["deliverable_time"] is False and e2["timing"] == "事前"          # 8:30 を過ぎたら配信に使わない


def test_after_open_is_not_counted(synth_raw, tmp_path, out):
    predict(synth_raw, tmp_path, at(9, 1))
    assert load(out / "evidence.json")["timing"] == "事後"
    j = judge(synth_raw, tmp_path).payload
    assert j["prediction"]["timing"] == "事後" and len(j["stop_high"]) == 10    # 答え合わせそのものは今までどおり出す
    m = j["metrics"]
    assert m["counted"] is False and m["predictions"] == 0 and "9:00" in m["reasons"][0]


def test_judge_uses_last_version_before_open(synth_raw, tmp_path, out):
    predict(synth_raw, tmp_path, at(6), n=4)
    predict(synth_raw, tmp_path, at(9), n=5)
    first = judge(synth_raw, tmp_path).payload
    assert len(first["stop_high"]) == 5 and first["prediction"]["version"] == "current"
    predict(synth_raw, tmp_path, at(10), n=3)                                    # 寄ったあとに出し直す
    again = judge(synth_raw, tmp_path)
    assert again.payload["prediction"]["version"] == "002_20261208-090000"
    assert again.payload["metrics"] == first["metrics"]
    assert again.payload["stop_high"] == first["stop_high"] and again.payload["summary"] == first["summary"]
    assert again.context.factcheck["ok"], again.context.factcheck["problems"]
    from stoppred.factcheck import run_factcheck
    import shutil
    from stoppred.api import ROOT
    root = tmp_path / "root"
    for d in ("config", "strategies"):
        shutil.copytree(ROOT / d, root / d)
    shutil.copytree(tmp_path / "out", root / "out")
    assert run_factcheck(root, DAY, cross=False, write=False)[0] == 0


def test_old_items_do_not_change(synth_raw, tmp_path):
    """今までの項目の名前と値は変えない。新しい項目は別の名前。"""
    predict(synth_raw, tmp_path, at(6))
    j = judge(synth_raw, tmp_path).payload
    for key in ("stop_high", "stop_low"):
        marks = [r["mark"] for r in j[key] if r["mark"] != "－"]
        assert j["summary"][key]["direction_rate"] == round(sum(m in "◎☆〇" for m in marks) / len(marks), 6)


def frame(rows):
    pred = pd.DataFrame([{"direction": d, "code": c, "reference": ref} for d, c, _, _, ref in rows])
    lab = pd.DataFrame([{"direction": d, "code": c, "mark": m, "return": r} for d, c, m, r, _ in rows])
    return pred, lab


def test_nine_metrics_by_hand():
    pred, lab = frame([
        ("up", "1001", "◎", 0.20, False), ("up", "1002", "☆", -0.05, False),     # 届いたが、逆の向きで終わった
        ("up", "1003", "〇", 0.02, False), ("up", "1004", "×", 0.0, False),       # 0% は外れ
        ("up", "1005", "－", None, False),
        ("down", "2001", "◎", -0.15, False), ("down", "2002", "×", 0.01, False),
        ("up", "3001", "◎", 0.30, True)])                                         # 参考は別に数える
    codes = ["1001", "1002", "1003", "1004", "1005", "2001", "2002", "3001", "4001", "4002"]
    uni = pd.DataFrame({"code": codes, "stop_high": 120.0, "stop_low": 80.0})
    px = pd.DataFrame({"code": codes, "high": [120, 120, 105, 100, 100, 100, 101, 120, 120, 100],
                       "low": [100, 95, 99, 99, 99, 80, 99, 100, 100, 80]})
    m = M.compute(pred, lab, timing="事前", universe=uni, prices=px)
    assert m["counted"] and m["predictions"] == 7
    assert m["all"]["judged"] == 6 and m["all"]["unjudged"] == 1
    assert m["all"]["direction_hit_rate"] == round(3 / 6, 6)
    up, dn = m["stop_high"], m["stop_low"]
    assert (up["stop_reach_rate"], up["stop_close_rate"], up["direction_hit_rate"]) == (0.5, 0.25, 0.5)
    assert (dn["stop_reach_rate"], dn["stop_close_rate"], dn["direction_hit_rate"]) == (0.5, 0.5, 0.5)
    assert up["average_return"] == round((0.20 - 0.05 + 0.02 + 0.0) / 4, 6) and dn["average_return"] == -0.07
    assert m["miss"]["stop_high"] == {"reached": 4, "missed": 1, "miss_rate": 0.25, "missed_codes": ["4001"]}
    assert m["miss"]["stop_low"]["missed_codes"] == ["4002"] and m["miss"]["stop_low"]["miss_rate"] == 0.5
    assert m["reference"]["stop_high"]["judged"] == 1 and m["reasons"] == []


def test_null_with_reason_not_zero():
    pred, lab = frame([("up", "1001", "－", None, False)])
    m = M.compute(pred, lab, timing="事前")
    assert m["stop_high"]["direction_hit_rate"] is None and m["stop_high"]["average_return"] is None
    assert any("universe.csv" in r for r in m["reasons"]) and any(r.startswith("上昇: 判定できた") for r in m["reasons"])
    uni = pd.DataFrame({"code": ["1001", "1002"], "stop_high": 1.0, "stop_low": 0.5})
    px = pd.DataFrame({"code": ["1001"], "high": [1.0], "low": [0.9]})
    m = M.compute(pred, lab, timing="事前", universe=uni, prices=px)
    assert "miss_rate" not in m["miss"] and "stop_high" not in m["miss"] and any("50.0%" in r for r in m["reasons"])


def test_hold_patterns_have_no_stop_metrics():
    pred, lab = frame([("up", "1001", "◎", 0.2, False)])
    m = M.compute(pred, lab, timing="事前", horizon_days=5)
    assert "stop_reach_rate" not in m["stop_high"] and m["stop_high"]["direction_hit_rate"] == 1.0
    assert any("何日も持つ" in r for r in m["reasons"])


@pytest.mark.parametrize("text,ok", [("2026-12-08T09:00:00+09:00", True), ("2026-12-08T09:00:01+09:00", False),
                                     ("2026-12-08T00:00:00+00:00", True), ("2026-12-08T08:59:00", True), ("？", None)])
def test_open_time(text, ok):
    assert V.made_by(text, date(2026, 12, 8)) is ok


def test_unknown_time_is_not_counted(synth_raw, tmp_path, out):
    predict(synth_raw, tmp_path, at(6))
    p = out / "predict.json"
    d = load(p)
    del d["generated_at"]
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    m = judge(synth_raw, tmp_path).payload["metrics"]
    assert m["timing"] == "不明" and m["counted"] is False
