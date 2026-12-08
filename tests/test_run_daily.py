"""毎日の自動実行の入口（scripts/run_daily.py）。"""
import importlib.util
from datetime import date

from conftest import ROOT

spec = importlib.util.spec_from_file_location("run_daily", ROOT / "scripts" / "run_daily.py")
rd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rd)


def logger(lines):
    return lambda m: lines.append(m)


def test_holiday_does_nothing(tmp_path):
    lines = []
    assert rd.run("predict", date(2027, 1, 1), ["stop_next_day"], raw_root=tmp_path,
                  out_root=tmp_path / "out", log=logger(lines)) == 0
    assert "休場日" in lines[0]


def test_no_ready_returns_1(tmp_path):
    lines = []
    code = rd.run("predict", date(2026, 12, 8), ["stop_next_day"], raw_root=tmp_path,
                  out_root=tmp_path / "out", wait_min=0, poll_sec=0, log=logger(lines),
                  sleep=lambda s: None)
    assert code == 1 and "_READY" in lines[-1]


def test_predict_and_judge_both_strategies(synth_raw, tmp_path):
    lines = []
    out = tmp_path / "out"
    raw_root = synth_raw.parent
    code = rd.run("predict", date(2026, 12, 8), ["stop_next_day", "hold_1week"], raw_root=raw_root,
                  out_root=out, wait_min=0, log=logger(lines))
    assert code == 0, lines
    for s in ("stop_next_day", "hold_1week"):
        assert (out / "2026-12-08" / s / "_DONE").exists()
    code = rd.run("judge", date(2026, 12, 8), ["stop_next_day"], raw_root=raw_root, out_root=out,
                  log=logger(lines))
    assert code == 0, lines
    assert (out / "2026-12-08" / "stop_next_day" / "_JUDGED").exists()


def test_unknown_strategy_is_recorded_and_fails(synth_raw, tmp_path):
    lines = []
    code = rd.run("predict", date(2026, 12, 8), ["no_such"], raw_root=synth_raw.parent,
                  out_root=tmp_path / "out", wait_min=0, log=logger(lines))
    assert code == 9 and "✗" in lines[-1]
