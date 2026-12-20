"""抽出ロイド君とのつながり（stoppred/extractor.py）: 探す・調べる・設定の保存・collect の使わない設定・足りない分の自動抽出。"""
from __future__ import annotations

import json
import shutil
import tomllib
from datetime import datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import extractor as X
from stoppred.collect import load_collect_config, run_collect


def _manifest(out: Path, mode: str, started: str, finished: str, files: list[str], state: str = "done") -> None:
    d = out / "manifest"
    d.mkdir(parents=True, exist_ok=True)
    for rel in files:
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    stamp = started.replace("-", "").replace(":", "").replace("T", "_")
    rec = {"schema": "extractor-manifest/1", "mode": mode, "state": state, "started_at": started,
           "finished_at": finished, "warnings": [],
           "files": [{"path": rel, "kind": "raw", "saved_at": finished} for rel in files]}
    (d / f"{stamp}_{mode}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "pc" / "nakayoshikun"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", ".venv",
                                                              "__pycache__", "*.egg-info", "collect.local.toml"))
    return root


@pytest.fixture
def droid(tmp_path):
    out = tmp_path / "pc" / "Users" / "me" / "Desktop" / "tools" / "extractor-droid-no1-main" / "output"
    _manifest(out, "batch_stop", "2026-12-07T17:30:00", "2026-12-07T19:40:00",
              ["raw/2026-12-07/jax_JAX_全銘柄_デイ.csv", "raw/2026-12-07/jpx_日報_株式相場表.csv"])
    return out


# ---- 設定の保存・読み込み ------------------------------------------------------
def test_settings_default_and_roundtrip(repo, droid):
    st = X.load_settings(repo)
    assert st.use_extractor is True and st.auto_extract is False
    X.save_settings(repo, use_extractor=False)
    X.save_settings(repo, extractor_out=droid)
    X.save_settings(repo, auto_extract=True)
    st = X.load_settings(repo)
    assert st.use_extractor is False and st.auto_extract is True
    assert Path(st.extractor_out) == droid
    # 別の項目を保存しても、前に保存した項目は残る。collect.toml の [auto_extract] の残りも生きる
    cfg = load_collect_config(repo)
    assert cfg["auto_extract"]["enabled"] is True and cfg["auto_extract"]["predict_mode"] == "batch_stop_pre"
    with open(repo / "config" / "collect.local.toml", "rb") as f:
        assert tomllib.load(f)["use_extractor"] is False


def test_setup_keeps_switches_when_it_writes_the_location(repo, droid):
    from stoppred.tools.setup_env import write_local_collect
    X.save_settings(repo, use_extractor=False, auto_extract=True)
    write_local_collect(repo, droid)
    st = X.load_settings(repo)
    assert st.use_extractor is False and st.auto_extract is True and Path(st.extractor_out) == droid


def test_windows_path_with_backslash_survives(repo):
    X.save_settings(repo, extractor_out="C:\\Users\\me\\抽出ロイド君\\output")
    with open(repo / "config" / "collect.local.toml", "rb") as f:
        assert tomllib.load(f)["extractor_out"].endswith("output")


# ---- 探す -------------------------------------------------------------------
def test_search_shallow_by_name(repo, droid):
    cands = X.search(repo, bases=[droid.parents[1]])
    assert [c.out_dir for c in cands] == [droid.resolve()]
    assert cands[0].manifests == 1 and cands[0].how == "名前"


def test_search_deep_finds_renamed_folder_by_contents(repo, tmp_path, droid):
    # 名前が違っても、output/manifest に抽出ロイド君の取得記録があれば見つける
    other = tmp_path / "pc" / "D" / "work" / "mytool" / "output"
    _manifest(other, "batch_stop_pre", "2026-12-08T05:30:00", "2026-12-08T05:45:00", ["raw/a.csv"])
    # 取得記録ではない JSON しか無い output は候補にしない
    (tmp_path / "pc" / "D" / "web" / "output" / "manifest").mkdir(parents=True)
    (tmp_path / "pc" / "D" / "web" / "output" / "manifest" / "x.json").write_text("{}", encoding="utf-8")
    cands = X.search(repo, deep=True, bases=[tmp_path / "pc"], max_depth=8, first_only=False)
    found = {c.out_dir for c in cands}
    assert other.resolve() in found and droid.resolve() in found
    assert (tmp_path / "pc" / "D" / "web" / "output").resolve() not in found
    assert next(c for c in cands if c.out_dir == other.resolve()).how == "中身"


def test_deep_search_stops_at_the_first_hit(repo, tmp_path, droid):
    # 軽くするため、既定では1つ見つけたら深くは探さない
    seen = []
    X.search(repo, deep=True, bases=[tmp_path / "pc"], max_depth=8, progress=seen.append)
    assert len([s for s in seen if s.startswith("見つけた")]) == 1


def test_normalize_accepts_app_output_or_manifest(droid):
    assert X.normalize(droid.parent) == droid
    assert X.normalize(droid) == droid
    assert X.normalize(droid / "manifest") == droid


# ---- 調べる -----------------------------------------------------------------
def test_inspect_reports_runs_folders_and_coverage(repo, droid):
    ins = X.inspect(droid, root=repo)
    assert ins.exists and ins.manifests == 1 and ins.modes == {"batch_stop": 1}
    assert any(rel.startswith("raw/2026-12-07") and n == 2 for rel, n, _ in ins.folders)
    assert ins.sources["limit_master"]["name"] == "jax_JAX_全銘柄_デイ.csv"
    assert "pts_night" in ins.missing_required
    text = "\n".join(ins.lines())
    assert "batch_stop" in text and "pts_night" in text
    assert X.inspect(droid.parent / "nope", root=repo).exists is False


def test_cli_on_off_show_inspect(repo, droid, capsys):
    from stoppred.__main__ import main
    assert main(["extractor", "off", "--root", str(repo)]) == 0
    assert X.load_settings(repo).use_extractor is False
    assert main(["extractor", "set", "--path", str(droid.parent), "--root", str(repo)]) == 0
    assert Path(X.load_settings(repo).extractor_out) == droid
    assert main(["extractor", "auto-on", "--root", str(repo)]) == 0
    assert main(["extractor", "show", "--root", str(repo)]) == 0
    assert main(["extractor", "inspect", "--json", "--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert '"manifests": 1' in out and "いいえ" in out


# ---- collect: 使わない設定・足りない分の自動抽出 ------------------------------------------
def test_collect_does_nothing_when_turned_off(repo, droid):
    X.save_settings(repo, use_extractor=False, extractor_out=droid)
    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0))
    assert res.skipped and res.exit_code == 0
    assert not (repo / "data" / "raw" / "2026-12-08").exists()
    assert "使わない" in "\n".join(res.lines())


def test_auto_extract_runs_missing_modes_then_collects_again(repo, droid):
    # 一括を丸ごと流すこれまでの動き（足りないデータだけ＝[gapfill] を切ったとき）
    X.save_settings(repo, extractor_out=droid, auto_extract=True, gapfill=False)
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append((cmd, cwd))
        mode = cmd[cmd.index("--mode") + 1]
        # 抽出ロイド君が予想直前の取得をしたことにする
        _manifest(droid, mode, "2026-12-08T06:00:00", "2026-12-08T06:10:00",
                  ["raw/2026-12-08/pts_Japannext_20261207_FSA四本値_夜.csv"])

        class R:
            returncode = 0
        return R()

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    assert calls, "抽出ロイド君を流していない"
    modes = [c[0][c[0].index("--mode") + 1] for c in calls]
    assert modes[0] == "batch_stop_pre" and len(modes) == len(set(modes))
    assert calls[0][0][1:4] == ["cli.py", "run", "--mode"] and Path(calls[0][1]) == droid.parent
    assert any("抽出ロイド君に取らせた" in x for x in res.lines())
    raw = repo / "data" / "raw" / "2026-12-08"
    assert (raw / "pts_Japannext_20261207_FSA四本値_夜.csv").exists()


def test_auto_extract_is_off_by_default_and_never_after_the_window(repo, droid):
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append(cmd)
        raise AssertionError("流してはいけない")

    # 自動抽出は既定で切（足りないデータだけ＝[gapfill] は既定で入だが、自動抽出が切なら取りに行かない）
    X.save_settings(repo, extractor_out=droid)
    st = X.load_settings(repo)
    assert st.auto_extract is False and st.gapfill is True
    run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    assert not calls
    # 有効でも、予想の範囲（08:30）を過ぎたら答えが混ざるので流さない
    X.save_settings(repo, auto_extract=True)
    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 10, 0), extract_runner=fake_run)
    assert not calls and any("自動抽出はしない" in w for w in res.warnings)


def test_auto_extract_reports_when_extractor_cannot_start(repo, droid):
    X.save_settings(repo, extractor_out=droid, auto_extract=True)

    def boom(cmd, cwd, timeout):
        raise FileNotFoundError("python が無い")

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=boom)
    assert res.exit_code != 0 and any("動かせなかった" in x for x in res.lines())


def test_modes_for_uses_table_then_default():
    cfg = {"auto_extract": {"predict_mode": "batch_stop_pre", "modes": {"quote_today": "batch_stop"}}}
    assert X.modes_for(["pts_night", "quote_today", "pts_day"], ["batch_stop_pre"], "predict", cfg) == \
        ["batch_stop_pre", "batch_stop"]


# ---- 設定ウィンドウ（tkinter と画面があるときだけ） --------------------------------------
def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_settings_window_finds_inspects_and_saves(repo, droid):
    import time
    import tkinter as tk

    from stoppred.gui.settings import SettingsWindow
    root = tk.Tk()
    try:
        collected = []
        w = SettingsWindow(root, repo, run_collect=lambda: collected.append(1))
        assert w.use_var.get() is True and w.auto_var.get() is False
        # 探す（探す場所をこのテストの「PC」に向ける）
        orig = X.search
        X.search = lambda r, deep=False, progress=None: orig(r, bases=[droid.parents[1]], progress=progress)
        try:
            w.find(deep=False)
            for _ in range(100):
                root.update()
                if not w.busy:
                    break
                time.sleep(0.05)
        finally:
            X.search = orig
        assert Path(w.path_var.get()) == droid.resolve()
        w.inspect()
        for _ in range(100):
            root.update()
            if not w.busy:
                break
            time.sleep(0.05)
        assert "batch_stop" in w.out.get("1.0", "end")
        # 保存 → 開き直しても同じ
        w.use_var.set(False)
        w.auto_var.set(True)
        w._sync()
        assert w.save()
        w.close()
        w2 = SettingsWindow(root, repo)
        assert w2.use_var.get() is False and w2.auto_var.get() is True
        assert Path(w2.path_var.get()) == droid.resolve()
        assert "disabled" in w2.auto_chk.state()
        w2.use_var.set(True)
        w2.save_and_collect()                 # run_collect を渡していない窓では何も流さない
        w2.close()
        assert not collected
    finally:
        root.destroy()
