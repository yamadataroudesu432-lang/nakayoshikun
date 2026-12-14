"""文字化け対策: 書き出す CSV は UTF-8 BOM付き、Windows のバッチは UTF-8・CRLF・chcp 65001、ログは UTF-8。"""
import io
import re
import sys

import pandas as pd

from conftest import ROOT
from stoppred.core.io_utils import write_csv

BOM = b"\xef\xbb\xbf"


def test_all_csv_writes_go_through_write_csv():
    """stoppred/ の中で to_csv を直接呼ばない（BOM なしの CSV を Excel で開くと漢字が化けるため）。"""
    bad = []
    for p in (ROOT / "stoppred").rglob("*.py"):
        if p.name == "io_utils.py":
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if ".to_csv(" in line:
                bad.append(f"{p.relative_to(ROOT)}:{i}")
    assert bad == []


def test_write_csv_has_bom_and_japanese_round_trips(tmp_path):
    p = write_csv(pd.DataFrame({"銘柄名": ["トヨタ自動車"], "方向": ["S高"]}), tmp_path / "x" / "a.csv")
    b = p.read_bytes()
    assert b.startswith(BOM)
    assert "トヨタ自動車" in b.decode("utf-8-sig")


def test_config_csvs_with_kanji_have_bom():
    for p in (ROOT / "config").glob("*.csv"):
        b = p.read_bytes()
        if any(c >= 0x80 for c in b):
            assert b.startswith(BOM), f"{p.name} が BOM なし（Excel で漢字が化ける）"


def test_bat_files_are_utf8_crlf_with_chcp():
    bats = [ROOT / "setup.bat", ROOT / "main.bat", ROOT / "monitor.bat", *sorted((ROOT / "scripts").glob("*.bat"))]
    assert len(bats) >= 5
    for p in bats:
        b = p.read_bytes()
        assert not b.startswith(BOM), p.name                     # BOM があると1行目の @echo off が壊れる
        assert b"\n" not in b.replace(b"\r\n", b""), f"{p.name} に LF だけの改行がある"
        lines = b.decode("utf-8").split("\r\n")
        assert lines[0] == "@echo off" and lines[1] == "chcp 65001 >nul", p.name
        text = b.decode("utf-8")
        assert "timeout /t" not in text, p.name                   # タスク スケジューラ（画面なし）では待たない
        if p.parent.name == "scripts":
            assert "set PYTHONUTF8=1" in text, p.name
            assert '"%PYTHON%" -m stoppred' in text and not re.search(r'(?<!")%PYTHON% -m', text), p.name


def test_shell_scripts_are_lf():
    for p in [ROOT / "setup.sh", ROOT / "setup.command", ROOT / "main.sh", ROOT / "main.command",
              *(ROOT / "scripts").glob("*.sh")]:
        assert b"\r\n" not in p.read_bytes(), p.name


def test_stdout_redirected_to_cp932_is_switched_to_utf8(monkeypatch):
    """Windows で >> out\\daily.log に出すと cp932 になり、✓ が書けずに落ちる。main() は UTF-8 に切り替える。"""
    from stoppred.__main__ import _utf8_stdio
    buf = io.BytesIO()
    out = io.TextIOWrapper(buf, encoding="cp932")
    monkeypatch.setattr(sys, "stdout", out)
    _utf8_stdio()
    print("✓ 休場日カレンダー")
    sys.stdout.flush()
    assert buf.getvalue().decode("utf-8").strip() == "✓ 休場日カレンダー"
