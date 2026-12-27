"""erume との取り決め（2026-12-26 R）: ファイルの形と _DONE は変えない・備考にニュースの内容・同じ銘柄は1回だけ。"""
import json

import pandas as pd
import pytest
from b_sample import row, table

from stoppred.evaluate.judge import run_judge
from stoppred.features import news as N
from stoppred.strategies.base import drop_repeated_codes
from stoppred.strategies.registry import load_strategy

# erume が読む形。変えるときは先に R に知らせる（ここを書きかえるのは知らせた後）
TOP = {"schema_version", "strategy", "target_date", "generated_at", "rule_version", "warnings", "stop_high", "stop_low",
       "trade_date", "exit_code", "data_quality", "image"}
PICK = {"rank", "code", "name", "base", "stop", "pts", "pts_value", "r", "conditions", "confidence", "hit_rate",
        "material", "sector", "reference", "reason", "function", "pts_session", "confidence_pct"}
JUDGE_PICK = PICK | {"mark", "return", "pnl_100", "reached", "prev_close", "open", "high", "low", "close"}


def _codes(d):
    return [p["code"] for k in ("stop_high", "stop_low") for p in d[k]]


def test_files_keep_their_shape(synth_raw, tmp_path):
    from stoppred.api import run_predict
    out = tmp_path / "out"
    run_predict("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h")
    folder = out / "2026-12-08" / "stop_next_day"
    d = json.loads((folder / "predict.json").read_text(encoding="utf-8"))
    assert d["schema_version"] == "1.0" and set(d) == TOP
    assert all(set(p) == PICK for k in ("stop_high", "stop_low") for p in d[k])
    assert (folder / "_DONE").exists()
    assert len(_codes(d)) == len(set(_codes(d)))
    run_judge("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h")
    j = json.loads((folder / "judge.json").read_text(encoding="utf-8"))
    assert set(j) == (TOP - {"data_quality"}) | {"summary", "prediction", "metrics"}     # 後ろの2つは足した項目（N-08・N-09）
    assert all(set(p) - {"custom_mark"} == JUDGE_PICK for k in ("stop_high", "stop_low") for p in j[k])
    assert (folder / "_JUDGED").exists()
    before = {p["code"]: p["material"] for k in ("stop_high", "stop_low") for p in d[k]}
    assert {p["code"]: p["material"] for k in ("stop_high", "stop_low") for p in j[k]} == before


def test_news_goes_into_material_only(synth_raw, tmp_path):
    from stoppred.api import run_predict
    from stoppred.features import build
    fs = build("2026-12-08", synth_raw, history_dir=tmp_path / "h", save_history=False)
    r = fs.table.set_index("code").loc["285A"]
    assert r.material_text == "好材料: 上方修正"                      # 判定に使う表は前と同じ
    res = run_predict("2026-12-08", raw_dir=synth_raw, write=False, history_dir=tmp_path / "h")
    short = fs.table.set_index("code")["material_text"]
    for k in ("stop_high", "stop_low"):
        for p in res.payload[k]:
            assert p["material"] == fs.meta["news"].get(p["code"], short[p["code"]])
            if short[p["code"]]:
                assert short[p["code"]] in p["reason"]               # 理由文も前と同じ


@pytest.mark.parametrize("args,want", [
    ((["上方修正"], [], ["通期連結業績予想の修正(上方修正)に関するお知らせ"], [], []),
     "好材料: 通期連結業績予想の修正(上方修正)"),
    ((["増配"], [], [], [], []), "好材料: 増配"),
    (([], [], [], [], ["(開示事項の経過)執行役員の異動に関するお知らせ", "古い開示"]), "開示: 執行役員の異動"),
    (([], [], [], [], []), ""),
])
def test_summary_text(args, want):
    assert N.summarize(*args) == want


def test_summary_never_loses_keywords_or_overflows():
    long = "2026年12月期通期業績予想の修正(上方修正)ならびに配当予想の修正(特別配当の実施・増配)に関するお知らせ"
    s = N.summarize(["上方修正", "増配"], [], [long], [], [])
    assert "上方修正" in s and "増配" in s and s.endswith("…）") and N.width(s) <= N.WIDTH
    s = N.summarize(["上方修正", "増配"], ["特別損失", "減損"], [long], ["特別損失(減損損失)の計上及び" + "あ" * 40], [])
    assert "好材料: 上方修正・増配" in s and "悪材料: " in s and "特別損失" in s and "減損" in s
    assert N.width(s) <= N.WIDTH


def _both_sides():
    """終値S高（②）なのに空売り規制に抵触（④）し、PTS の約定が無い（r=0）→ 上昇・下落の両方の条件に当たる。"""
    return table([row("5555", sector33="機械", closed_stop_high=True, short_sale_trigger=True)]
                 + [row(str(1100 + i), sector33=f"業{i}") for i in range(30)])


def test_same_stock_is_not_picked_for_both_directions():
    st = load_strategy("stop_next_day")
    p = st.score(st.select(_both_sides(), st.cfg), st.cfg)
    assert not p["code"].duplicated().any()
    assert list(p.loc[p["code"] == "5555", "direction"]) == ["up"]       # 到達率見積りの高い ② の側
    assert p.groupby("direction").size().to_dict() == {"up": 10, "down": 10}
    assert any("5555" in w for w in st.warnings)


def test_same_stock_stays_when_the_other_direction_is_off():
    st = load_strategy("stop_next_day")
    st.cfg.n_by_dir = {"up": 0, "down": 10}
    p = st.score(st.select(_both_sides(), st.cfg), st.cfg)
    assert list(p.loc[p["code"] == "5555", "direction"]) == ["down"]


def test_drop_repeated_codes():
    p = pd.DataFrame({"direction": ["up", "up", "down", "down"], "rank": [1, 2, 1, 2], "code": ["1", "2", "2", "3"],
                      "reference": [False] * 4, "hit_rate": [.3, .1, .2, .1], "r": [0.0] * 4})
    w = []
    q = drop_repeated_codes(p, w)
    assert list(zip(q["direction"], q["rank"], q["code"])) == [("up", 1, "1"), ("down", 1, "2"), ("down", 2, "3")]
    assert len(w) == 1 and "2" in w[0]
    assert drop_repeated_codes(q, w) is q and len(w) == 1


def test_judge_of_an_old_prediction_with_a_repeat(synth_raw, tmp_path):
    from stoppred.api import run_predict
    out = tmp_path / "out"
    run_predict("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h")
    pj = out / "2026-12-08" / "stop_next_day" / "predict.json"
    d = json.loads(pj.read_text(encoding="utf-8"))
    d["stop_low"].append({**d["stop_high"][0], "rank": 99, "hit_rate": 0.0})
    pj.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    res = run_judge("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h")
    codes = _codes(res.payload)
    assert len(codes) == len(set(codes)) == len(_codes(d)) - 1


def test_remark_in_image():
    from stoppred.imaging import spec_remark
    assert spec_remark({"mark": "☆", "material": "好材料: 増配"}) == "解除の時刻は未確認・好材料: 増配"
    assert spec_remark({"mark": "☆", "remark": "10:42 解除", "material": "好材料: 増配"}) == "10:42 解除・好材料: 増配"
    assert spec_remark({"mark": "〇", "material": float("nan")}) == ""
