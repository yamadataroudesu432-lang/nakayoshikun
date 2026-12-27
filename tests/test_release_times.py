"""☆（一時ストップ）の解除時刻を備考に入れる（stoppred/release_times.py）。通信はしない。"""
import json
import subprocess
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from stoppred import extractor as X
from stoppred import release_times as R
from stoppred.features.news import WIDTH, width

DAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 17, 0)


def bar(t, high, low, close):
    return (t, float(high), float(low), float(close))


# ---- 1分足 → 時刻 ---------------------------------------------------------------
@pytest.mark.parametrize("bars,want", [
    # 張り付いて、次の分に外れる
    ([bar("09:20", 1290, 1250, 1290), bar("09:21", 1300, 1290, 1300), bar("09:22", 1300, 1280, 1285)], ["09:22"]),
    # 触れて同じ分のうちに離れる
    ([bar("10:00", 1300, 1280, 1290), bar("10:01", 1295, 1280, 1280)], ["10:00"]),
    # 外れてまた張り付き、もう一度外れる（同じ分に外れて戻った分も1回）
    ([bar("09:57", 1300, 1290, 1300), bar("09:58", 1300, 1295, 1300), bar("12:30", 1299, 1290, 1290)],
     ["09:58", "12:30"]),
    # 引けの直前まで張り付き → 1分足からは分からない
    ([bar("09:22", 1300, 1280, 1285), bar("15:24", 1300, 1290, 1300)], None),
    # ストップに触れていない（日報と合わない）・1分足が無い
    ([bar("09:22", 1299, 1280, 1285)], None),
    ([], None),
])
def test_releases_up(bars, want):
    assert R.releases(bars, 1300, "up") == want


def test_releases_down_and_rounding():
    bars = [bar("13:05", 110, 100.00000001, 100.00000001), bar("13:06", 101, 100, 101)]
    assert R.releases(bars, 100, "down") == ["13:06"]
    assert R.releases(bars, 100, "up") is None or R.releases(bars, 100, "up")[0] == "13:05"


def test_phrase_and_length():
    assert R.phrase(["09:22"], "up") == "9:22にS高解除"
    assert R.phrase(["09:57", "10:10", "12:30"], "down") == "9:57〜12:30に3回S安解除"
    s = R.with_release("9:57〜12:30に12回S高解除", "好材料: " + "あ" * 40)
    assert s.startswith("9:57〜12:30に12回S高解除・好材料: ") and width(s) <= WIDTH
    assert R.with_release("9:22にS高解除", float("nan")) == "9:22にS高解除"
    assert R.has_release(s) and not R.has_release("好材料: 増配") and not R.has_release(None)


def test_image_does_not_say_unknown_when_known():
    from stoppred.imaging import spec_remark
    assert spec_remark({"mark": "☆", "material": "9:22にS高解除・好材料: 増配"}) == "9:22にS高解除・好材料: 増配"


# ---- 抽出ロイド君に取らせる -------------------------------------------------------
def _yahoo(bars):
    ts = [int(datetime(2026, 12, 24, int(t[:2]), int(t[3:]), tzinfo=R.JST).timestamp()) for t, *_ in bars]
    return json.dumps({"chart": {"result": [{"meta": {"dataGranularity": "1m"}, "timestamp": ts, "indicators": {
        "quote": [{"high": [b[1] for b in bars], "low": [b[2] for b in bars], "close": [b[3] for b in bars]}]}}]}})


@pytest.fixture
def world(tmp_path):
    root, app = tmp_path / "n", tmp_path / "droid"
    (root / "config").mkdir(parents=True)
    raw = root / "data" / "raw" / "2026-12-24"
    raw.mkdir(parents=True)
    (app / "output" / "manifest").mkdir(parents=True)
    (app / "cli.py").write_text("", encoding="utf-8")
    (root / "config" / "collect.toml").write_text(f'extractor_out = "{(app / "output").as_posix()}"\n', encoding="utf-8")
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        files = []
        for c in cmd[cmd.index("--tickers") + 1].split(","):
            if c == "9999":
                continue
            p = app / "output" / f"{c}.json"
            p.write_text(_yahoo([bar("09:21", 1300, 1290, 1300), bar("09:22", 1300, 1280, 1285)]), encoding="utf-8")
            files.append({"path": p.name, "sheet": f"Yahoo1分足_2026-12-24_{c}"})
        (app / "output" / "manifest" / "m.json").write_text(json.dumps({"files": files}), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout='log\n{"manifest": "manifest/m.json", "note": ""}\n')
    return SimpleNamespace(root=root, app=app, raw=raw, calls=calls, runner=runner)


def _tables(*codes, mark="☆"):
    pred = pd.DataFrame({"direction": "up", "code": codes, "stop": 1300.0, "material": "好材料: 増配"})
    return pred, pd.DataFrame({"direction": "up", "code": codes, "mark": mark})


def _add(w, pred, lab, **kw):
    warnings = []
    kw = {"can_fetch": True, "now": NOW, "runner": w.runner, **kw}
    return R.add_release_times(pred, lab, DAY, w.raw, root=w.root, warnings=warnings, **kw), warnings


def test_fetches_only_the_star_codes_once(world):
    pred, lab = _tables("1111", "2222")
    lab.loc[1, "mark"] = "〇"
    got, warn = _add(world, pred, lab)
    assert list(got["material"]) == ["9:22にS高解除・好材料: 増配", "好材料: 増配"] and not warn
    assert list(pred["material"]) == ["好材料: 増配"] * 2 and list(got.columns) == list(pred.columns)
    assert len(world.calls) == 1 and world.calls[0][world.calls[0].index("--tickers") + 1] == "1111"
    again, _ = _add(world, pred, lab)                         # 2回目は取り直さない
    assert len(world.calls) == 1 and again["material"][0].startswith("9:22")


def test_nothing_happens_without_stars_or_when_off(world):
    pred, lab = _tables("1111", mark="◎")
    assert _add(world, pred, lab)[0] is pred
    X.save_settings(world.root, release_times=False)
    pred, lab = _tables("1111")
    assert _add(world, pred, lab)[0] is pred
    assert not world.calls


@pytest.mark.parametrize("now,word", [(datetime(2026, 12, 24, 15, 40), "16:00 より前"),
                                      (datetime(2027, 2, 1, 17, 0), "過ぎた")])
def test_no_fetch_outside_the_window(world, now, word):
    got, warn = _add(world, *_tables("1111"), now=now)
    assert not world.calls and got["material"][0] == "好材料: 増配" and word in warn[0]


def _raise(e):
    def f(*a, **k):
        raise e
    return f


@pytest.mark.parametrize("runner,word", [
    (_raise(subprocess.TimeoutExpired("x", 1)), "時間内"), (_raise(OSError("x")), "動かせなかった"),
    (lambda *a, **k: SimpleNamespace(returncode=2, stdout=""), "版が古く"),
    (lambda *a, **k: SimpleNamespace(returncode=1, stdout="こわれた"), "読めない"),
    (lambda *a, **k: SimpleNamespace(returncode=3, stdout='{"manifest": null, "note": "取得中です"}'), "取得中です"),
])
def test_failure_never_stops_the_judge(world, runner, word):
    got, warn = _add(world, *_tables("1111"), runner=runner)
    assert got["material"][0] == "好材料: 増配" and word in warn[0] and "1111" in warn[0]


def test_missing_code_and_missing_app(world):
    got, warn = _add(world, *_tables("1111", "9999"))
    assert got["material"][0].startswith("9:22") and got["material"][1] == "好材料: 増配"
    assert "9999" in warn[0] and "1111" not in warn[0]
    (world.app / "cli.py").unlink()
    _, warn = _add(world, *_tables("9999"))
    assert "見つからない" in warn[0]


def test_judge_writes_it_into_material_without_new_fields(synth_raw, tmp_path):
    """本物の答え合わせ: ☆ の銘柄の material だけが変わり、judge.json の項目は同じ。"""
    from stoppred.api import run_predict
    from stoppred.evaluate.judge import run_judge
    raw = synth_raw
    out, kw = tmp_path / "out", {"raw_dir": raw, "out_root": tmp_path / "out", "history_dir": tmp_path / "h"}
    run_predict("2026-12-08", **kw)
    pj = out / "2026-12-08" / "stop_next_day" / "predict.json"
    jj = pj.with_name("judge.json")
    run_judge("2026-12-08", **kw)
    before = json.loads(jj.read_text(encoding="utf-8"))
    star = next(p for p in before["stop_high"] if p["mark"] != "－" and p["high"] > p["close"])
    d = json.loads(pj.read_text(encoding="utf-8"))            # 高値がストップ値段だったことにして ☆ を作る
    for p in d["stop_high"]:
        if p["code"] == star["code"]:
            p["stop"] = star["high"]
    pj.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    run_judge("2026-12-08", **kw)
    mid = {p["code"]: p for p in json.loads(jj.read_text(encoding="utf-8"))["stop_high"]}
    c = star["code"]
    assert mid[c]["mark"] == "☆"
    s = mid[c]["stop"]
    (raw / R.CACHE).write_text(json.dumps({"date": "2026-12-08", "bars": {c: [["09:21", s, s, s], ["09:22", s, s - 5, s - 5]]}}),
                               encoding="utf-8")
    run_judge("2026-12-08", **kw)
    after = {p["code"]: p for p in json.loads(jj.read_text(encoding="utf-8"))["stop_high"]}
    assert after[c]["material"].startswith("9:22にS高解除") and set(after[c]) == set(mid[c])
    assert {k: {**v, "material": ""} for k, v in after.items()} == {k: {**v, "material": ""} for k, v in mid.items()}


def test_cli_release_on_off(world, capsys):
    import argparse
    assert X.load_settings(world.root).release_times is True
    assert X.cli(argparse.Namespace(action="release-off"), world.root) == 0
    assert X.load_settings(world.root).release_times is False
    assert X.cli(argparse.Namespace(action="release-on"), world.root) == 0
    assert X.load_settings(world.root).release_times is True
