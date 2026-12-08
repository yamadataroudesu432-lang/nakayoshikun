"""書き出し・CLI・api（B）。A の合成データ（tests/synth.py）を通して out/ に書くところまで確かめる。"""
import json
from datetime import datetime, timezone

import openpyxl
import pandas as pd
import pytest

from conftest import ROOT
from stoppred import api
from stoppred.__main__ import main
from stoppred.evaluate.judge import history_path, run_judge
from stoppred.writers import json as wjson
from stoppred.writers import status as wstatus

NOW = datetime(2026, 12, 7, 17, 10, tzinfo=timezone.utc)      # 2026-12-08 02:10 JST


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out"


def run(synth_raw, out, tmp_path, **kw):
    return api.run_predict("2026-12-08", raw_dir=synth_raw, out_root=out, now=NOW,
                           history_dir=tmp_path / "hist", **kw)


def test_predict_writes_everything(synth_raw, out, tmp_path):
    res = run(synth_raw, out, tmp_path)
    d = out / "2026-12-08" / "stop_next_day"
    assert res.exit_code == 4                                 # 合成データは条件該当が10未満
    for f in ("predict.json", "predict.xlsx", "run.log", "status.json", "_DONE"):
        assert (d / f).exists(), f
    pj = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    wjson.validate(pj, json.loads((ROOT / "schemas" / "predict.schema.json").read_text(encoding="utf-8")))
    assert pj["generated_at"] == "2026-12-08T02:10:00+09:00"
    assert pj["trade_date"] == "2026-12-07" and pj["strategy"] == "stop_next_day"
    assert len(pj["stop_high"]) == 10 and len(pj["stop_low"]) == 10
    assert pj["stop_high"][0]["code"] == "7001"
    st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    assert st["exit_code"] == 4 and st["ok"] is True
    wb = openpyxl.load_workbook(d / "predict.xlsx")
    assert wb.sheetnames == ["予想記録", "提供スペース", "集計", "ストップ高予想", "ストップ安予想",
                             "シミュレート結果", "説明"]
    head = [c.value for c in wb["ストップ高予想"][1]]
    assert head[:4] == ["順位", "コード", "銘柄名", "方向"] and head[-1] == "関数名"
    log = (d / "run.log").read_text(encoding="utf-8")
    assert "universe:" in log and "✓" in log and "終了コード: 4" in log


def test_predict_is_deterministic(synth_raw, out, tmp_path):
    a = run(synth_raw, out, tmp_path, write=False).payload
    b = run(synth_raw, out, tmp_path, write=False).payload
    assert a == b


def test_dry_run_writes_nothing(synth_raw, out, tmp_path, capsys):
    code = main(["predict", "--date", "2026-12-08", "--raw", str(synth_raw), "--out", str(out),
                 "--dry-run"])
    assert code == 4 and not out.exists()
    assert json.loads(capsys.readouterr().out)["target_date"] == "2026-12-08"


def test_holiday_exit3(synth_raw, out):
    code = main(["predict", "--date", "2026-12-06", "--raw", str(synth_raw), "--out", str(out)])
    d = out / "2026-12-06" / "stop_next_day"
    assert code == 3
    st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    assert st["exit_code"] == 3 and st["ok"] is False and st["error"]["error"] == "HolidayError"
    assert not (d / "_DONE").exists() and not (d / "predict.json").exists()


def test_no_ready_exit1_and_old_done_removed(tmp_path, out):
    from synth import make_raw
    raw = make_raw(tmp_path / "raw" / "2026-12-08", ready=False)
    d = out / "2026-12-08" / "stop_next_day"
    d.mkdir(parents=True)
    (d / "_DONE").write_text("")
    code = main(["predict", "--date", "2026-12-08", "--raw", str(raw), "--out", str(out)])
    assert code == 1 and not (d / "_DONE").exists()


def test_done_on_few_candidates_off(synth_raw, out, tmp_path):
    res = run(synth_raw, out, tmp_path, write=False)
    ctx = res.context
    ctx.outputs = {**ctx.outputs, "predict": {**ctx.outputs["predict"], "done_on_few_candidates": False}}
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    wstatus.write(ctx)
    assert not (ctx.out_dir / "_DONE").exists()
    assert json.loads((ctx.out_dir / "status.json").read_text(encoding="utf-8"))["ok"] is False


def test_schema_validator_rejects():
    schema = json.loads((ROOT / "schemas" / "predict.schema.json").read_text(encoding="utf-8"))
    good = {"schema_version": "1.0", "strategy": "s", "target_date": "2026-12-08",
            "generated_at": "x", "rule_version": "v4", "warnings": [], "stop_high": [], "stop_low": []}
    wjson.validate(good, schema)
    for bad in ({**good, "schema_version": "2.0"}, {**good, "target_date": "20261208"},
                {k: v for k, v in good.items() if k != "warnings"},
                {**good, "stop_high": [{"rank": 0}]}):
        with pytest.raises(wjson.SchemaError):
            wjson.validate(bad, schema)


def test_api_predict_returns_dict(synth_raw, tmp_path):
    d = api.predict("2026-12-08", raw_dir=synth_raw, now=NOW, history_dir=tmp_path / "h")
    assert d["schema_version"] == "1.0" and d["stop_high"][0]["confidence"] == "◎"


def test_api_predict_raises_on_holiday(synth_raw):
    from stoppred.contracts import StopPredError
    with pytest.raises(StopPredError) as e:
        api.predict("2026-12-06", raw_dir=synth_raw)
    assert e.value.exit_code == 3
