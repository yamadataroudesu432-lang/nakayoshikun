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
