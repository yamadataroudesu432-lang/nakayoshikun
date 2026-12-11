"""長期目線パターン（B）。実物の JSON（tests/fixtures/jpx_json）と合成の JSON・TDnet で確かめる。"""
import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from b_sample import row, table
from stoppred.contracts import FeatureSet
from stoppred.strategies.base import LABEL_COLUMNS, PREDICTION_COLUMNS
from stoppred.strategies.long_term import ConfigError, LongTerm, check_params, history, tdnet_log
from stoppred.strategies.registry import available, load_strategy

FIX = Path(__file__).parent / "fixtures" / "jpx_json"
B = 100_000_000
TRADE = "2026-12-09"


@pytest.fixture
def st():
    return load_strategy("long_term")


def histdayl(start_px: float, end_px: float, days: int = 260, wiggle: float = 0.01,
             volume: float = 1_000_000, end: str = TRADE) -> str:
    dates = pd.bdate_range(end=end, periods=days)
    base = np.geomspace(start_px, end_px, days)
    noise = 1 + wiggle * np.sin(np.arange(days))
    px = base * noise
    return "\n".join(f"{d:%Y/%m/%d},{p:.1f},{p * 1.01:.1f},{p * 0.99:.1f},{p:.1f},{volume:.0f},,,,,"
                     for d, p in zip(dates, px))


def write_json(raw: Path, code: str, *, start: float, end: float, per="15.0", pbr="1.2", roe="8.0",
               divd="30.00", mcap="100,000,000,000.0", wiggle=0.01, volume=1_000_000, days=260):
    rec = {"TTCODE2": code, "FLLN": f"見本{code}", "ZXD": TRADE.replace("-", "/"),
           "A_HISTDAYL": histdayl(start, end, days, wiggle, volume), "MKCP": mcap,
           "INDEX_INFOMATION": [
               {"YEAR": "2026/03", "FY": "連結", "PER": per, "PBR": pbr, "ROE": roe, "DIVD": "-"},
               {"YEAR": "2026/03", "FY": "単体", "PER": "99", "PBR": "9", "ROE": "-", "DIVD": divd},
               {"YEAR": "2025/03", "FY": "連結", "PER": "1", "PBR": "0.1", "ROE": "50", "DIVD": "1"}]}
    obj = {"section1": {"data": {f"{code}/T": rec}}}
    (raw / f"JPX株価_{code}.json").write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def write_tdnet(raw: Path, day: str, rows: list[tuple[str, str]]):
    lines = ["時刻,証券コード,コード,会社名,表題,XBRL,取引所,更新履歴,PDF_URL,XBRL_URL"]
    for code, title in rows:
        lines.append(f"15:30,{code},{code}0,見本{code},{title},XBRL,東,,https://example.invalid/{code}.pdf,"
                     f"https://example.invalid/{code}.zip")
    (raw / f"tdnet_{day.replace('-', '')}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def feats():
    return table([
        row("1001", sector33="電気機器", close=2000, base_px=2000),
        row("1002", sector33="化学", close=1000, base_px=1000),
        row("1003", sector33="化学", close=1000, base_px=1000),
        row("1004", sector33="化学", close=1000, base_px=1000),
        row("1005", sector33="小売業", close=1000, base_px=1000),
        row("1006", sector33="小売業", close=1000, base_px=1000),
        row("1007", sector33="小売業", close=1000, base_px=1000, material_bad=True),
        row("1008", sector33="小売業", close=1000, base_px=1000, in_universe=False),
        row("1009", sector33="陸運業", close=1000, base_px=1000),
        row("1010", sector33="陸運業", close=1000, base_px=1000),
    ])


@pytest.fixture
def raw(tmp_path):
    r = tmp_path / "raw" / "2026-12-10"
    r.mkdir(parents=True)
    # 1001: 1年で +60%、割安、上方修正2回・増配 → 一番上
    write_json(r, "1001", start=1250, end=2000, per="9.0", pbr="0.8", roe="14.0", divd="60.00")
    write_json(r, "1002", start=900, end=1000, per="20.0", pbr="2.0")
    write_json(r, "1003", start=1000, end=1000, per="12.0", pbr="1.0")
    write_json(r, "1004", start=800, end=1000, per="25.0", pbr="3.0")
    write_json(r, "1005", start=1000, end=1100, per="-5.0")                     # 赤字 → 外す
    write_json(r, "1006", start=1000, end=1200, volume=10_000)                 # 代金不足 → 外す
    write_json(r, "1007", start=1000, end=1200)                                # 悪材料 → 外す
    write_json(r, "1008", start=1000, end=1200)                                # universe 外
    write_json(r, "1009", start=1000, end=1150, days=120)                      # 日足が短い → 外す
    write_json(r, "1010", start=1000, end=1300, mcap="5,000,000,000.0")        # 時価総額不足 → 外す
    write_tdnet(r, "2026-12-09", [("1001", "業績予想の上方修正に関するお知らせ"),
                                  ("1001", "剰余金の配当（増配）に関するお知らせ"),
                                  ("1002", "業績予想の下方修正に関するお知らせ"),
                                  ("1003", "自己株式取得に係る事項の決定に関するお知らせ")])
    old = tmp_path / "raw" / "2026-06-01"
    old.mkdir()
    write_tdnet(old, "2026-06-01", [("1001", "通期業績予想の上方修正のお知らせ")])
    future = tmp_path / "raw" / "2026-12-20"
    future.mkdir()
    write_tdnet(future, "2026-12-20", [("1004", "業績予想の上方修正に関するお知らせ")])
    return r


def fs_of(t):
    return FeatureSet(target_date="2026-12-10", trade_date=TRADE, table=t)


def test_registered(st):
    assert "long_term" in available()
    assert st.cfg.horizon_days == 60 and st.cfg.directions == ["up"]


def test_check_params_ranges(st):
    p = copy.deepcopy(st.cfg.params)
    p["select"]["min_ret_1m"] = 0.5
    with pytest.raises(ConfigError):
        check_params(p)
    p = copy.deepcopy(st.cfg.params)
    del p["score"]["w_upward"]
    with pytest.raises(ConfigError):
        check_params(p)


def test_metrics_from_real_json():
    m = history.load_metrics(FIX, trade_date=TRADE).set_index("code")
    t = m.loc["7203"]
    assert t["hist_days"] == 360 and t["hist_last_date"] == pd.Timestamp(TRADE)
    assert t["per"] == pytest.approx(11.58) and t["pbr"] == pytest.approx(1.12)   # 連結を優先
    assert t["roe"] == pytest.approx(10.1)
    assert t["dividend_yield"] == pytest.approx(95.0 / 3368.0)                    # 配当は単体の行から
    assert t["market_cap"] == pytest.approx(49_155_917_765_280.0)
    assert -1 < t["ret_12m"] < 5 and t["vol_60"] > 0 and t["avg_value_60"] > 1e9
    assert "1909" not in m.index                                                  # 該当なしは読まない


def test_metrics_do_not_look_ahead():
    m = history.load_metrics(FIX, trade_date="2026-12-01").set_index("code")
    assert m.loc["7203", "hist_last_date"] <= pd.Timestamp("2026-12-01")


def test_tdnet_log_backfill_classify_and_no_future(raw, tmp_path):
    hdir = tmp_path / "history"
    ev = {"upward": ["上方修正"], "dividend": ["増配"], "buyback": ["自己株式取得"], "exclude": ["下方修正"]}
    log, added = tdnet_log.update_log(hdir, raw, ev, backfill_root=raw.parent)
    assert added == 6 and tdnet_log.log_path(hdir).exists()
    assert set(log["xbrl_url"]) >= {"https://example.invalid/1001.zip"}
    kinds = dict(zip(log["title"], log["kind"]))
    assert kinds["業績予想の下方修正に関するお知らせ"] == ""
    _, again = tdnet_log.update_log(hdir, raw, ev, backfill_root=raw.parent)
    assert again == 0                                                              # 同じ開示は足さない
    c = tdnet_log.event_counts(log, TRADE, 365).set_index("code")
    assert c.loc["1001", "n_upward"] == 2 and c.loc["1001", "n_dividend"] == 1
    assert c.loc["1003", "n_buyback"] == 1
    assert "1004" not in c.index                                                   # 相場日より後は数えない
    assert tdnet_log.event_counts(log, TRADE, 30).set_index("code").loc["1001", "n_upward"] == 1


def test_prepare_select_score(st, raw, tmp_path):
    t = st.prepare(fs_of(feats()), raw, history_dir=tmp_path / "h", backfill_root=raw.parent)
    c = st.select(t, st.cfg)
    assert set(c["code"]) == {"1001", "1002", "1003", "1004"}
    p = st.score(c, st.cfg)
    assert list(p.columns[:len(PREDICTION_COLUMNS)]) == list(PREDICTION_COLUMNS)
    top = p.iloc[0]
    assert top["code"] == "1001" and top["rank"] == 1
    for tag in ("割安", "勢い", "上方修正", "還元"):
        assert tag in top["conditions"]
    assert top["reason"].startswith("【長期目線】12か月前〜1か月前 +")
    assert "上方修正 2 回" in top["reason"] and "PBR 0.80倍" in top["reason"]
    assert (p["sector"] == "化学").sum() == 2                                      # max_per_sector
    assert p["confidence"].isin(["◎", "○", "△"]).all() and p["hit_rate"].between(0, 1).all()
    assert st.few_candidates
    assert any("TDnet の台帳" in w for w in st.warnings)


def test_select_without_prepare_is_empty(st):
    c = st.select(feats(), st.cfg)
    assert c.empty
    p = st.score(c, st.cfg)
    assert p.empty and any("prepare" in w for w in st.warnings)


def test_deterministic(st, raw, tmp_path):
    t = st.prepare(fs_of(feats()), raw, history_dir=tmp_path / "h", backfill_root=raw.parent)
    a = st.score(st.select(t, st.cfg), st.cfg)
    b = st.score(st.select(t.sample(frac=1, random_state=5), st.cfg), st.cfg)
    pd.testing.assert_frame_equal(a, b)


def test_label_over_horizon(st, raw, tmp_path):
    t = st.prepare(fs_of(feats()), raw, history_dir=tmp_path / "h", backfill_root=raw.parent)
    p = st.score(st.select(t, st.cfg), st.cfg)
    codes = list(p["code"])
    prices = pd.DataFrame({
        "code": codes * 2,
        "trade_date": pd.to_datetime(["2026-12-10"] * len(codes) + ["2027-03-08"] * len(codes)),
        "prev_close": [1000.0] * (2 * len(codes)),
        "open": [1000.0] * (2 * len(codes)), "high": [np.nan] * (2 * len(codes)),
        "low": [np.nan] * (2 * len(codes)),
        "close": [1000.0] * len(codes) + [1250.0, 1120.0, 1010.0, 900.0][:len(codes)],
    })
    lab = st.label(p, prices)
    assert list(lab.columns[:len(LABEL_COLUMNS)]) == list(LABEL_COLUMNS)
    assert list(lab["mark"]) == ["◎", "☆", "〇", "×"][:len(codes)]
    assert lab.iloc[0]["pnl_100"] == pytest.approx(25000)


def test_api_runs_prepare_and_writes(raw, tmp_path, monkeypatch):
    import stoppred.features as features_mod
    from stoppred import api

    monkeypatch.setattr(features_mod, "build", lambda *a, **k: fs_of(feats()))
    res = api.run_predict("2026-12-10", "long_term", raw, out_root=tmp_path / "out",
                          history_dir=tmp_path / "h", write=True)
    assert res.exit_code == 4                                                      # 4 銘柄 < 10
    out = tmp_path / "out" / "2026-12-10" / "long_term"
    assert (out / "predict.json").exists()
    d = json.loads((out / "predict.json").read_text(encoding="utf-8"))
    text = json.dumps(d, ensure_ascii=False)
    assert "1001" in text and "長期目線" in text
    assert (tmp_path / "h" / "long_term" / "tdnet.csv").exists()
