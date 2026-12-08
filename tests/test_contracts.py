"""特徴量の表が contracts.py の列定義どおりか（A → B の約束）＋合成データでの中身。"""
import json
from pathlib import Path

import pandas as pd
import pytest

from stoppred.contracts import (CONTRACT_VERSION, FEATURE_COLUMN_NAMES, FeatureSet,
                                validate_features)


def test_feature_set_shape(synth_features):
    fs = synth_features
    assert isinstance(fs, FeatureSet) and fs.contract_version == CONTRACT_VERSION
    assert tuple(fs.table.columns) == FEATURE_COLUMN_NAMES
    validate_features(fs.table)
    assert fs.target_date == "2026-12-08" and fs.trade_date == "2026-12-07"
    for k in ("files", "gates", "universe_count", "material_coverage", "material_incomplete"):
        assert k in fs.meta


def test_deterministic(synth_raw, tmp_path):
    from stoppred.features import build
    a = build("2026-12-08", synth_raw, history_dir=tmp_path / "h1").table
    b = build("2026-12-08", synth_raw, history_dir=tmp_path / "h2").table
    pd.testing.assert_frame_equal(a, b)


def row(fs, code):
    return fs.table.set_index("code").loc[code]


def test_planted_rows(synth_features):
    fs = synth_features
    r = row(fs, "7001")
    assert r.closed_stop_high and r.pts_session == "night" and r.r_up == pytest.approx(1.0)
    assert r.pts_night_value == 15_200_000 and r.in_universe
    assert row(fs, "7002").touched_stop_high and not row(fs, "7002").closed_stop_high
    r3 = row(fs, "7003")
    assert r3.short_sale_trigger and r3.short_sale_source == "jax_night" and r3.r_down > 0.5
    assert row(fs, "7004").exclude_reason == "市場区分"
    assert row(fs, "7005").exclude_reason.startswith("基準値段")
    r285 = row(fs, "285A")
    assert r285.material_good and "上方修正" in r285.material_text and r285.in_universe
    assert row(fs, "7006").tob and row(fs, "7006").exclude_reason == "TOB発表済み"
    r7 = row(fs, "7007")
    assert r7.pts_session == "day" and r7.pts_price == 760 and r7.pts_night_value == 500_000
    r8 = row(fs, "7008")
    assert r8.allocation_high and r8.closed_stop_high
    r9 = row(fs, "7009")
    assert not r9.pts_traded and r9.r_up == 0 and r9.r_down == 0          # E14
    assert not row(fs, "7010").short_sale_trigger                         # 08:20 繰越
    assert row(fs, "7011").exclude_reason.startswith("上場")
    assert row(fs, "7001").sector_rank_up == 1                            # 情報・通信業が最強
    assert fs.meta["material_incomplete"]                                 # E19
    assert any("材料判定不完全" in w for w in fs.warnings)


def test_universe_count(synth_features):
    t = synth_features.table
    assert synth_features.meta["universe_count"] == int(t.in_universe.sum())
    assert (t.loc[t.in_universe, "base_px"] >= 100).all()


def test_labels_for_judge(synth_raw):
    from stoppred.features import load_labels
    lab = load_labels("2026-12-08", synth_raw)
    assert len(lab) > 3000
    assert (lab["trade_date"] == pd.Timestamp("2026-12-08")).all()
    m = pd.read_csv(synth_raw / "jax_全銘柄_デイ.csv", dtype={"symbol": str}).set_index("symbol")
    assert lab.set_index("code").loc["7001", "prev_close"] == m.loc["7001", "base_px"]


def test_schema_json_parses():
    p = Path(__file__).resolve().parents[1] / "schemas" / "predict.schema.json"
    s = json.loads(p.read_text(encoding="utf-8"))
    assert s["properties"]["schema_version"]["const"] == "1.0"
