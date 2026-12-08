"""答え合わせ（B）。設計書 3.6・工程5。

合成データ（tests/synth.py）で predict → judge を通す。12/07 の提供スペース20行が手判定と20/20一致するテストは、
実データ（tests/fixtures/2026-12-07/ と tests/fixtures/records/提供スペース_20261207.csv）が届いたら有効になる。
"""
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from conftest import FIXTURES, ROOT
from stoppred import api
from stoppred.evaluate.judge import history_path, run_judge
from stoppred.strategies.registry import load_strategy

NOW = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)


def predict_then_judge(synth_raw, tmp_path):
    out, hist = tmp_path / "out", tmp_path / "hist"
    api.run_predict("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=hist, now=NOW)
    res = run_judge("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=hist, now=NOW)
    return res, out / "2026-12-08" / "stop_next_day", hist


def test_judge_end_to_end(synth_raw, tmp_path):
    res, d, hist = predict_then_judge(synth_raw, tmp_path)
    assert res.exit_code == 0
    for f in ("judge.json", "judge.xlsx", "_JUDGED", "_DONE"):
        assert (d / f).exists(), f
    j = json.loads((d / "judge.json").read_text(encoding="utf-8"))
    top = j["stop_high"][0]
    assert top["code"] == "7001" and top["mark"] == "◎" and top["reached"] is True
    assert top["pnl_100"] == pytest.approx((2690 - 2190) * 100)
    s = j["summary"]["stop_high"]
    assert s["n"] == 10 and s["marks"]["◎"] >= 1 and 0 <= s["reach_rate"] <= 1
    assert all(p["mark"] in ("◎", "☆", "〇", "×", "－") for p in j["stop_high"] + j["stop_low"])


def test_history_is_upserted(synth_raw, tmp_path):
    res, d, hist = predict_then_judge(synth_raw, tmp_path)
    run_judge("2026-12-08", raw_dir=synth_raw, out_root=tmp_path / "out", history_dir=hist, now=NOW)
    h = pd.read_csv(history_path("stop_next_day", history_dir=hist), dtype={"code": str})
    assert len(h) == 20 and not h.duplicated(["date", "direction", "code"]).any()
    assert set(h["mark"]) <= {"◎", "☆", "〇", "×", "－"}


def test_judge_without_prediction(synth_raw, tmp_path):
    out = tmp_path / "out"
    res = run_judge("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h")
    d = out / "2026-12-08" / "stop_next_day"
    assert res.exit_code == 1 and not (d / "_JUDGED").exists()
    assert json.loads((d / "status.json").read_text(encoding="utf-8"))["error"]["error"] == "MissingInputError"


# ---------------- 12/07 の実データ（届いたら有効） ----------------
RAW_1207 = FIXTURES / "2026-12-07"
SPACE_1207 = FIXTURES / "records" / "提供スペース_20261207.csv"


@pytest.mark.skipif(not SPACE_1207.exists() or not any(RAW_1207.glob("*jpxquote*")),
                    reason="12/07 の実データと提供スペース（手判定つき）が未着")
def test_1207_space_20_of_20():
    """提供スペース_20261207.csv の列: 方向（S高/S安）, コード, 予想ストップ値段, 結果（◎☆〇×）"""
    from stoppred.features import load_labels
    exp = pd.read_csv(SPACE_1207, dtype={"コード": str}, encoding="utf-8-sig")
    pred = pd.DataFrame({"direction": exp["方向"].map({"S高": "up", "S安": "down"}),
                         "code": exp["コード"], "stop": exp["予想ストップ値段"].astype(float)})
    lab = load_labels("2026-12-07", RAW_1207, root=ROOT)
    got = load_strategy("stop_next_day").label(pred, lab)
    assert (got["mark"].values == exp["結果"].values).sum() == 20
