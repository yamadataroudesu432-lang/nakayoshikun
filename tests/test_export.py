"""予想で使ったデータのダウンロード（stoppred/export.py・python -m stoppred export）。"""
import csv
import json
import shutil
from datetime import datetime

import pytest
from openpyxl import load_workbook

from conftest import ROOT
from stoppred import export as ex
from stoppred.__main__ import main


@pytest.fixture
def done(tmp_path):
    """合成データで予想と答え合わせまで流した repo（config・strategies は本物を写す）。"""
    from synth import make_raw
    from stoppred.api import run_predict
    from stoppred.evaluate.judge import run_judge
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "config", root / "config")
    shutil.copytree(ROOT / "strategies", root / "strategies")
    shutil.copytree(ROOT / "schemas", root / "schemas")
    (root / "config" / "export.local.toml").unlink(missing_ok=True)
    raw = make_raw(root / "data" / "raw" / "2026-12-08", with_result_quote=True)
    run_predict("2026-12-08", raw_dir=raw, root=root)
    run_judge("2026-12-08", raw_dir=raw, root=root)
    return root


NOW = datetime(2026, 12, 8, 7, 0, 0)


def test_items_from_json_do_not_read_inputs(done, monkeypatch):
    """predict.json / judge.json だけで作れる項目は入力を読み直さない（軽い）。"""
    import stoppred.features as F
    monkeypatch.setattr(F, "build", lambda *a, **k: pytest.fail("入力を読んだ"))
    res = ex.export("2026-12-08", ["prediction", "judge", "overview"], ["xlsx"], root=done, now=NOW, log=lambda s: None)
    assert [n for n, _ in res.done] == ["予想結果", "答え合わせ", "予想の概要"]
    wb = load_workbook(res.written[0], read_only=True)
    assert wb.sheetnames == ["予想結果", "答え合わせ", "予想の概要", "説明"]
    head = next(wb["予想結果"].iter_rows(values_only=True))
    assert head[:4] == ("区分", "順位", "コード", "銘柄名")          # outputs.toml の表示名
    rows = list(wb["予想結果"].iter_rows(min_row=2, values_only=True))
    assert {r[0] for r in rows} == {"S高", "S安"}
    assert "結果" in next(wb["答え合わせ"].iter_rows(values_only=True))


def test_bulk_xlsx_and_csv(done):
    res = ex.export("2026-12-08", None, ["xlsx", "csv"], root=done, now=NOW, log=lambda s: None)
    out = done / "out" / "2026-12-08" / "stop_next_day" / "export"
    xlsx = out / "予想データ_2026-12-08_stop_next_day_070000.xlsx"
    assert res.written[0] == xlsx and not res.skipped
    wb = load_workbook(xlsx, read_only=True)
    assert len(wb.sheetnames) == len(ex.DAY_KEYS) + 1 and wb.sheetnames[-1] == "説明"   # 一括は予想タイプ（全期間）を含めない
    feat = list(wb["特徴量（全銘柄）"].iter_rows(values_only=True))
    assert feat[0][0] == "code" and len(feat) > 1000
    csvs = sorted((out / "予想データ_2026-12-08_stop_next_day_070000").glob("*.csv"))
    assert len(csvs) == len(ex.DAY_KEYS)
    raw = csvs[0].read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                       # BOM つき（Excel で文字化けしない）
    with open(csvs[0], encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][:3] == ["区分", "順位", "コード"] and len(rows) == 21


def test_missing_items_are_skipped_and_listed(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "config", root / "config")
    shutil.copytree(ROOT / "strategies", root / "strategies")
    res = ex.export("2026-12-08", ["prediction", "features"], ["csv"], root=root, now=NOW, log=lambda s: None)
    assert not res.done and [n for n, _ in res.skipped] == ["予想結果", "特徴量（全銘柄）"]
    av = {it.key: ok for it, ok, _ in ex.available("2026-12-08", root=root)}
    assert not any(v for k, v in av.items() if k != "ptypes_catalog")   # 一覧（設定ファイル）だけはいつも出せる
    with pytest.raises(ValueError):
        ex.export("2026-12-08", ["nope"], ["csv"], root=root)


def test_sheet_split_and_names(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(write_only=True)
    used: set[str] = set()
    n = ex._xlsx_sheets(wb, "特徴量", ["a"], ([i] for i in range(5)), used, max_rows=3)
    assert n == 5 and used == {"特徴量", "特徴量_2", "特徴量_3"}
    wb.save(tmp_path / "x.xlsx")
    assert [len(list(s.iter_rows())) for s in load_workbook(tmp_path / "x.xlsx", read_only=True)] == [3, 3, 2]
    assert ex.sheet_name("a/b[c]" + "x" * 40, set()) == ("a_b_c_" + "x" * 40)[:31]


def test_settings_are_saved(tmp_path):
    (tmp_path / "config").mkdir()
    ex.save_settings(tmp_path, formats=["csv"], items=["features", "bogus"], open_after=False)
    s = ex.load_settings(tmp_path)
    assert s["formats"] == ["csv"] and s["items"] == ["features"] and s["open_after"] is False


def test_cli(done, capsys):
    assert main(["export", "--date", "2026-12-08", "--root", str(done), "--list"]) == 0
    assert "features" in capsys.readouterr().out
    assert main(["export", "--date", "2026-12-08", "--root", str(done), "--items", "prediction,warnings",
                 "--format", "csv"]) == 0
    out = capsys.readouterr().out
    assert "予想結果" in out and ".csv" in out


def test_gui_step():
    from datetime import date
    from stoppred.gui import state as S
    st = S.export_step(date(2026, 12, 8), "stop_next_day", None, ["xlsx", "csv"])
    assert st.args[:5] == ("export", "--date", "2026-12-08", "--strategy", "stop_next_day")
    assert "--all" in st.args and "xlsx,csv" in st.args
    st = S.export_step(date(2026, 12, 8), "stop_next_day", ["prediction"], ["csv"])
    assert ("--items", "prediction") == st.args[5:7]


def test_predict_types_items(tmp_path):
    """予想タイプの集計・明細・一覧（管理用）を選んで書き出せる。"""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "config", root / "config")
    shutil.copytree(ROOT / "strategies", root / "strategies")
    res = ex.export("2026-12-08", ["ptypes_catalog", "ptypes_summary", "ptypes_detail"], ["xlsx"], root=root,
                    now=NOW, log=lambda s: None)
    names = [n for n, _ in res.done]
    assert names == ["予想タイプの集計", "予想タイプの一覧"]                # 明細は記録が無いのでとばす
    assert [n for n, _ in res.skipped] == ["予想タイプの明細"]
    wb = load_workbook(res.written[0], read_only=True)
    cat = list(wb["予想タイプの一覧"].iter_rows(values_only=True))
    assert cat[0][:3] == ("区分", "番号", "予想タイプ・ジャンル") and len(cat) == 1 + 27 + 11
    summ = list(wb["予想タイプの集計"].iter_rows(values_only=True))
    assert "的中率（直近20回）" in summ[0] and "到達率（引け）" in summ[0]
