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


def _have_1207_labels() -> bool:
    """12/07 の答え側の4本値（前日終値＝12/07 の基準値段）が置かれているか。
    2026-12-07 フォルダの jpx_日報 は 12/04 の相場（予想側）なので数えない。"""
    if not any(RAW_1207.glob("*jpxquote*")) and not any(RAW_1207.glob("*日報*")):
        return False
    from stoppred.features import load_labels
    try:
        return not load_labels("2026-12-07", RAW_1207, root=ROOT).empty
    except Exception:
        return False


HAVE_1207_PRICES = _have_1207_labels()


@pytest.mark.skipif(not SPACE_1207.exists() or not HAVE_1207_PRICES,
                    reason="12/07 の答え側の4本値（12/07 大引け後に取った jpxquote か、12/07 の jpx_日報）が未着")
def test_1207_space_20_of_20():
    """工程5の完了条件。提供スペース_20261207.csv の列: 日付, 方向（上昇/下落）, コード, 銘柄名, 前日終値, 的中（◎☆〇×）, 騰落率, 備考。
    ストップ値段は前日終値から東証の値幅表で出す（12/07 は値幅拡大の銘柄なし）。"""
    from stoppred.core.price_limit import stop_prices
    from stoppred.features import load_labels
    exp = pd.read_csv(SPACE_1207, dtype={"コード": str}, encoding="utf-8-sig")
    up = exp["方向"] == "上昇"
    stops = [stop_prices(float(b))[0 if u else 1] for b, u in zip(exp["前日終値"], up)]
    pred = pd.DataFrame({"direction": up.map({True: "up", False: "down"}), "code": exp["コード"],
                         "stop": stops})
    lab = load_labels("2026-12-07", RAW_1207, root=ROOT)
    got = load_strategy("stop_next_day").label(pred, lab)
    assert (got["mark"].values == exp["的中"].values).sum() == 20


def test_1207_space_fixture_shape():
    if not SPACE_1207.exists():
        pytest.skip("提供スペースが未着")
    exp = pd.read_csv(SPACE_1207, dtype={"コード": str}, encoding="utf-8-sig")
    assert len(exp) == 20 and set(exp["方向"]) == {"上昇", "下落"}
    assert set(exp["的中"]) <= {"◎", "☆", "〇", "×"}
