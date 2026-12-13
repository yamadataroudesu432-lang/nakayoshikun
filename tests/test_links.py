"""抽出ロイド君（in）・erume（out）とのつながり（stoppred/links.py）。

本物のプロセスを相手のフォルダで起動して「接続中」になること、止めたら「待機」に戻ること、
設定（[links]）の保存とオフ、状況モニターに書く形、メイン画面の上の表示（画面があるときだけ）を確かめる。
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import control as C
from stoppred import links as L


@pytest.fixture
def world(tmp_path):
    base = tmp_path / "pc"
    root = base / "nakayoshikun"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    ex = base / "extractor-droid-no1"
    (ex / "output" / "manifest").mkdir(parents=True)
    (ex / "cli.py").write_text("", encoding="utf-8")
    er = base / "erume"
    (er / "scripts").mkdir(parents=True)
    (root / "config" / "collect.local.toml").write_text(
        f'use_extractor = true\nextractor_out = "{(ex / "output").as_posix()}"\n', encoding="utf-8")
    return root, ex, er


def _sleeper(cwd: Path) -> subprocess.Popen:
    """相手のアプリの代わり: 相手のフォルダを作業フォルダにして動き続ける Python（コマンドラインは相対）。"""
    (cwd / "app_stub.py").write_text("import time\nwhile True:\n    time.sleep(0.2)\n", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "app_stub.py"], cwd=cwd)
    time.sleep(0.3)
    return p


def test_defaults_and_peer_dirs(world):
    root, ex, er = world
    cfg = L.links_config(root)
    assert cfg["enabled"] is True and cfg["interval_sec"] == 30
    peers = L.resolve_peers(root, cfg)
    assert peers["extractor"].direction == "in" and peers["erume"].direction == "out"
    assert Path(peers["extractor"].app_dir) == ex and peers["extractor"].exists
    assert Path(peers["erume"].app_dir) == er and "隣" in peers["erume"].how   # 仲良し君の隣の erume


@pytest.mark.skipif(not Path("/proc").is_dir() and not sys.platform.startswith("win"),
                    reason="プロセスの一覧が取れない OS")
def test_session_follows_real_processes(world):
    root, ex, er = world
    res = L.check(root)
    assert res["extractor"].state == "ready" and res["erume"].state == "ready"
    a, b = _sleeper(ex), _sleeper(er)
    try:
        res = L.check(root)
        assert res["extractor"].state == "session" and a.pid in res["extractor"].pids
        assert res["erume"].state == "session" and b.pid in res["erume"].pids
        assert res["extractor"].short() == "in ← 抽出ロイド君: 接続中"
        assert res["erume"].short() == "out → erume: 接続中"
        assert b.pid not in res["extractor"].pids                    # 取り違えない
    finally:
        b.terminate()
        b.wait()
    res = L.check(root)
    assert res["extractor"].state == "session" and res["erume"].state == "ready"
    a.terminate()
    a.wait()
    assert L.check(root)["extractor"].state == "ready"


def test_states_off_missing_and_last_exchange(world):
    root, ex, er = world
    shutil.rmtree(er)
    (root / "config" / "collect.local.toml").write_text(
        f'use_extractor = false\nextractor_out = "{(ex / "output").as_posix()}"\n', encoding="utf-8")
    (ex / "output" / "manifest" / "x.json").write_text("{}", encoding="utf-8")
    res = L.check(root, procs=[])
    assert res["extractor"].state == "off" and res["erume"].state == "off"
    assert res["extractor"].last_at                                       # 取得記録フォルダの時刻
    C.save_control(root, {"links": {"erume_dir": str(er)}})               # 無いフォルダを設定した
    res = L.check(root, procs=[])
    assert res["erume"].state == "missing" and "フォルダが無い" in "\n".join(res["erume"].lines())
    d = root / "out" / "2026-12-11" / "stop_next_day"
    d.mkdir(parents=True)
    (d / "_DONE").write_text("", encoding="utf-8")
    res = L.check(root, procs=[])
    assert res["erume"].last_at and "_DONE" in res["erume"].last_what


def test_match_rules(world):
    root, ex, er = world
    peers = L.resolve_peers(root)
    p = L.Proc(1, "node.exe", exe="C:/Program Files/nodejs/node.exe", cmdline="node scripts/deliver.mjs",
               cwd=str(er) + "/")
    assert L.match(p, peers["erume"], root, ["erume"]) and not L.match(p, peers["extractor"], root, [])
    v = L.Proc(2, "python.exe", exe=str(ex / ".venv/Scripts/python.exe").replace("/", "\\"), cmdline="python cli.py")
    assert L.match(v, peers["extractor"], root, [])
    mine = L.Proc(3, "python.exe", exe=str(root / ".venv/bin/python"), cmdline=f"python -m stoppred gui", cwd=str(root))
    assert not L.match(mine, peers["extractor"], root, []) and not L.match(mine, peers["erume"], root, [])
    # フォルダが決まっていないときはフォルダの名前で見る
    blank = L.Peer("erume", "out")
    assert L.match(L.Proc(4, "node", cwd="D:\\apps\\erume"), blank, root, ["erume"])
    assert not L.match(L.Proc(5, "node", cwd="D:\\apps\\erume2"), blank, root, ["erume"])


def test_settings_saved_and_summary_for_monitor(world):
    root, ex, er = world
    C.save_control(root, {"links": {"enabled": False, "interval_sec": 3}})
    cfg = L.links_config(root)
    assert cfg["enabled"] is False and cfg["interval_sec"] == 10          # 10 秒より短くしない
    s = L.summary(L.check(root, cfg, procs=[]))
    assert set(s) == {"extractor", "erume"}
    assert s["extractor"]["direction"] == "in" and s["erume"]["direction"] == "out"
    assert s["extractor"]["connected"] is False
    json.dumps(s, ensure_ascii=False)


def test_cli(world, capsys):
    root, ex, er = world
    from stoppred.__main__ import main
    assert main(["links", "--json", "--root", str(root)]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["extractor"]["direction"] == "in" and d["erume"]["direction"] == "out"


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
@pytest.mark.skipif(not Path("/proc").is_dir() and not sys.platform.startswith("win"), reason="プロセス一覧なし")
def test_main_window_shows_links_and_toggle(world):
    root, ex, er = world
    from stoppred.gui.app import App
    from stoppred.monitor import read_all
    a = _sleeper(ex)
    app = App(root, "2026-12-10")
    try:
        app.links_now()
        for _ in range(100):
            app.tk.update()
            if app.links_res:
                break
            time.sleep(0.05)
        assert app.links_labels["extractor"].cget("text") == "in ← 抽出ロイド君 ● 接続中"
        assert app.links_labels["erume"].cget("text") == "out → erume ○ 未接続"
        mon = read_all(root)["gui"]["links"]
        assert mon["extractor"]["state"] == "session" and mon["erume"]["state"] == "ready"
        ev = (root / "out" / "monitor" / "events.jsonl").read_text(encoding="utf-8")
        assert '"peer": "extractor"' in ev and '"direction": "in"' in ev
        # 表示 → オフ: 保存され、帯が消え、状況モニターからも消える
        app.links_var.set(False)
        app._links_toggled()
        app.tk.update()
        assert C.load_control(root)["links"]["enabled"] is False
        assert not app.links_box.winfo_ismapped()
        assert read_all(root)["gui"]["links"] is None
        app.links_var.set(True)
        app._links_toggled()
        app.tk.update()
        assert app.links_box.winfo_ismapped()
    finally:
        app.tk.destroy()
        a.terminate()
        a.wait()


# ---------------------------------------------------------------------------
# T_N_E から in / out を自動で決める（デスクトップの T_N_E・erume の自動検出）
# ---------------------------------------------------------------------------
@pytest.fixture
def desk(tmp_path, monkeypatch):
    """ユーザーの PC の形: Desktop/T_N_E（erumein・erumeout・抽出ロイド君in・抽出ロイド君out だけ）と
    Desktop/全部くん/ の下に 仲良し君・抽出ロイド君・エルメ（名前を変えた erume）。erume_dir は設定しない。"""
    from stoppred import tne
    d = tmp_path / "Desktop"
    t = d / "T_N_E"
    for n in ("erumein", "erumeout", "抽出ロイド君in", "抽出ロイド君out/manifest"):
        (t / n).mkdir(parents=True)
    allk = d / "全部くん"
    root = allk / "仲良し君"
    for x in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / x, root / x)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    ex = allk / "抽出ロイド君"
    (ex / "output" / "manifest").mkdir(parents=True)
    (root / "config" / "collect.local.toml").write_text(
        f'use_extractor = true\nextractor_out = "{(ex / "output").as_posix()}"\n', encoding="utf-8")
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(t))
    tne._ENSURED.clear()
    L._found.clear()
    return root, t, allk


def test_tne_decides_in_out_and_makes_missing_folders(desk):
    root, t, allk = desk
    er = allk / "エルメ"
    (er / "scripts").mkdir(parents=True)
    (er / "scripts" / "deliver.mjs").write_text("", encoding="utf-8")
    res = L.check(root, procs=[])
    assert (t / "仲良し君in").is_dir() and (t / "仲良し君out" / "提供画像" / "予想画像").is_dir()
    assert (t / "erumein").is_dir() and not any((t / "erumein").iterdir())          # 既存は触らない
    e, x = res["erume"], res["extractor"]
    assert e.state == "ready" and Path(e.app_dir) == er and "自動" in e.how
    assert Path(e.via) == t / "仲良し君out" and Path(x.via) == t / "抽出ロイド君out"
    text = "\n".join(e.lines() + x.lines())
    assert "受け渡し（T_N_E）" in text and "使わない設定" not in text


def test_tne_out_is_used_even_without_erume_folder(desk):
    root, t, _ = desk
    e = L.check(root, procs=[])["erume"]
    assert e.state == "ready" and not e.app_dir and Path(e.via) == t / "仲良し君out"
    assert "仲良し君out に置けば erume が読み" in e.note


def test_erume_process_found_by_auto_detected_folder(desk):
    root, t, allk = desk
    er = allk / "エルメ"
    (er / "scripts").mkdir(parents=True)
    (er / "scripts" / "import_images.py").write_text("", encoding="utf-8")
    proc = L.Proc(4321, "node.exe", exe="C:/Program Files/nodejs/node.exe", cwd=str(er))
    e = L.check(root, procs=[proc])["erume"]
    assert e.state == "session" and e.pids == [4321]


def test_auto_setup_can_be_turned_off(desk):
    root, t, _ = desk
    C.save_control(root, {"tne": {"auto_setup": False}})
    L.check(root, procs=[])
    assert not (t / "仲良し君in").exists() and not (t / "仲良し君out").exists()


def test_no_tne_keeps_old_behavior(desk, monkeypatch):
    root, t, _ = desk
    monkeypatch.setenv("NAKAYOSHI_TNE", "0")
    e = L.check(root, procs=[])["erume"]
    assert e.state == "off" and not e.via
    assert not (t / "仲良し君in").exists()
