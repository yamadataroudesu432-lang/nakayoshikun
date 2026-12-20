"""抽出ロイド君1号 取得一覧 2026-12-17 版（main 9da79ad、docs/抽出ロイド君1号_取得一覧_2026-12-17.md）との突き合わせ。

12/16 版（tests/test_extractor_list_1216.py）と同じ確かめ方を、12/17 版の台帳でもう一度流す。
12/17 版で増えたのは EDINET（edinet）・e-Stat（estat）・Hyperliquid（hyperliquid）の3モードと、
JPX詳細_基本情報の列（英文商号・株主名簿管理人など）。仲良し君は3モードのどれも予想の入力にしない。
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "抽出ロイド君1号_取得一覧_2026-12-17.md"

_spec = importlib.util.spec_from_file_location("_list_1216", Path(__file__).with_name("test_extractor_list_1216.py"))
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)
B.LEDGER = LEDGER                       # 12/16 版の確かめ方を、12/17 版の台帳で流す

NEW_MODES = ("edinet", "estat", "hyperliquid")


def test_ledger_is_the_1217_version():
    text = LEDGER.read_text(encoding="utf-8")
    assert "9da79ad" in text
    modes = [m for m in B._ledger() if re.fullmatch(r"[a-z_]+", m)]
    assert len(modes) == 59                                   # 取得モード 59 個（12/16 版の 56 ＋ 3）
    assert set(NEW_MODES) <= set(modes)


def test_every_raw_name_still_hits_one_input_and_the_right_one():
    B.test_every_raw_name_in_the_ledger_hits_one_input_and_the_right_one()


def test_new_modes_are_not_read_as_any_input():
    """EDINET・e-Stat・Hyperliquid の原本・表は、仲良し君のどの入力にも当たらない（取り違えない）。"""
    from stoppred.core.discover import _match, load_sources
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    names = [n for n, _ in B._raw_names() if n.split("_")[0] in NEW_MODES]
    names += [f"抽出roid君1号_{m}_20261217_173000.xlsx" for m in NEW_MODES]
    assert len(names) > 3
    hits = {n: [k for k, s in sources.items() if any(_match(n, p) for p in s.patterns)] for n in names}
    assert {n: h for n, h in hits.items() if h} == {}


def test_basic_info_still_has_the_columns_reference_reads():
    """JPX詳細_基本情報 は列が増えたが、参照表（core/reference.py）が読む列は残っている。"""
    cols = B._ledger()["jpxdetail"]["JPX詳細_基本情報"].split(" / ")
    for c in ("証券コード", "銘柄名", "市場区分", "業種"):
        assert c in cols


def test_columns_of_the_ledger_meet_the_required_columns():
    for args in [("quote_today", "jpxquote", "JPX株価_現在値"), ("disclosure", "jpxdetail", "JPX詳細_適時開示"),
                 ("limit_master", "jax", "JAX_全銘柄_デイ"), ("pts_night", "jpts", "Japannext_2026-12-14_FSA四本値_夜"),
                 ("pts_day", "jpts", "Japannext_2026-12-15_FSA四本値_昼"), ("halt", "jpx", "売買停止情報_1")]:
        B.test_columns_of_the_ledger_meet_the_required_columns(*args)


def test_autosub_does_not_take_a_different_table_of_the_ledger():
    B.test_autosub_does_not_take_a_different_table_of_the_ledger()


def test_predict_type_data_is_not_met_by_lookalike_files():
    B.test_predict_type_data_is_not_met_by_lookalike_files()


def test_edinet_meets_only_the_mass_holding_need():
    """EDINET の大量保有のシートは、予想タイプの「大量保有報告」（L7 は任意・G4）にだけ当たる。中身も大量保有報告なので正しい。"""
    names = [n for n, _ in B._raw_names() if n.startswith(NEW_MODES)]
    got = {f"{tid} {n['label']}": sorted(B._hits(n, names)) for tid, n in B._file_needs()}
    met = {k: v for k, v in got.items() if v}
    assert set(met) == {"L7 大量保有報告（EDINET）", "G4 大量保有報告"}, met
