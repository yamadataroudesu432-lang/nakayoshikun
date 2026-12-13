"""T_N_E フォルダ（stoppred/core/tne.py）: セットでフォルダを作る・取りに行く・予想タイプ別と提供画像の保存。

- セット: T_N_E が無ければ作る。あれば足りないフォルダだけ作る。既存のファイルは消さない・上書きしない。
- 取りに行く: 抽出ロイド君out/Raw/<日付>原本・<日付>加工（抽出ロイド君の本体が見つからなくても読む）
- 保存: 仲良し君out/予想銘柄タイプ<タイプ>/<予想日>/・仲良し君out/提供画像/予想画像・結果画像/<予想の日時>.png
- T_N_E が無いときは何も作らない（勝手にデスクトップに作らない）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred.core import tne
from test_ptypes import traw, troot  # noqa: F401  （予想タイプを流すテストの作業フォルダ）

T = "2026-12-08"
D = "2026-12-07"


@pytest.fixture
def base(tmp_path, monkeypatch):
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    return b


def test_set_creates_layout_and_keeps_existing(base, tmp_path):
    root = ROOT
    res = tne.setup_folders(root)
    assert res.ok and not res.base_existed
    for rel in ("抽出ロイド君in", "抽出ロイド君out/Raw", "仲良し君in", "仲良し君out/提供画像/予想画像",
                "仲良し君out/提供画像/結果画像", "erumein", "erumeout",
                "仲良し君out/予想銘柄タイプ01_翌日ストップ高・安（現行 v4）", "仲良し君out/予想銘柄タイプL03_値動きの小さい株（低ボラティリティ）"):
        assert (base / rel).is_dir(), rel
    types = [p for p in (base / "仲良し君out").iterdir() if p.name.startswith("予想銘柄タイプ")]
    assert len(types) == 27
    # 既存のファイルはそのまま・2回目は何も作らない
    keep = base / "仲良し君out" / "提供画像" / "予想画像" / "前からある.png"
    keep.write_bytes(b"old")
    res2 = tne.setup_folders(root)
    assert res2.base_existed and res2.created == [] and keep.read_bytes() == b"old"
    assert "全部そろっている" in "\n".join(res2.lines())
    # 足りないフォルダだけ足す
    shutil.rmtree(base / "erumeout")
    res3 = tne.setup_folders(root)
    assert res3.created == [base / "erumeout"] and keep.exists()


def test_set_reports_file_in_the_way(base):
    base.mkdir(parents=True)
    (base / "erumein").write_text("ファイル", encoding="utf-8")
    res = tne.setup_folders(ROOT)
    assert not res.ok and any("erumein" in e for e in res.errors)
    assert (base / "erumein").read_text(encoding="utf-8") == "ファイル"      # 消さない
    assert (base / "erumeout").is_dir()                                     # ほかは作る


def test_root_setting_and_default(tmp_path, monkeypatch):
    monkeypatch.delenv("STOPPRED_TNE_ROOT", raising=False)
    assert tne.root_dir(tne.config({})).name == "T_N_E"
    other = tmp_path / "別の場所" / "受け渡し"
    assert tne.root_dir(tne.config({"tne": {"root": str(other)}})) == other


def test_nothing_is_written_without_tne(tmp_path, monkeypatch):
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    img = tmp_path / "image_predict.png"
    img.write_bytes(b"png")
    assert tne.copy_images(ROOT, [img], kind="predict", stamp="2026-12-08_0805") == ([], "")
    assert tne.read_dirs(ROOT) == []
    assert not b.exists()


def test_images_are_named_by_prediction_time(base):
    base.mkdir(parents=True)                                   # T_N_E だけある → 中のフォルダは自動で作る
    src = base.parent / "out"
    src.mkdir()
    ps = []
    for n in ("image_predict.png", "image_predict_up.png", "image_predict_down.png"):
        (src / n).write_bytes(n.encode())
        ps.append(src / n)
    stamp = tne.stamp_of("2026-12-07T22:05:31", "2026-12-08")
    assert stamp == "2026-12-08_2205"
    out, why = tne.copy_images(ROOT, ps, kind="predict", stamp=stamp)
    d = base / "仲良し君out" / "提供画像" / "予想画像"
    assert not why and {p.name for p in out} == {"2026-12-08_2205.png", "2026-12-08.png", "2026-12-08_2205_上昇.png",
                                                  "2026-12-08_2205_下落.png"}
    assert (d / "2026-12-08_2205_上昇.png").read_bytes() == b"image_predict_up.png"
    assert (d / "2026-12-08.png").read_bytes() == b"image_predict.png"       # erume が読む名前
    out, _ = tne.copy_images(ROOT, ps[:1], kind="judge", stamp=stamp)
    j = base / "仲良し君out" / "提供画像" / "結果画像"
    assert out == [j / "2026-12-08_2205.png", j / "2026-12-08.png"]


def test_write_images_copies_to_tne(base, tmp_path):
    pytest.importorskip("PIL")
    from stoppred import imaging as I
    root = tmp_path / "app"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    base.mkdir(parents=True)
    rows = [{"rank": i + 1, "code": str(7000 + i), "name": f"銘柄{i}", "base": 1000 + i, "prev_close": 1000 + i,
             "mark": "◎", "return": 0.01} for i in range(3)]
    out = root / "out" / T / "stop_next_day"
    out.mkdir(parents=True)
    pbody = {"target_date": T, "generated_at": "2026-12-08T06:12:00", "stop_high": rows, "stop_low": rows}
    (out / "predict.json").write_text(json.dumps(pbody, ensure_ascii=False), encoding="utf-8")
    I.write_images(root, out, kind="predict", body=pbody)
    jbody = {**pbody, "generated_at": "2026-12-08T19:40:00"}
    I.write_images(root, out, kind="judge", body=jbody)
    img = base / "仲良し君out" / "提供画像"
    assert (img / "予想画像" / "2026-12-08_0612.png").is_file()
    assert (img / "結果画像" / "2026-12-08_0612.png").is_file()        # 結果も予想の日時の名前
    assert (img / "予想画像" / "2026-12-08.png").is_file() and (img / "結果画像" / "2026-12-08.png").is_file()


def test_collect_reads_raw_original_and_processed(tmp_path, monkeypatch):
    """抽出ロイド君の本体が無くても、T_N_E/抽出ロイド君out/Raw/<D>原本・<T>加工 から data/raw/<T>/ を作る。"""
    from stoppred.collect import run_collect
    from synth import make_raw
    hand = make_raw(tmp_path / "hand" / T, with_result_quote=False)
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    rawbase = b / "抽出ロイド君out" / "Raw"

    def put(src, dst, saved):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        ts = datetime.fromisoformat(saved).timestamp()
        os.utime(dst, (ts, ts))
    for f in sorted(hand.iterdir()):
        if f.name == "_READY":
            continue
        if f.name.startswith("pts_") or "ナイト" in f.name:
            put(f, rawbase / f"{T}加工" / f.name, f"{T}T05:40:00")
        else:
            put(f, rawbase / f"{D}原本" / f.name, f"{D}T17:36:00")
    put(hand / "jpx_制限値幅_該当銘柄.csv", rawbase / f"{T}原本" / "jpx_制限値幅_該当銘柄__191500_abcdef12.csv",
        f"{T}T19:15:00")                                      # 当日の大引け後（答え）は使わない
    root = tmp_path / "repo"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", "logs",
                                                              "__pycache__", "*.egg-info"))
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    res = run_collect(T, root=root, extractor_out=tmp_path / "無い抽出ロイド君" / "output",
                      now=datetime(2026, 12, 8, 6, 0))
    raw = root / "data" / "raw" / T
    names = {p.name for p in raw.iterdir()}
    want = {p.name for p in hand.iterdir() if p.name != "_READY" and not p.name.startswith("jpx_売買代金")}
    assert want <= names, want - names
    assert not any("191500" in n for n in names)
    assert res.exit_code == 0 and res.ready, res.lines()
    text = "\n".join(res.lines())
    assert "T_N_E の日付フォルダ" in text and "T_N_E:抽出ロイド君out/Raw" in text
    # 設定で切ると読まない
    from stoppred.control import save_control
    save_control(root, {"tne": {"read_raw": False}})
    shutil.rmtree(raw)
    res2 = run_collect(T, root=root, extractor_out=tmp_path / "無い抽出ロイド君" / "output",
                       now=datetime(2026, 12, 8, 6, 0))
    assert res2.exit_code != 0


def test_types_are_saved_per_type_and_day(troot, traw, tmp_path, monkeypatch):  # noqa: F811
    from stoppred.ptypes.runner import run_types
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    run_types(T, root=troot, only=["1", "5", "14"])          # T_N_E が無いうちは書かない
    assert not b.exists()
    tne.setup_folders(troot)
    res = run_types(T, root=troot, only=["1", "5", "14"])
    out = b / "仲良し君out"
    d5 = out / "予想銘柄タイプ05_決算・業績修正の初動" / T
    assert (d5 / "予想.csv").is_file() and (d5 / "使った値.csv").is_file() and (d5 / "入力ファイル一覧.csv").is_file()
    import pandas as pd
    p = pd.read_csv(d5 / "予想.csv", encoding="utf-8-sig", dtype=str)
    assert list(p["コード"]) == ["285A"] and list(p["方向"]) == ["上昇"]
    u = pd.read_csv(d5 / "使った値.csv", encoding="utf-8-sig", dtype=str)
    assert list(u["code"]) == ["285A"]
    files = pd.read_csv(d5 / "入力ファイル一覧.csv", encoding="utf-8-sig", dtype=str)
    assert len(files) > 5 and str(traw) in files["場所"].iloc[0]
    d14 = out / "予想銘柄タイプ14_出来高急増・流動性ショック" / T
    assert "データ不足" in (d14 / "メモ.txt").read_text(encoding="utf-8-sig")
    assert not (out / "予想銘柄タイプ04_寄付きのギャップ（窓開け）" / T).exists()     # 流していないタイプは書かない
    assert any("T_N_E" in n for n in res.notes)


def test_cli_show_and_set(tmp_path):
    b = tmp_path / "T_N_E"
    env = {**os.environ, "PYTHONUTF8": "1", "STOPPRED_TNE_ROOT": str(b)}
    p = subprocess.run([sys.executable, "-m", "stoppred", "tne", "set"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env=env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "作った" in p.stdout and (b / "抽出ロイド君out" / "Raw").is_dir()
    p = subprocess.run([sys.executable, "-m", "stoppred", "tne"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env=env)
    assert "✓ ある" in p.stdout and "予想画像" in p.stdout


def test_folder_names_are_safe():
    assert tne.safe_name('a/b:c*?"<>|') == "a／b：c＊？”＜＞｜"
    assert tne.type_folder_name("L11", "季節性") == "予想銘柄タイプL11_季節性"
    assert tne.type_folder_name("3", "x") == "予想銘柄タイプ03_x"
