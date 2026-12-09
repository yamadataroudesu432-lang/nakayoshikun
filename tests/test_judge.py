"""答え合わせ（B）。設計書 3.6・工程5。

合成データ（tests/synth.py）で predict → judge を通す。12/07 の提供スペース20行が手判定と20/20一致するテストは、
実データ（tests/fixtures/2026-12-07/ と tests/fixtures/records/提供スペース_20261207.csv）が届いたら有効になる。
"""
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from conftest import FIXTURES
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
    # erume（from_predictor.py）が「一時S高（○円）」や逆方向の一時ストップを書くための4本値
    assert top["close"] == 2690 and top["prev_close"] == 2190
    assert all(k in top for k in ("open", "high", "low"))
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


QUOTE_1207 = RAW_1207 / "抽出roid君1号_jpxquote_20261207_163213.xlsx"


def _quote_1207() -> pd.DataFrame:
    """12/07 大引け後の jpxquote（提供スペースの20銘柄）から答え合わせ用の4本値を作る。

    A のローダー（load_labels）を通す確認は A のテストで行う。ここでは B の ◎☆〇× の定義を
    実データの4本値で確かめるため、シート「JPX株価_現在値」を直接読む（数字は 3桁区切りの文字列）。
    """
    q = pd.read_excel(QUOTE_1207, sheet_name="JPX株価_現在値", dtype=str)
    num = lambda c: pd.to_numeric(q[c].str.replace(",", "", regex=False), errors="coerce")  # noqa: E731
    return pd.DataFrame({"code": q["証券コード"], "trade_date": pd.Timestamp("2026-12-07"),
                         "prev_close": num("前日終値"), "open": num("始値"), "high": num("高値"),
                         "low": num("安値"), "close": num("現在値")})


@pytest.mark.skipif(not SPACE_1207.exists() or not QUOTE_1207.exists(),
                    reason="12/07 の jpxquote か提供スペースが未着")
def test_1207_space_20_of_20():
    """工程5の完了条件: 12/07 の提供スペース20行が手判定と20/20一致する。

    提供スペース_20261207.csv の列: 日付, 方向（上昇/下落）, コード, 銘柄名, 前日終値, 的中, 騰落率, 備考。
    注意: この CSV の「前日終値」列の中身は 12/07 の終値（元の Excel で騰落率を =(E-N)/N で出すための値）。
    ストップ値段は jpxquote の前日終値（＝12/07 の基準値段）から東証の値幅表で出す。
    """
    from stoppred.core.price_limit import stop_prices
    exp = pd.read_csv(SPACE_1207, dtype={"コード": str}, encoding="utf-8-sig")
    lab = _quote_1207()
    m = exp.merge(lab, left_on="コード", right_on="code", how="left")
    assert m["prev_close"].notna().all()
    assert (m["close"].values == exp["前日終値"].astype(float).values).all()   # 列の中身の確認
    up = m["方向"] == "上昇"
    stops = [stop_prices(float(b))[0 if u else 1] for b, u in zip(m["prev_close"], up)]
    pred = pd.DataFrame({"direction": up.map({True: "up", False: "down"}), "code": m["コード"],
                         "stop": stops})
    got = load_strategy("stop_next_day").label(pred, lab)
    assert (got["mark"].values == exp["的中"].values).sum() == 20


def test_1207_space_fixture_shape():
    if not SPACE_1207.exists():
        pytest.skip("提供スペースが未着")
    exp = pd.read_csv(SPACE_1207, dtype={"コード": str}, encoding="utf-8-sig")
    assert len(exp) == 20 and set(exp["方向"]) == {"上昇", "下落"}
    assert set(exp["的中"]) <= {"◎", "☆", "〇", "×"}
