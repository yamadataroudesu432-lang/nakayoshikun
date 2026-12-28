"""一括起動・一括終了（stoppred/tools/launcher.py）と「閉じて」の頼み（control.quit_*）。"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

from stoppred import control as C
from stoppred.tools import launcher as L
from stoppred.watch import Watcher, load_watch_config

from conftest import ROOT


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, r / d)
    return r


def test_quit_request_roundtrip(root):
    assert not C.quit_requested(root, "watch")
    C.request_quit(root, "watch")
    assert C.quit_requested(root, "watch") and not C.quit_requested(root, "gui")
    old = time.time() - C.STOP_MAX_AGE_SEC - 5                # 古い頼みでは閉じない（前の終了の残り）
    os.utime(C.quit_path(root, "watch"), (old, old))
    assert not C.quit_requested(root, "watch")
    assert not C.quit_path(root, "watch").exists()


def test_watch_loop_ends_on_quit_request(root):
    c = load_watch_config(root)
    c.update(interval_sec=30, strategies=["stop_next_day"])
    logs = []
    w = Watcher(root, cfg=c, log=logs.append, predict=lambda *a: 0)
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("rc", w.run()), daemon=True)
    t.start()
    time.sleep(0.5)
    C.request_quit(root, "watch")
    t.join(5)                                                   # 30 秒の眠りの途中でも1秒ほどで閉じる
    assert not t.is_alive() and result["rc"] == 0
    assert any("終了の頼み" in s for s in logs)
    assert not C.quit_path(root, "watch").exists()


def test_stale_record_is_not_killed(root):
    """記録の PID が生きていても、作られた時刻が違えば別のプロセスとして触らない。"""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        L.write_record(root, "gui", {"pid": p.pid, "create_time": "not-the-same", "tool": "gui"})
        assert L.find_running(root, "gui") is None
        log = L.get_logger(root)
        assert L.stop_tool(root, "gui", log)
        assert p.poll() is None                                 # 止めていない
        assert not L.run_file(root, "gui").exists()             # 古い記録だけ消した
    finally:
        p.kill()
        p.wait()


@pytest.mark.skipif(not shutil.which("node"), reason="node が無い")
def test_stop_waits_for_erume_delivery(root, tmp_path, monkeypatch):
    """画面から erume に頼んだ配信（deliver.mjs）が動いている間は、画面を閉じない・配信も止めない。"""
    monkeypatch.setattr(L, "QUIT_WAIT_SEC", 1)
    js = tmp_path / "deliver.mjs"
    js.write_text("setInterval(() => {}, 1000);", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time; subprocess.Popen(['node', sys.argv[1]]); time.sleep(60)",
                          str(js)], start_new_session=True)
    try:
        t0 = time.monotonic()
        while not L.erume_delivering(p.pid) and time.monotonic() - t0 < 10:
            time.sleep(0.1)
        L.write_record(root, "gui", {"pid": p.pid, "create_time": L.create_time(p.pid), "tool": "gui"})
        kids = L.descendants(p.pid)
        assert L.stop_tool(root, "gui", L.get_logger(root)) is False
        assert p.poll() is None and kids and all(L.is_alive(k) for k in kids)
        assert not C.quit_path(root, "gui").exists()            # 「閉じて」も頼まない
        for k in kids:
            L.kill_tree(k)                                      # 配信が終わった
        assert L.stop_tool(root, "gui", L.get_logger(root))
        p.wait(5)
    finally:
        if p.poll() is None:
            L.kill_tree(p.pid)


def test_stop_forces_only_recorded_tree(root, monkeypatch):
    monkeypatch.setattr(L, "QUIT_WAIT_SEC", 1)
    p = subprocess.Popen([sys.executable, "-c",
                          "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
                          " time.sleep(60)"], start_new_session=True)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        time.sleep(0.5)
        kids = L.descendants(p.pid)
        assert kids
        ct = None
        for _ in range(20):
            ct = L.create_time(p.pid)
            if ct:
                break
            time.sleep(0.05)
        L.write_record(root, "gui", {"pid": p.pid, "create_time": ct, "tool": "gui"})
        assert L.find_running(root, "gui").pid == p.pid
        assert L.stop_tool(root, "gui", L.get_logger(root))
        p.wait(5)
        time.sleep(0.3)
        assert not any(L.is_alive(k) for k in kids)
        assert other.poll() is None                             # 関係ないプロセスは止めない
    finally:
        other.kill()
        other.wait()
        if p.poll() is None:
            p.kill()


def test_deps_and_health_run(root, capsys):
    assert L.main(["deps", "--root", str(ROOT)]) in (0, 1)
    rc = L.main(["health", "--root", str(root)])
    out = capsys.readouterr().out
    assert "設定ファイル" in out and "ポート" in out
    assert rc in (0, 1)
    assert (root / "logs" / "launcher.log").exists()
    text = (root / "logs" / "launcher.log").read_text(encoding="utf-8")
    assert "health" in text


def test_gui_registers_itself_whatever_launched_it(root):
    """main.bat・デスクトップの「仲良し君」で開いた画面も logs/run/gui.json を持つ（KI-15）。
    2つ目は開かない（None と動いている方を返す）。閉じたら記録を消す。"""
    reg, other = L.register_self(root, "gui")
    assert reg is not None and other is None
    rec = L.read_record(root, "gui")
    assert rec["pid"] == os.getpid() and rec["by"] == "self"
    r = L.find_running(root, "gui")
    assert r and r.pid == os.getpid() and r.how == "記録"          # start_all・stop_all・health から見える
    reg2, other2 = L.register_self(root, "gui")                     # 2つ目
    assert reg2 is None and other2.pid == os.getpid()
    reg.release()
    assert not L.run_file(root, "gui").exists()
    assert L.find_running(root, "gui") is None
    reg3, _ = L.register_self(root, "gui")                          # 閉じたあとはまた開ける
    assert reg3 is not None
    reg3.release()


def test_gui_keeps_record_written_by_start_all_for_parent(root):
    """Windows の .venv の python は本物の Python を子として動かす。一括起動が書いた親の PID の記録はそのまま使う。"""
    ppid = os.getppid()
    L.write_record(root, "gui", {"pid": ppid, "create_time": L.create_time(ppid), "tool": "gui"})
    assert ppid in L.self_and_ancestors()
    reg, other = L.register_self(root, "gui")
    assert reg is not None and other is None
    assert L.read_record(root, "gui")["pid"] == ppid
    reg.release()
    assert not L.run_file(root, "gui").exists()


def test_gui_refuses_when_older_screen_without_lock_is_recorded(root):
    """ロックを持たない画面（記録だけ）が動いていても2つ目は開かない。"""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ct = None
        for _ in range(20):
            ct = L.create_time(p.pid)
            if ct:
                break
            time.sleep(0.05)
        L.write_record(root, "gui", {"pid": p.pid, "create_time": ct, "tool": "gui"})
        reg, other = L.register_self(root, "gui")
        assert reg is None and other.pid == p.pid
        assert not L.tool_lock_held(root, "gui")                    # 断ったときロックを持ち続けない
    finally:
        p.kill()
        p.wait()


def test_descendants_ignore_reused_parent_pid(monkeypatch):
    """Windows: 親が終わったあと、その PID が新しいプロセス（ここでは erume の子 200）に使い回されると、
    昔からある無関係なプロセス（300: 親の PID が 200 のまま）が子に見える。作られた時刻が親より前なら子にしない。"""
    monkeypatch.setattr(L, "IS_WIN", True)
    table = {100: (1, "cmd.exe"), 200: (100, "py.exe"), 201: (200, "python.exe"), 300: (200, "NhNotifSys.exe")}
    born = {100: "1000", 200: "1001", 201: "1002", 300: "5"}.get
    assert sorted(L.descendants(100, table, born=born)) == [200, 201]
    assert sorted(L.descendants(100, table, born=lambda p: None)) == [200, 201, 300]   # 時刻が取れなければ従来どおり
