"""工程2: レイアウト検証（設計書 14章）。崩れた見本で必ず止まること。"""
from dataclasses import replace

import pandas as pd
import pytest

from stoppred.contracts import EXIT_LAYOUT, LayoutError
from stoppred.core.io_utils import read_csv_raw
from stoppred.core.layout import LayoutHistory, apply_layout, load_layout
from conftest import FIXTURES

L = FIXTURES / "layouts"


def spec(name):
    return replace(load_layout(name), min_rows=0)


def run(fname, layout="limit_master", **kw):
    raw, _ = read_csv_raw(L / fname)
    return apply_layout(raw, spec(layout), logical=layout, file=fname, **kw)


@pytest.mark.parametrize("fname", ["master_ok.csv", "master_swapped.csv", "master_blank_rows.csv",
                                   "master_two_meta_rows.csv", "master_cp932.csv"])
def test_readable(fname):
    res = run(fname)
    df = res.df
    assert len(df) == 20
    assert df["code"].tolist()[:4] == ["1301", "1332", "285A", "657A"]   # 英字コードが残る
    assert (df["max_px"] > df["base_px"]).all()


def test_swapped_same_values():
    a, b = run("master_ok.csv").df, run("master_swapped.csv").df
    assert a[["code", "base_px", "max_px", "min_px"]].equals(b[["code", "base_px", "max_px", "min_px"]])
    assert run("master_ok.csv").fingerprint != run("master_swapped.csv").fingerprint


@pytest.mark.parametrize("fname,col", [
    ("master_renamed.csv", "base_px"),            # L2
    ("master_code_is_price.csv", "code"),         # L4
    ("master_max_min_swapped.csv", "max_px"),     # L6
    ("master_no_header.csv", None),               # L3
    ("master_numeric_header.csv", None),          # L3（推測しない）
])
def test_must_stop(fname, col):
    with pytest.raises(LayoutError) as e:
        run(fname)
    assert e.value.exit_code == EXIT_LAYOUT == 5
    if col:
        assert col in (e.value.column or "")


def test_quote_e11_stops():
    run("quote_ok.csv", layout="quote_today")
    with pytest.raises(LayoutError) as e:
        run("quote_prev_is_today.csv", layout="quote_today")
    assert "検算" in str(e.value)


def test_row_count_l5():
    raw, _ = read_csv_raw(L / "master_ok.csv")
    s = spec("limit_master")
    res = apply_layout(raw, s, logical="m", file="f", prev_rows=30)       # 20/30 = 67% → 警告
    assert any("行数" in w for w in res.warnings)
    with pytest.raises(LayoutError):
        apply_layout(raw, s, logical="m", file="f", prev_rows=100)        # 20% → 停止
    with pytest.raises(LayoutError):
        apply_layout(raw, replace(s, min_rows=1000), logical="m", file="f")


def test_known_code_ratio_e05():
    raw, _ = read_csv_raw(L / "master_ok.csv")
    with pytest.raises(LayoutError):
        apply_layout(raw, spec("limit_master"), logical="m", file="f", known_codes={"1301"})


def _short_list(codes):
    head = pd.DataFrame([["銘柄コード", "トリガー抵触時刻"], ["Code of Stock", "Time"]])
    return pd.concat([head, pd.DataFrame([[c, "9:00:00"] for c in codes])], ignore_index=True)


def test_known_code_short_list_foreign_stock():
    """数件しか無い一覧に JAX に無い外国株が載る日（2026-12-21 は 9 銘柄のうち 9399）は止めない（KI-45）。"""
    s = spec("short_sale_jpx")
    known = {str(c) for c in range(1301, 1309)}
    res = apply_layout(_short_list(sorted(known) + ["9399"]), s, logical="short_sale_jpx", file="f", known_codes=known)
    assert len(res.df) == 9 and "9399" in set(res.df["code"])
    assert any("9399" in w for w in res.warnings)
    # 知らない銘柄が多ければ、これまでどおりコード列の破損として止める
    with pytest.raises(LayoutError, match="コード列の破損"):
        apply_layout(_short_list(sorted(known) + ["9397", "9398", "9399"]), s, logical="short_sale_jpx", file="f",
                     known_codes=known)
    # 許す数を書いていない一覧は、1銘柄でも下限を割れば止まる
    with pytest.raises(LayoutError, match="コード列の破損"):
        apply_layout(_short_list(sorted(known) + ["9399"]), replace(s, unknown_codes_ok=0), logical="x", file="f",
                     known_codes=known)


def test_fingerprint_history(tmp_path):
    h = LayoutHistory(tmp_path / "layouts.json")
    assert h.record("limit_master", "2026-12-07", run("master_ok.csv")) is None
    diff = h.record("limit_master", "2026-12-08", run("master_swapped.csv"))
    assert diff and "並び" in diff
    h.save()
    h2 = LayoutHistory(tmp_path / "layouts.json")
    assert h2.prev("limit_master", before="2026-12-09")["date"] == "2026-12-08"


def test_all_layout_files_parse():
    from stoppred.core.layout import DEFAULT_LAYOUT_DIR
    names = [p.stem for p in DEFAULT_LAYOUT_DIR.glob("*.toml")]
    assert len(names) >= 19
    for n in names:
        s = load_layout(n)
        assert s.required_columns, n


def test_sources_point_to_existing_layouts_and_loaders():
    import importlib
    from stoppred.core.discover import load_sources
    from stoppred.core.layout import DEFAULT_LAYOUT_DIR
    sources, _ = load_sources()
    for k, s in sources.items():
        assert (DEFAULT_LAYOUT_DIR / f"{s.layout}.toml").exists(), k
        importlib.import_module(f"stoppred.loaders.{s.loader}")
