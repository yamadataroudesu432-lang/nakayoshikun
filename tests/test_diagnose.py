"""入力ファイルの中身の判定と修復プロンプト（core/diagnose.py）。壊した見本で「何が・どこが」悪いかを言えること。"""
import json
from pathlib import Path

import pytest

from stoppred.core.diagnose import diagnose_file, diagnose_folder, failed_logicals, render_prompt, write_reports
from conftest import FIXTURES
from synth import settle

L = FIXTURES / "layouts"
DAY = "2026-12-08"


def put(tmp_path, name, data) -> Path:
    d = tmp_path / DAY
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return p


def master_lines() -> list[str]:
    return (L / "master_ok.csv").read_text(encoding="utf-8-sig").splitlines()


def kinds(d):
    return [p.kind for p in d.errors]


def test_good_file_has_no_problem(tmp_path):
    p = put(tmp_path, "jax_全銘柄_デイ.csv", "\n".join(master_lines()) + "\n")
    d = diagnose_file(p, target_date=DAY)
    assert d.logical == "limit_master"
    assert kinds(d) == ["rows"]                                 # 見本は20行（本番は全銘柄 3,000 行以上）
    good = diagnose_file(put(tmp_path, "jax_全銘柄_デイ (1).csv", "\n".join(master_lines() + master_lines()[1:] * 160)),
                         target_date=DAY, logical="limit_master")
    assert good.ok and not good.problems, good.problems
    assert write_reports([good], tmp_path / "out") == []       # 良いファイルには何も書かない


def test_empty(tmp_path):
    d = diagnose_file(put(tmp_path, "jax_全銘柄_デイ.csv", b""))
    assert kinds(d) == ["empty"] and not d.errors[0].fixable


def test_missing_column_points_to_similar_header(tmp_path):
    lines = master_lines()
    lines[0] = lines[0].replace("base_px", "基準値")
    d = diagnose_file(put(tmp_path, "jax_全銘柄_デイ.csv", "\n".join(lines) + "\n"))
    col = [p for p in d.errors if p.kind == "column"]
    assert col and "base_px" in col[0].message and "基準値" in col[0].message
    assert "止まる" in d.verdict


def test_bad_values_with_line_numbers(tmp_path):
    lines = master_lines()
    for i in (3, 4):                          # 4行目・5行目の上限値段を壊す
        c = lines[i].split(",")
        c[5] = "abc"
        lines[i] = ",".join(c)
    d = diagnose_file(put(tmp_path, "jax_全銘柄_デイ.csv", "\n".join(lines) + "\n"))
    v = [p for p in d.errors if p.kind == "value"][0]
    assert "4行目" in v.where and "5行目" in v.where
    assert any("abc" in s for s in v.samples)


def test_truncated_last_line(tmp_path):
    text = "\n".join(master_lines())
    d = diagnose_file(put(tmp_path, "jax_全銘柄_デイ.csv", text[:-6]))
    t = [p for p in d.errors if p.kind == "truncated"]
    assert t and "最終行" in t[0].where and not t[0].fixable


def test_mixed_encoding(tmp_path):
    lines = [ln.encode("utf-8") for ln in master_lines()]
    lines[6] = lines[6].decode("utf-8").encode("cp932")
    d = diagnose_file(put(tmp_path, "jax_全銘柄_デイ.csv", b"\n".join(lines) + b"\n"))
    e = [p for p in d.errors if p.kind == "encoding"][0]
    assert "7行目" in e.where and "混ざっている" in e.message
    assert any("銘柄" in s for s in e.samples)                # Shift_JIS として読んだ正しい文字も見せる


def test_html_saved_as_excel(tmp_path):
    d = diagnose_file(put(tmp_path, "jpx_空売り規制_トリガー抵触.xlsx", "<!DOCTYPE html><html>503</html>"))
    assert kinds(d) == ["format"] and "HTML" in d.errors[0].message


def test_tab_separated(tmp_path):
    text = "\n".join(ln.replace(",", "\t") for ln in master_lines()) + "\n"
    d = diagnose_file(put(tmp_path, "jax_全銘柄_デイ.csv", text))
    assert any("タブ" in p.message for p in d.errors)


def test_json_broken_and_truncated(tmp_path):
    ok = {"section1": {"data": {"1301/T": {"ZXD": "2026/12/07", "DPP": "1,234", "PRP": "1,200",
                                            "DHP": "1,240", "DLP": "1,190"}}}}
    good = put(tmp_path, "JPX株価_1301.json", json.dumps(ok))
    cut = put(tmp_path, "JPX株価_1302.json", json.dumps(ok)[:-10])
    bad = put(tmp_path, "JPX株価_1303.json", json.dumps(ok).replace('"DPP"', '"DPP" 1'))
    assert diagnose_file(good, target_date=DAY).ok
    assert kinds(diagnose_file(cut)) == ["truncated"]
    d = diagnose_file(bad)
    assert kinds(d) == ["json"] and "1行目" in d.errors[0].where


def test_prompt_is_self_contained(tmp_path):
    lines = master_lines()
    lines[0] = lines[0].replace("base_px", "基準値")
    p = put(tmp_path, "jax_全銘柄_デイ.csv", "\n".join(lines) + "\n")
    d = diagnose_file(p, target_date=DAY)
    text = render_prompt(d)
    for must in ("jax_全銘柄_デイ.csv", "正しい形", "base_px / 基準値段", "見つかった問題", "1行目",
                 "直すときの決まり", "返してほしいもの", lines[1]):
        assert must in text, must
    paths = write_reports([d], tmp_path / "out", raw_dir=p.parent)
    assert [x.name for x in paths] == ["修復プロンプト_jax_全銘柄_デイ.csv.md", "一覧.md"]
    assert paths[0].read_bytes().startswith(b"\xef\xbb\xbf")     # メモ帳・Excel でも化けない


def test_folder_only_given_logicals(tmp_path):
    put(tmp_path, "jax_全銘柄_デイ.csv", b"")
    put(tmp_path, "_READY", b"")
    put(tmp_path, "pts_FSA四本値_夜.csv", b"")
    ds = diagnose_folder(tmp_path / DAY, root=Path(__file__).resolve().parents[1], logicals=["limit_master"])
    assert [d.path.name for d in ds] == ["jax_全銘柄_デイ.csv"]


@pytest.mark.parametrize("error,gates,want", [
    ({"exit_code": 5, "logical": "limit_master"}, None, ["limit_master"]),
    ({"exit_code": 3, "logical": None}, None, []),
    (None, [{"name": "layout:halt", "status": "warn", "detail": ""},
            {"name": "substitute:pts_night", "status": "warn", "detail": "ファイルなし → …"},
            {"name": "substitute:pts_day", "status": "warn", "detail": "読めない（…）"}], ["halt", "pts_day"]),
    (None, [{"name": "material_coverage", "status": "ok", "detail": ""}], []),
])
def test_failed_logicals(error, gates, want):
    assert failed_logicals(error, gates) == want


def test_predict_writes_repair_prompt_only_when_broken(tmp_path, synth_raw):
    from stoppred.api import run_predict
    out = tmp_path / "out"
    res = run_predict(DAY, raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "hist")
    assert res.exit_code in (0, 4)
    assert not (out / "errors").exists()                        # うまく読めた日は何も書かない・読み直さない
    m = synth_raw / "jax_全銘柄_デイ.csv"
    m.write_text(m.read_text(encoding="utf-8-sig").replace("base_px", "基準値", 1), encoding="utf-8")
    for p in synth_raw.glob("jax_全銘柄_デイ (*).csv"):          # 同じ中身の写しも壊す
        p.write_text(m.read_text(encoding="utf-8"), encoding="utf-8")
    settle(synth_raw)
    res = run_predict(DAY, raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "hist")
    assert res.exit_code in (0, 4)                              # 値幅表は計算で代用して続ける（loaders/limit_calc.py）
    files = sorted(p.name for p in (out / "errors" / DAY).iterdir())
    assert "一覧.md" in files and any(f.startswith("修復プロンプト_jax_全銘柄_デイ") for f in files)
    assert any("修復プロンプト" in w for w in res.context.warnings)
