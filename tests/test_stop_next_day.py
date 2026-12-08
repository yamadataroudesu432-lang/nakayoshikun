"""翌日S高S安パターン（B）。見本の特徴量表（tests/b_sample.py）と A の合成データで確かめる。

実データ（予想記録680件・tests/fixtures/2026-12-07/）が届いたら、確度の再現率 90% 以上のテストを有効にする。
"""
import copy
from pathlib import Path

import pandas as pd
import pytest

from b_sample import row, sample_features, table
from conftest import FIXTURES
from stoppred.strategies.base import LABEL_COLUMNS, PREDICTION_COLUMNS
from stoppred.strategies.registry import StrategyNotFound, available, load_config, load_strategy
from stoppred.strategies.stop_next_day import rank as R
from stoppred.strategies.stop_next_day.reason import fmt_man, fmt_price
from stoppred.strategies.stop_next_day.rules import RuleConfigError, check_params, confidence_of


@pytest.fixture
def st():
    return load_strategy("stop_next_day")


@pytest.fixture
def pred(st):
    return st.score(st.select(sample_features(), st.cfg), st.cfg)


def by(pred, d, code):
    return pred.loc[(pred.direction == d) & (pred.code == code)].iloc[0]


# ---------------- registry ----------------
def test_registry_loads_toml():
    cfg = load_config("stop_next_day")
    assert cfg.n == 10 and cfg.horizon_days == 1 and cfg.directions == ["up", "down"]
    assert "conditions" in cfg.params and "universe" not in cfg.params
    assert "stop_next_day" in available()


def test_registry_override_and_missing():
    st = load_strategy("stop_next_day", overrides={"n": 3})
    assert st.cfg.n == 3
    with pytest.raises(StrategyNotFound):
        load_strategy("no_such_strategy")


# ---------------- 範囲チェック（E21） ----------------
@pytest.mark.parametrize("path,value", [
    (("conditions", "c1_r_min"), 5.0),
    (("confidence", "mid_r_min"), 1.5),          # top より大きい
    (("hit_rate", "day_pts_factor"), 2.0),
    (("ranking", "sector_cap"), 0),
    (("conditions", "c3_material"), "both"),
])
def test_check_params_rejects(path, value):
    p = copy.deepcopy(load_config("stop_next_day").params)
    p[path[0]][path[1]] = value
    with pytest.raises(RuleConfigError):
        check_params(p)


def test_check_params_rejects_unsorted_bands():
    p = copy.deepcopy(load_config("stop_next_day").params)
    p["hit_rate"]["r_bands"].reverse()
    with pytest.raises(RuleConfigError):
        check_params(p)


# ---------------- 条件と確度 ----------------
def test_conditions(pred):
    assert by(pred, "up", "4498").conditions == "①②③"
    assert by(pred, "up", "1887").conditions == "①③"
    assert by(pred, "up", "3858").conditions == "②③・配分"
    assert by(pred, "up", "657A").conditions == "③"
    assert by(pred, "down", "2354").conditions == "②④"
    assert by(pred, "down", "7003").conditions == "④"


def test_confidence(pred):
    assert by(pred, "up", "4498").confidence == "◎"
    assert by(pred, "up", "1887").confidence == "◎"       # ①を含む
    assert by(pred, "up", "3858").confidence == "◎"       # 配分
    assert by(pred, "up", "657A").confidence == "△"
    assert by(pred, "up", "7007").confidence == "○"       # r ≥ 0.50
    assert by(pred, "down", "2354").confidence == "○"     # ②
    assert by(pred, "down", "7003").confidence == "△"     # ④のみは必ず△


def test_confidence_table():
    cf = {"top_r_min": 1.0, "mid_r_min": 0.5}
    assert confidence_of("③", 1.0, False, cf) == "◎"
    assert confidence_of("③", 0.99, False, cf) == "○"
    assert confidence_of("③", 0.49, False, cf) == "△"
    assert confidence_of("②③", 0.0, False, cf) == "○"
    assert confidence_of("④", 1.2, True, cf) == "△"


def test_universe_outside_never_picked(pred):
    assert "1306" not in set(pred.code)


# ---------------- 到達率と順位 ----------------
def test_hit_rate_formula():
    h = load_config("stop_next_day").params["hit_rate"]
    assert R.hit_rate("①③", 0.95, "night", h) == pytest.approx((0.625 + 0.440) / 2)
    assert R.hit_rate("①②③", 1.0, "night", h) == pytest.approx((0.864 + 0.825) / 2)
    assert R.hit_rate("③", 0.30, "day", h) == pytest.approx((0.268 + 0.155) / 2 * 0.5)
    assert R.hit_rate("①④", 0.95, "night", h) == pytest.approx(0.440)    # 表に無い → r帯だけ
    assert R.band_rate(-0.1, h) == 0.0


def test_combo_min_n():
    h = copy.deepcopy(load_config("stop_next_day").params["hit_rate"])
    h["combo"]["③"]["n"] = 5
    assert R.hit_rate("③", 0.30, "night", h) == pytest.approx(0.155)


def test_order_and_columns(pred):
    up = pred.loc[pred.direction == "up"]
    assert list(up.code[:3]) == ["4498", "1887", "3858"]
    assert list(up["rank"]) == list(range(1, len(up) + 1))
    assert up.hit_rate.iloc[0] > up.hit_rate.iloc[1]
    assert set(PREDICTION_COLUMNS) <= set(pred.columns)


def test_sector_cap(pred):
    up = pred.loc[pred.direction == "up"]
    assert "9999" not in set(up.code)                     # 4つ目の情報・通信業
    assert (up.sector == "情報・通信業").sum() == 3


def test_reference_fill(st, pred):
    up = pred.loc[pred.direction == "up"]
    refs = up.loc[up.reference]
    assert len(up) == 8                                   # 条件5 + 参考3（業種上限で1002 は落ちない）
    assert list(refs.code) == ["1001", "1002", "1003"]
    assert (refs.confidence == "参考").all() and refs.name.str.endswith("（参考）").all()
    assert refs.hit_rate.max() < up.loc[~up.reference].hit_rate.min()
    assert up.loc[~up.reference, "rank"].max() < refs["rank"].min()
    assert st.few_candidates


def test_deterministic(st):
    f = sample_features()
    a = st.score(st.select(f, st.cfg), st.cfg)
    b = st.score(st.select(f.sample(frac=1, random_state=3), st.cfg), st.cfg)
    pd.testing.assert_frame_equal(a, b)


def test_n_limits(st):
    rows = [row(f"{2000 + i}", sector33=f"業種{i}", r_up=0.3 + i * 0.01,
                material_good=True, pts_traded=True) for i in range(15)]
    p = st.score(st.select(table(rows), st.cfg), st.cfg)
    up = p.loc[p.direction == "up"]
    assert len(up) == 10 and not up.reference.any()
    assert up.code.iloc[0] == "2014"


# ---------------- 補助スコア ----------------
def test_scorer_plugin(tmp_path, st):
    (tmp_path / "boost.py").write_text(
        "def score(row, direction, params=None):\n    return 1.0 if row['code'] == '657A' else 0.0\n", encoding="utf-8")
    (tmp_path / "broken.py").write_text(
        "def score(row, direction, params=None):\n    raise RuntimeError('x')\n", encoding="utf-8")
    cfg = copy.deepcopy(st.cfg)
    cfg.params["scorers"] = {"boost": 0.9, "broken": 0.1, "missing": 0.1}
    warns = []
    res = R.rank(st.select(sample_features(), cfg), cfg, warns, plugins_dir=tmp_path)
    up = res.loc[res.direction == "up"]
    assert up.code.iloc[0] == "657A"
    assert any("broken" in w for w in warns) and any("missing" in w for w in warns)


# ---------------- 理由文 ----------------
def test_reason(pred):
    assert by(pred, "up", "1887").reason == "【個別要因】①③。r=+0.950、PTS 574円（代金1,520万円）"
    assert by(pred, "up", "3858").reason.endswith("、好材料: 上方修正")
    assert by(pred, "up", "7007").reason.startswith("【個別要因】③。r=+0.600、日中PTS 780円")
    assert by(pred, "up", "1003").reason == "【参考】条件外。r=+0.050、PTS約定なし"
    assert by(pred, "up", "1887").function == "pick_up ①③（v4）"


def test_formatters():
    assert fmt_price(578) == "578" and fmt_price(1234.0) == "1,234" and fmt_price(10.5) == "10.5"
    assert fmt_man(15_200_000) == "1,520" and fmt_man(4_999) == "0" and fmt_man(5_000) == "1"


# ---------------- 正解ラベル ----------------
def test_label(st):
    p = pd.DataFrame({"direction": ["up", "up", "up", "up", "down", "up"],
                      "code": ["A1", "A2", "A3", "A4", "B1", "C1"],
                      "stop": [578.0, 2190.0, 120.0, 120.0, 600.0, 100.0]})
    after = pd.DataFrame({
        "code": ["A1", "A2", "A3", "A4", "B1"],
        "trade_date": pd.Timestamp("2026-12-08"),
        "prev_close": [498.0, 1790.0, 100.0, 100.0, 700.0],
        "open": [500.0, 1800.0, 100.0, 100.0, 690.0],
        "high": [578.0, 2190.0, 110.0, 100.0, 700.0],
        "low": [490.0, 1790.0, 99.0, 95.0, 600.0],
        "close": [578.0, 2000.0, 101.0, 100.0, 600.0],
    })
    lab = st.label(p, after).set_index("code")
    assert list(lab.loc[["A1", "A2", "A3", "A4", "B1", "C1"], "mark"]) == ["◎", "☆", "〇", "×", "◎", "－"]
    assert lab.loc["A1", "pnl_100"] == pytest.approx(8000)
    assert lab.loc["B1", "pnl_100"] == pytest.approx(10000)      # S安は下がれば利益
    assert lab.loc["A2", "return"] == pytest.approx(2000 / 1790 - 1)
    assert bool(lab.loc["A2", "reached"]) and not bool(lab.loc["A3", "reached"])
    assert not bool(lab.loc["C1", "reached"])
    assert set(LABEL_COLUMNS) <= set(lab.reset_index().columns)


# ---------------- A の合成データを通す（合流の予行） ----------------
def test_with_synth_features(synth_features, st):
    p = st.score(st.select(synth_features.table, st.cfg), st.cfg)
    up = p.loc[p.direction == "up"]
    assert up.code.iloc[0] == "7001" and up.confidence.iloc[0] == "◎"
    for code in ("7004", "7005", "7006", "7011"):              # universe 外
        assert code not in set(p.code)
    assert len(up) == 10 and len(p.loc[p.direction == "down"]) == 10


# ---------------- 実データ: 予想記録680件（2026-10-08〜12-04） ----------------
RECORDS = FIXTURES / "records" / "予想記録.csv"


def records():
    """予想記録に r（設計書 3.2）と条件・組み合わせを付ける。r = (PTS − 基準値段) ÷ |ストップ値段 − 基準値段|。"""
    df = pd.read_csv(RECORDS, dtype=str, encoding="utf-8-sig")
    up = df["方向"] == "ストップ高"
    base = df["前日終値"].astype(float)
    stop = df["予想ストップ値段"].astype(float)
    pts = pd.to_numeric(df["PTS"], errors="coerce")
    r = (pts - base) / (stop - base).abs() * up.map({True: 1.0, False: -1.0})
    df["r"] = r.where(~df["PTS区分"].isin(["未取得", "約定なし"]), 0.0).fillna(0.0)
    df["cond"] = df["使用した関数名"].str.extract(r"pick_(?:up|down) ([①②③④]+(?:・配分)?)")[0]
    df["combo"] = df["cond"].str.replace("・配分", "", regex=False)
    df["reach"] = (up & df["結果"].str.contains("S高")) | (~up & df["結果"].str.contains("S安"))
    return df


@pytest.mark.skipif(not RECORDS.exists(), reason="予想記録が未着")
def test_records_fixture_shape():
    df = records()
    assert len(df) == 680 and df["日付"].nunique() == 34
    assert set(df["信用信頼度"]) == {"◎", "○", "△", "参考"}


@pytest.mark.skipif(not RECORDS.exists(), reason="予想記録が未着")
def test_confidence_reproduction_90pct(st):
    """工程3の完了条件: 予想記録の確度を再判定して一致率 90% 以上（条件つきの行。参考・手動追加は除く）。"""
    rec = records().dropna(subset=["cond"])
    cf = st.cfg.params["confidence"]
    got = pd.Series([confidence_of(c, r, "配分" in s, cf)
                     for c, r, s in zip(rec["combo"], rec["r"], rec["cond"])], index=rec.index)
    rate = (got == rec["信用信頼度"]).mean()
    assert len(rec) == 573
    assert rate >= 0.90, f"確度の再現率 {rate:.1%}"


@pytest.mark.skipif(not RECORDS.exists(), reason="予想記録が未着")
def test_combo_rates_match_records(st):
    """toml の組み合わせ別到達率（n≥10）が予想記録（10/9〜12/4）から数え直した値と一致する。"""
    rec = records().dropna(subset=["cond"])
    rec = rec.loc[rec["日付"] >= "2026-10-09"]
    g = rec.groupby("combo")["reach"].agg(["size", "mean"])
    for key, e in st.cfg.params["hit_rate"]["combo"].items():
        assert int(g.loc[key, "size"]) == e["n"], key
        assert round(float(g.loc[key, "mean"]), 3) == pytest.approx(e["rate"]), key


@pytest.mark.skipif(not RECORDS.exists(), reason="予想記録が未着")
def test_label_direction_matches_records(st):
    """予想記録の 的中（〇×）と S高引け・S安引け を、終値だけから label が再現する。"""
    df = records()
    up = df["方向"] == "ストップ高"
    prev = df["前日終値"].astype(float)
    close = (prev * (1 + df["騰落率"].astype(float))).round(1)
    pred = pd.DataFrame({"direction": up.map({True: "up", False: "down"}), "code": df.index.astype(str),
                         "stop": df["予想ストップ値段"].astype(float)})
    after = pd.DataFrame({"code": pred["code"], "trade_date": pd.Timestamp("2026-12-01"),
                          "prev_close": prev, "open": prev, "close": close,
                          "high": pd.concat([prev, close], axis=1).max(axis=1),
                          "low": pd.concat([prev, close], axis=1).min(axis=1)})
    lab = st.label(pred, after)
    right = lab["mark"].isin(["◎", "☆", "〇"]).values
    assert ((df["的中"] == "〇").values == right).all()
    closed = (up & (df["結果"] == "S高引け")) | (~up & df["結果"].str.endswith("S安引け"))
    # 6668（10/13）・7717（12/03）は記録の 予想ストップ値段 が終値より5円低い（記録側の基準値段のずれ）ので除く
    marks = lab.loc[closed.values, "mark"]
    assert closed.sum() == 123 and (marks != "◎").sum() <= 2


# ---------------- 同梱のプラグイン（新A・C・D・E） ----------------
@pytest.mark.parametrize("name", ["sector_strength", "short_squeeze", "lending_restricted",
                                  "prev_stop_follow"])
def test_bundled_plugins_load(name):
    fn = R.load_scorer(name)
    assert fn(pd.Series({"code": "1"}), "up", {}) == 0.0


def test_bundled_plugins_values():
    p = load_config("stop_next_day").params["scorer_params"]
    assert R.load_scorer("sector_strength")(pd.Series({"sector_rank_up": 2.0}), "up", p["sector_strength"]) == 1
    assert R.load_scorer("sector_strength")(pd.Series({"sector_rank_down": 4.0}), "down", p["sector_strength"]) == 0
    sq = R.load_scorer("short_squeeze")
    assert sq(pd.Series({"short_long_ratio": 1.5, "short_change": 100.0}), "up", p["short_squeeze"]) == 1
    assert sq(pd.Series({"short_long_ratio": 1.5, "short_change": -1.0}), "up", p["short_squeeze"]) == 0
    assert R.load_scorer("lending_restricted")(pd.Series({"lending_restricted": True}), "up", {}) == 1
    e = R.load_scorer("prev_stop_follow")
    assert e(pd.Series({"closed_stop_high": True}), "up", p["prev_stop_follow"]) == 1
    assert e(pd.Series({"touched_stop_high": True}), "down", p["prev_stop_follow"]) == 1


def test_enabled_plugins_change_order(st):
    cfg = copy.deepcopy(st.cfg)
    cfg.params["scorers"]["lending_restricted"] = 0.9
    f = sample_features()
    f.loc[f.code == "657A", "lending_restricted"] = True
    up = st.score(st.select(f, cfg), cfg).query("direction == 'up'")
    assert up.code.iloc[0] == "657A"


def test_hold_1week_template_is_not_registered():
    cfg = load_config("hold_1week")
    assert cfg.horizon_days == 5 and cfg.directions == ["up"]
    assert "hold_1week" not in available()
    with pytest.raises(StrategyNotFound):
        load_strategy("hold_1week")


def test_pts_threshold_read_from_strategy_toml():
    """夜間PTS代金100万円の閾値は stop_next_day.toml の [pts] が正（設計書 16章）。
    A は [pts] から読むように切り替え済みなので、config/features.toml には同じキーを置かない。"""
    import tomllib
    from conftest import ROOT
    with open(ROOT / "config" / "features.toml", "rb") as f:
        assert "night_value_min_yen" not in tomllib.load(f)["price"]
    assert load_config("stop_next_day").params["pts"]["night_value_min_yen"] == 1_000_000


def test_every_strategy_toml_has_pts():
    """A の features.build は strategies/<名前>.toml の [pts] を読むので、雛形にも必要。"""
    import tomllib
    from conftest import ROOT
    for p in (ROOT / "strategies").glob("*.toml"):
        with open(p, "rb") as f:
            assert "night_value_min_yen" in tomllib.load(f).get("pts", {}), p.name
