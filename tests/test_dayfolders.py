"""抽出ロイド君の data・output の日付フォルダから読む（core/dayfolders.py）・予想の前の確認（daycheck）。

取得記録（output/manifest）が無い抽出ロイド君でも、data/<日付>/ と output/raw/<日付>/ に置かれたファイルから
data/raw/<予想日>/ を作れるか。フォルダ名の日付の揺れ（2026-12-07・20261208・2026年12月8日）を読めるか。
当日 08:30 より後に保存したもの（答え）は使わないか。足りないデータのファイル名が出るか。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred.collect import run_collect
from stoppred.core import dayfolders as F

T = "2026-12-08"           # 予想日（火）
D = "2026-12-07"           # 前営業日（月）


def _ts(s: str) -> float:
    return datetime.fromisoformat(s).timestamp()


def _put(src: Path, dst: Path, saved: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    os.utime(dst, (_ts(saved), _ts(saved)))


@pytest.fixture
def world(tmp_path):
    """manifest の無い抽出ロイド君。D の分は data/20261207/（大引け後）、T の朝の分は output/raw/2026年12月8日/。"""
    from synth import make_raw
    hand = make_raw(tmp_path / "hand" / T, with_result_quote=False)
    home = tmp_path / "extractor"
    out = home / "output"
    out.mkdir(parents=True)
    for f in sorted(hand.iterdir()):
        n = f.name
        if n == "_READY":
            continue
        if n.startswith("pts_") or "ナイト" in n:
            _put(f, out / "raw" / "2026年12月8日" / n, f"{T}T05:40:00")
        else:
            _put(f, home / "data" / "20261207" / n, f"{D}T17:36:00")
    # 当日の大引け後（答え）。使ってはいけない
    _put(hand / "jpx_制限値幅_該当銘柄.csv", out / "raw" / "2026年12月8日" / "jpx_制限値幅_該当銘柄__191500_abcdef12.csv",
         f"{T}T19:15:00")
    # 関係ない日のフォルダ（読まない）
    _put(hand / "jpx_制限値幅_該当銘柄.csv", home / "data" / "2026-12-01" / "jpx_制限値幅_該当銘柄.csv",
         "2026-12-01T17:00:00")
    root = tmp_path / "repo"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", "logs",
                                                              "__pycache__", "*.egg-info"))
    return {"root": root, "home": home, "out": out, "hand": hand}


def test_scan_reads_any_date_style(tmp_path):
    for name in ("2026-12-13", "20261212", "2026年12月11日", "令和8年12月10日"):
        (tmp_path / "data" / name).mkdir(parents=True)
    (tmp_path / "output" / "raw" / "2026" / "12" / "09").mkdir(parents=True)
    (tmp_path / "output" / "manifest").mkdir(parents=True)
    (tmp_path / "data" / "2026_12_08.zip").write_bytes(b"PK")
    found = F.scan(tmp_path, ["data", "output"], ref=date(2026, 12, 13))
    assert set(found) == {date(2026, 12, d) for d in (8, 9, 10, 11, 12, 13)}
    assert found[date(2026, 12, 8)][0].is_zip
    assert found[date(2026, 12, 9)][0].base == "output"


def test_collect_reads_date_and_output_folders(world):
    res = run_collect(T, root=world["root"], extractor_out=world["out"], now=datetime(2026, 12, 8, 6, 0))
    raw = world["root"] / "data" / "raw" / T
    names = {p.name for p in raw.iterdir()}
    want = {p.name for p in world["hand"].iterdir() if p.name != "_READY" and not p.name.startswith("jpx_売買代金")}
    assert want <= names, want - names
    assert not any("191500" in n for n in names)           # T 08:30 より後の保存は使わない
    assert not any(n.startswith("jpx_売買代金") for n in names)   # 予想に使わないファイルは持ち込まない
    assert res.exit_code == 0 and res.ready and not res.missing, res.lines()
    text = "\n".join(res.lines())
    assert "前日（前営業日） 2026-12-07" in text and "当日 2026-12-08" in text
    assert "答えが混ざるため" in text
    # もう一度押しても同じ（大きさと更新時刻が同じものはコピーし直さない）
    before = {p.name: p.stat().st_mtime_ns for p in raw.iterdir() if p.is_file()}
    res2 = run_collect(T, root=world["root"], extractor_out=world["out"], now=datetime(2026, 12, 8, 6, 5))
    assert res2.exit_code == 0
    after = {p.name: p.stat().st_mtime_ns for p in raw.iterdir() if p.is_file()}
    assert {k: v for k, v in after.items() if not k.startswith(("collect", "_"))} == \
        {k: v for k, v in before.items() if not k.startswith(("collect", "_"))}


def test_collect_does_not_accept_short_sale_of_another_day(world):
    """空売り規制の冊が別の日のシートだけなら「そろった」にせず、足りないものとして取り直しに回す（12/28 実機）。"""
    import pandas as pd
    from stoppred import gapfill as G
    from stoppred.collect import load_collect_config
    f = world["home"] / "data" / "20261207" / "jpx_空売り規制_トリガー抵触.xlsx"
    with pd.ExcelWriter(f) as w:
        pd.DataFrame({"コード": ["7003"], "抵触時刻": ["10:05:00"]}).to_excel(w, sheet_name="1204", index=False)
    os.utime(f, (_ts(f"{D}T17:36:00"),) * 2)
    res = run_collect(T, root=world["root"], extractor_out=world["out"], now=datetime(2026, 12, 8, 6, 0))
    assert res.missing == ["short_sale_jpx"] and not res.ready and res.exit_code != 0, res.lines()
    assert "1207" in "\n".join(res.warnings) and "1204" in "\n".join(res.warnings)
    parts = G.plan(res.missing, [], "predict", load_collect_config(world["root"]))
    assert [(p.parent, p.children) for p in parts] == [("batch_stop_pre", ["jpx"])]


def test_folders_can_be_turned_off(world):
    local = world["root"] / "config" / "collect.local.toml"
    local.write_text("[folders]\nenabled = false\n", encoding="utf-8")
    res = run_collect(T, root=world["root"], extractor_out=world["out"], now=datetime(2026, 12, 8, 6, 0))
    assert res.exit_code != 0 and not res.folder_lines


def test_daycheck_shows_missing_file_names(world):
    run_collect(T, root=world["root"], extractor_out=world["out"], now=datetime(2026, 12, 8, 6, 0))
    raw = world["root"] / "data" / "raw" / T
    for p in raw.glob("pts_*夜*"):
        p.unlink()
    cfg = world["root"] / "config" / "collect.local.toml"
    cfg.write_text(f'extractor_out = "{world["out"].as_posix()}"\n', encoding="utf-8")
    dc = F.check_days(world["root"], date(2026, 12, 8))
    text = "\n".join(dc.lines())
    assert not dc.ok
    assert "✓ 前日（前営業日） 2026-12-07" in text and "✓ 当日 2026-12-08" in text
    assert "ファイル名: pts_Japannext_2026-12-07_FSA四本値_夜.csv" in text    # <相場日> は D に置き換える
    # D のフォルダが無いとき
    shutil.rmtree(world["home"] / "data" / "20261207")
    dc = F.check_days(world["root"], date(2026, 12, 8))
    assert any(not x["found"] and x["day"] == D for x in dc.days) or \
        any("入力フォルダの" in w for x in dc.days for w in x["where"])


def test_daycheck_cli(world):
    run_collect(T, root=world["root"], extractor_out=world["out"], now=datetime(2026, 12, 8, 6, 0))
    (world["root"] / "config" / "collect.local.toml").write_text(
        f'extractor_out = "{world["out"].as_posix()}"\n', encoding="utf-8")
    p = subprocess.run([sys.executable, "-m", "stoppred", "daycheck", "--date", T, "--root", str(world["root"])],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONUTF8": "1"})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "予想の前の確認" in p.stdout and "必須の入力はそろっている" in p.stdout and "ファイル名:" in p.stdout


def test_settings_save_folders_switches(tmp_path):
    from stoppred import extractor as X
    from stoppred.collect import load_collect_config
    root = tmp_path / "r"
    (root / "config").mkdir(parents=True)
    (root / "config" / "collect.toml").write_bytes((ROOT / "config" / "collect.toml").read_bytes())
    X.save_settings(root, use_extractor=True, folders={"enabled": False, "daycheck": True})
    fc = F.folders_config(load_collect_config(root))
    assert fc == {"enabled": False, "dirs": ["data", "output"], "max_depth": 4, "daycheck": True}
    X.save_settings(root, auto_extract=True)                             # ほかの項目を保存しても消えない
    assert F.folders_config(load_collect_config(root))["enabled"] is False
