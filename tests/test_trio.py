"""3アプリを一緒に起動（stoppred/trio.py・[trio]）。

設定の読み方、Windows の起動の入口（抽出ロイド君 start_all.bat／起動.bat・erume 起動セットアップ.bat）の選び方、
見張り（「止まっていた → 動き出した」だけをきっかけにする）、本物のプロセスでの起動 → 二重起動しない → 止める
（一緒に起動したものだけ）を確かめる。本物のプロセスの試験は Windows 以外で、node があるときだけ。
"""
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import control as C
from stoppred import trio as T


@pytest.fixture
def world(tmp_path):
    base = tmp_path / "pc"
    root = base / "nakayoshikun"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    (root / "logs").mkdir(parents=True)
    ex = base / "全部くん" / "抽出ロイド君"
    (ex / "tools").mkdir(parents=True)
    er = base / "erume"
    (er / "scripts").mkdir(parents=True)
    (er / "scripts" / "deliver.mjs").write_text("", encoding="utf-8")       # erume の目印（links.find_erume）
    C.save_control(root, {"links": {"extractor_dir": str(ex)}})
    return root, ex, er


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_config_defaults_and_limits(world):
    root, _, _ = world
    cfg = T.trio_config(root)
    assert cfg == T.DEFAULTS
    C.save_control(root, {"trio": {"check_sec": 1, "wait_sec": 99999, "erume_port": 0, "follow": False}})
    cfg = T.trio_config(root)
    assert cfg["check_sec"] == 5 and cfg["wait_sec"] == 900 and cfg["erume_port"] == 5152 and cfg["follow"] is False


def test_peer_dirs_found(world):
    root, ex, er = world
    d = T.peer_dirs(root)
    assert d["extractor"] == ex and d["erume"] == er


def test_windows_entry_points(world, monkeypatch):
    root, ex, er = world
    monkeypatch.setattr(T, "IS_WIN", True)
    monkeypatch.setenv("COMSPEC", "cmd.exe")
    cfg = dict(T.DEFAULTS)
    assert T.launch_command("extractor", ex, cfg) is None              # 入口が無い
    (ex / "起動.bat").write_text("", encoding="utf-8")
    assert T.launch_command("extractor", ex, cfg) == (["cmd.exe", "/c", str(ex / "起動.bat")], "起動.bat")
    (ex / "start_all.bat").write_text("", encoding="utf-8")            # start_all.bat があればそちら
    cmd, how = T.launch_command("extractor", ex, dict(cfg, open_browser=False))
    assert how == "start_all.bat" and cmd[-1] == "--no-browser"
    assert T.launch_command("erume", er, cfg) is None
    (er / "起動セットアップ.bat").write_text("", encoding="utf-8")
    cmd, how = T.launch_command("erume", er, dict(cfg, open_browser=False, erume_port=6001))
    assert how == "起動セットアップ.bat" and cmd[2:] == [str(er / "起動セットアップ.bat"), "--no-open", "--port", "6001"]


@pytest.mark.skipif(os.name != "nt", reason="Windows の新しい窓での起動")
def test_windows_peer_gets_its_own_console(world, tmp_path):
    """相手（抽出ロイド君・erume）の bat は自分の窓に出す。仲良し君の出力先（start_all.bat の窓・trio.out.log・
    パイプ）を引き継ぐと、相手の窓は空のまま・pause も待たずに閉じ、呼んだ側もパイプが閉じるまで待たされる
    （2026-12-15 実機: start_all.bat の出力をパイプで受けると erume が止まるまで戻らなかった）。"""
    root, ex, er = world
    probe = tmp_path / "probe.py"
    probe.write_text(textwrap.dedent(f"""
        import os, sys
        sys.path.insert(0, {str(ROOT)!r})
        from pathlib import Path
        from stoppred import trio as T
        p = T._spawn_peer(Path({str(root)!r}), "erume",
                          [os.environ.get("COMSPEC", "cmd.exe"), "/c", "echo PEER-OUTPUT"], Path({str(er)!r}))
        p.wait(timeout=30)
        print("PARENT-DONE")
    """), encoding="utf-8")
    r = subprocess.run([sys.executable, str(probe)], capture_output=True, text=True, timeout=60)
    assert "PARENT-DONE" in r.stdout, r.stderr
    assert "PEER-OUTPUT" not in r.stdout + r.stderr


def test_follower_only_on_rise(world, monkeypatch):
    root, _, _ = world
    up = {"extractor": False, "erume": False}
    fired = []
    monkeypatch.setattr(T, "is_up", lambda r, a, d, c, strict=False: up[a])
    monkeypatch.setattr(T, "spawn_background", lambda r, origin: fired.append(origin) or True)
    f = T.Follower(root)
    assert f.tick(0) is None                                        # 始めたときの様子は覚えるだけ
    assert f.tick(1) is None and fired == []                         # 間隔（10 秒）より前は見ない
    up["extractor"] = True
    assert f.tick(20) == "extractor" and fired == ["extractor"]      # 止まっていた → 動き出した
    assert f.tick(40) is None                                        # 動いたまま → 何もしない
    up["extractor"] = False                                          # 自分で止めた → 起こし直さない
    assert f.tick(60) is None and fired == ["extractor"]
    # 一緒に起動が起こしたもの（記録が新しい）はきっかけにしない
    T.write_record(root, {"started": {"erume": {"at": time.time()}}})
    up["erume"] = True
    assert f.tick(80) is None and fired == ["extractor"]
    # 設定で見張りをオフにすると見ない
    C.save_control(root, {"trio": {"follow": False}})
    up["erume"] = False
    f.tick(100)
    T.write_record(root, {})
    up["erume"] = True
    assert f.tick(120) is None and fired == ["extractor"]


def test_disabled_runs_only_self(world):
    root, _, _ = world
    C.save_control(root, {"trio": {"enabled": False}})
    calls = []
    assert T.start(root, "nakayoshi", say=lambda *a: None, start_self=lambda: calls.append(1) or True) == 0
    assert calls == [1] and not T.read_record(root)
    assert T.spawn_background(root, "nakayoshi") is False


FAKE_EXTRACTOR = textwrap.dedent('''
    """抽出ロイド君の代わり（tools/launcher.py start|stop と、本体 app.py の run/server.json・/api/jobs）。"""
    import json, os, subprocess, sys, time, http.server, threading
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    RUN = os.path.join(ROOT, "run", "server.json")
    PORT = int(os.environ.get("EDN1_PORT", "5000"))
    if sys.argv[1] == "serve":
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", PORT), H)
        os.makedirs(os.path.dirname(RUN), exist_ok=True)
        json.dump({"pid": os.getpid(), "port": PORT, "root": ROOT, "started_ts": time.time()}, open(RUN, "w"))
        srv.serve_forever()
    elif sys.argv[1] == "start":
        subprocess.Popen([sys.executable, __file__, "serve"], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.argv[1] == "stop":
        d = json.load(open(RUN))
        os.kill(d["pid"], 15)
        os.remove(RUN)
''')

FAKE_ERUME = textwrap.dedent('''
    // erume の代わり（scripts/bootstrap.mjs: 操作画面 /api/status を開いて動き続ける）
    import http from "node:http";
    const i = process.argv.indexOf("--port");
    const port = i > 0 ? Number(process.argv[i + 1]) : 5152;
    http.createServer((q, s) => { s.writeHead(q.url === "/api/status" ? 200 : 404); s.end("{}"); }).listen(port, "127.0.0.1");
''')


@pytest.mark.skipif(os.name == "nt" or not shutil.which("node"), reason="本物のプロセスの試験は Windows 以外・node があるとき")
def test_start_no_double_and_stop_only_ours(world, monkeypatch):
    root, ex, er = world
    (ex / "tools" / "launcher.py").write_text(FAKE_EXTRACTOR, encoding="utf-8")
    (ex / ".venv" / "bin").mkdir(parents=True)
    os.symlink(sys.executable, ex / ".venv" / "bin" / "python")
    (er / "scripts" / "bootstrap.mjs").write_text(FAKE_ERUME, encoding="utf-8")
    ep, xp = _free_port(), _free_port()
    monkeypatch.setenv("EDN1_PORT", str(xp))
    C.save_control(root, {"trio": {"erume_port": ep, "open_browser": False, "wait_sec": 30}})
    lines, order = [], []

    def say(m, t, f=""):
        lines.append(f"{m} {t}")

    try:
        code = T.start(root, "nakayoshi", say=say, start_self=lambda: order.append("self") or True)
        assert code == 0, lines
        cfg = T.trio_config(root)
        dirs = T.peer_dirs(root)
        assert T.is_up(root, "extractor", dirs, cfg, strict=True) and T.is_up(root, "erume", dirs, cfg, strict=True)
        assert order == ["self"]
        assert any("抽出ロイド君が応答した" in s for s in lines) and any("erumeが応答した" in s for s in lines)
        rec = T.read_record(root)
        assert set(rec["started"]) == {"extractor", "erume"} and rec["started"]["extractor"]["server_pid"]
        # 2回目: どれも起動しない（二重起動しない）
        lines.clear()
        assert T.start(root, "nakayoshi", say=say, start_self=lambda: True) == 0
        assert sum("二重には起動しない" in s for s in lines) == 2 and not any("を起動した" in s for s in lines)
        # 止める: 一緒に起動した2つだけ
        lines.clear()
        assert T.stop(root, say=say) is True, lines
        t0 = time.monotonic()
        while time.monotonic() - t0 < 10 and (T.port_open(ep) or T.port_open(xp)):
            time.sleep(0.2)
        assert not T.port_open(ep) and not T.port_open(xp)
        assert T.read_record(root)["started"] == {}
        # 自分で起動した erume は止めない
        mine = subprocess.Popen(["node", str(er / "scripts" / "bootstrap.mjs"), "--port", str(ep)], cwd=er)
        try:
            t0 = time.monotonic()
            while not T.port_open(ep) and time.monotonic() - t0 < 10:
                time.sleep(0.1)
            lines.clear()
            assert T.stop(root, say=say) is True
            assert mine.poll() is None and any("一緒に起動したものではない" in s for s in lines)
        finally:
            mine.kill()
    finally:
        info = T.extractor_info(ex)
        if info:
            os.kill(int(info["pid"]), 9)
        ent = (T.read_record(root).get("started") or {}).get("erume")
        if ent:
            from stoppred.tools.launcher import kill_tree
            kill_tree(int(ent["pid"]))


FAKE_SERVICE = textwrap.dedent('''
    // erume の scripts/service.mjs の代わり。code.txt の終了コードを返し、0 なら操作画面（ui.pid）を止める
    import fs from "node:fs";
    fs.writeFileSync("asked.txt", process.argv.slice(2).join(" "));
    const code = Number(fs.readFileSync("code.txt", "utf-8"));
    if (code) console.log("  ✗ 操作画面: 配信の処理が動いているので終了しませんでした（結果の配信登録）");
    else process.kill(Number(fs.readFileSync("ui.pid", "utf-8")));
    process.exitCode = code;
''')


@pytest.mark.skipif(os.name == "nt" or not shutil.which("node"), reason="本物のプロセスの試験は Windows 以外・node があるとき")
def test_stop_asks_erume_and_never_kills_while_delivering(world):
    from stoppred.tools.launcher import create_time, is_alive, kill_tree
    root, _, er = world
    port = _free_port()
    C.save_control(root, {"trio": {"erume_port": port}})
    (er / "scripts" / "bootstrap.mjs").write_text(FAKE_ERUME, encoding="utf-8")
    (er / "scripts" / "service.mjs").write_text(FAKE_SERVICE, encoding="utf-8")
    p = subprocess.Popen(["node", str(er / "scripts" / "bootstrap.mjs"), "--port", str(port)], cwd=er)
    try:
        t0 = time.monotonic()
        while not T.port_open(port) and time.monotonic() - t0 < 10:
            time.sleep(0.1)
        (er / "ui.pid").write_text(str(p.pid))
        T.write_record(root, {"started": {"erume": {"pid": p.pid, "create_time": create_time(p.pid)}}})
        lines = []

        def say(m, t, f=""):
            lines.append(f"{m} {t}")

        for code, word in ((4, "配信などの途中なので止めない"), (1, "止められなかった")):
            lines.clear()
            (er / "code.txt").write_text(str(code))
            assert T.stop(root, say=say) is False
            assert p.poll() is None and T.port_open(port), "配信の途中の erume を強制終了しない"
            assert any(word in s and "結果の配信登録" in s for s in lines), lines
            assert "erume" in T.read_record(root)["started"], "次の stop_all.bat でもう一度止められる"
        assert (er / "asked.txt").read_text() == f"stop --port {port}"
        (er / "code.txt").write_text("0")
        assert T.stop(root, say=say) is True, lines
        p.wait(10)
        assert T.read_record(root)["started"] == {}
    finally:
        if is_alive(p.pid) and p.poll() is None:
            kill_tree(p.pid)


def test_launcher_has_no_trio_flag():
    from stoppred.tools import launcher as L
    src = Path(L.__file__).read_text(encoding="utf-8")
    assert "--no-trio" in src and "check_trio" in src


def test_cli_status(world, capsys):
    root, _, _ = world
    from stoppred.__main__ import main
    assert main(["trio", "status", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "3アプリを一緒に起動" in out and "抽出ロイド君" in out and "erume" in out


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_settings_tab_saves(world):
    root, _, _ = world
    import tkinter as tk
    from stoppred.gui.settings import open_settings
    top = tk.Tk()
    try:
        w = open_settings(top, root, tab="一緒に起動")
        top.update()
        assert w.nb.tab(w.nb.select(), "text") == "一緒に起動"
        assert w.tr["enabled"].get() is True and w.tr_check.get() == "10"
        w.tr["erume"].set(False)
        w.tr["stop_together"].set(False)
        w.tr_check.set("2")                                         # 5 より短くはしない
        assert w._save_trio() is True                               # 「保存」のうち、このタブの分
        cfg = T.trio_config(root)
        assert cfg["erume"] is False and cfg["stop_together"] is False and cfg["check_sec"] == 5
    finally:
        top.destroy()
