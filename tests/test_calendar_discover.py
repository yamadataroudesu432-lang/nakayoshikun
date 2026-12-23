"""工程1: 休場日・営業日・入力探索（設計書 8章 工程1の完了条件）。"""
from datetime import date

import pytest

from stoppred.contracts import EXIT_HOLIDAY, EXIT_MISSING_INPUT, HolidayError, MissingInputError
from stoppred.core.calendar import Calendar
from stoppred.core.discover import discover


@pytest.fixture
def cal():
    return Calendar.load()


def test_weekend_and_holiday(cal):
    assert not cal.is_business_day("2026-12-05")          # 土
    assert not cal.is_business_day("2026-12-31")          # 年末休業
    assert not cal.is_business_day("2027-01-01")
    assert cal.is_business_day("2026-12-07")
    with pytest.raises(HolidayError) as e:
        cal.require_business_day("2026-12-06")
    assert e.value.exit_code == EXIT_HOLIDAY == 3


def test_prev_next(cal):
    assert cal.prev_business_day("2026-12-07") == date(2026, 12, 4)     # 月 → 金
    assert cal.next_business_day("2026-12-30") == date(2027, 1, 4)
    assert cal.prev_business_day("2026-05-07") == date(2026, 5, 1)      # GW
    assert cal.count_business_days("2026-12-01", "2026-12-08") == 5


def test_uncovered_year(cal):
    with pytest.raises(ValueError):
        cal.is_business_day("2030-01-07")


def test_discover_ready_and_dedupe(synth_raw):
    inv = discover(synth_raw)
    assert len(inv.get("quote_today")) == 4                 # multi（2分割×2日）
    assert [f.name for f in inv.get("limit_master")] == ["jax_全銘柄_デイ.csv"]
    assert len(inv.duplicates) == 1                          # md5 一致の再送
    assert any("売買代金ランキング" in f.name for f in inv.ignored)
    assert inv.missing_required() == []
    lines = inv.summary_lines()
    assert any(l.startswith("✓ quote_today") for l in lines)
    assert any(l.startswith("⚠ halt") for l in lines)


def test_discover_without_ready(tmp_path):
    from synth import make_raw
    raw = make_raw(tmp_path / "r", ready=False)
    with pytest.raises(MissingInputError) as e:
        discover(raw)
    assert e.value.exit_code == EXIT_MISSING_INPUT


def test_missing_required_file(tmp_path):
    from synth import make_raw
    from stoppred.features import build
    raw = make_raw(tmp_path / "r")
    for p in raw.glob("*FSA四本値_夜*.csv"):          # 値幅表は無くても計算で代用する（tests/test_limit_calc.py）
        p.unlink()
    with pytest.raises(MissingInputError) as e:
        build("2026-12-08", raw, history_dir=tmp_path / "h")
    assert "pts_night" in str(e.value)


def test_holiday_exit3(tmp_path):
    from stoppred.features import build
    with pytest.raises(HolidayError):
        build("2026-12-05", tmp_path)


def test_dedupe_per_source_keeps_master_when_ignored_file_has_same_content(tmp_path):
    """11/19 の実例: 夜に取った jax_JAX_全銘柄_デイ__193521_….csv と、（当時は無視リストだった）
    jax_JAX_全銘柄_ナイト.csv（短い名前）が同じ中身。デイのマスターが消えてはいけない。"""
    from stoppred.core.discover import discover
    from conftest import ROOT
    body = b"id,symbol,base_px\n1,1301,100\n"
    (tmp_path / "jax_JAX_全銘柄_ナイト.csv").write_bytes(body)
    (tmp_path / "jax_JAX_全銘柄_デイ__193521_f527f57f.csv").write_bytes(body)
    inv = discover(tmp_path, ROOT / "config" / "sources.toml", require_ready=False)
    assert [f.name for f in inv.get("limit_master")] == ["jax_JAX_全銘柄_デイ__193521_f527f57f.csv"]
