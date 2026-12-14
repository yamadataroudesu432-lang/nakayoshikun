"""3アプリの見守りモニター（stoppred/appwatch.py・stoppred/gui/monitor_window.py）。

本物の抽出ロイド君・erume の代わりに、同じ形のもの（run/server.json ＋ 127.0.0.1 の小さな HTTP サーバー、
logs/daily/<今日>_result.log、config/config.json）を一時フォルダに作って、読み取り・状態の決まり方・秘密を出さないこと・
設定の保存・コマンド・画面（tkinter と画面があるときだけ）を確かめる。
"""
import json
import os
import shutil
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import appwatch as A

JST = timezone(timedelta(hours=9))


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
    er = base / "erume"
    (er / "scripts").mkdir(parents=True)
    (er / "scripts" / "deliver.mjs").write_text("", encoding="utf-8")
    (er / "config").mkdir()
    (root / "config" / "control.local.toml").write_text(
        f'[links]\nextractor_dir = "{ex.as_posix()}"\nerume_dir = "{er.as_posix()}"\n'
        f'[tne]\nenabled = false\n', encoding="utf-8")
    return root, ex, er


class _Fake:
    """抽出ロイド君の代わり（GET /api/jobs/active と /api/status/<id> だけ）。"""

    def __init__(self) -> None:
        self.active = {"job_id": None}
        self.status: dict = {}
        self.jobs: list = []
        self.hits: list[str] = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                fake.hits.append(self.path)
                if self.path == "/api/jobs/active":
                    body = fake.active
                elif self.path.startswith("/api/status/"):
                    body = fake.status
                elif self.path == "/api/jobs":
                    body = {"jobs": fake.jobs}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def fake_ex(world):
    root, ex, er = world
    f = _Fake()
    (ex / "run").mkdir()
    (ex / "run" / "server.json").write_text(json.dumps({"pid": os.getpid(), "port": f.port}), encoding="utf-8")
    yield f
    f.close()


def _w(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _iso(delta_sec: float = 0) -> str:
    return (datetime.now(JST) + timedelta(seconds=delta_sec)).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
def test_config_defaults_clamp_and_save(world):
    root, _, _ = world
    c = A.load_config(root)
    assert c == {**A.DEFAULTS}
    A.save_config(root, fps=99, poll_sec=0, topmost=True, nonsense=1)
    c = A.load_config(root)
    assert c["fps"] == 15 and c["poll_sec"] == 1 and c["topmost"] is True       # 範囲に収める・保存が残る
    text = (root / "config" / "control.local.toml").read_text(encoding="utf-8")
    assert "[appmonitor]" in text and "nonsense" not in text
    assert "[links]" in text                                                    # ほかの節は消さない


def test_control_toml_documents_every_key():
    text = (ROOT / "config" / "control.toml").read_text(encoding="utf-8")
    sec = text.split("[appmonitor]", 1)[1].split("\n[", 1)[0]
    for k in A.DEFAULTS:
        assert f"\n{k} = " in sec, k


# ---------------------------------------------------------------------------
# 仲良し君（out/monitor）
# ---------------------------------------------------------------------------
def test_nakayoshi_running_steps_eta_and_off(world):
    root, _, _ = world
    w = A.Watcher(root)
    st = w.nakayoshi()
    assert st.state == "off"                                                    # 状況モニターが無い
    _w(root / "out" / "monitor" / "watch.json",
       {"pid": os.getpid(), "running": {"title": "朝の処理", "trigger": "time", "started_at": _iso(-60),
                                        "steps": ["取り込み", "分析", "予想", "画像"], "step_index": 2, "step": "予想"},
        "last": None, "last_error": None})
    st = w.nakayoshi()
    assert st.state == "work" and st.done == 2 and st.total == 4 and st.pct == 50.0
    assert 50 <= st.eta <= 70 and "予想" in st.message                         # 60秒で2段 → 残り2段で約60秒
    # 動いていない PID の running は数えない（落ちた画面の古い状態）
    _w(root / "out" / "monitor" / "watch.json",
       {"pid": 999999, "running": {"title": "x", "steps": ["a"], "step_index": 0}, "last": None})
    assert w.nakayoshi().state == "off"


def test_nakayoshi_error_and_panic(world):
    root, _, _ = world
    w = A.Watcher(root)
    _w(root / "out" / "monitor" / "gui.json",
       {"pid": os.getpid(), "running": None,
        "last": {"title": "予想", "result": "error", "ended_at": _iso(-30)},
        "last_error": {"at": _iso(-30), "step": "予想（stop_next_day）", "exit_code": 2}})
    st = w.nakayoshi()
    assert st.state == "error" and "終了コード 2" in st.error
    # 実行中に失敗した手順があれば「あわてている」
    _w(root / "out" / "monitor" / "gui.json",
       {"pid": os.getpid(), "running": {"title": "朝の処理", "started_at": _iso(-60), "steps": ["a", "b"],
                                         "step_index": 1, "step": "b"},
        "last_error": {"at": _iso(-5), "step": "a", "exit_code": 2}})
    assert w.nakayoshi().state == "panic"
    # 古いエラー（error_hold_sec より前）は出さない
    _w(root / "out" / "monitor" / "gui.json",
       {"pid": os.getpid(), "running": None, "last_error": {"at": _iso(-7200), "step": "a", "exit_code": 2}})
    assert w.nakayoshi().state == "idle"


def test_nakayoshi_stall_makes_panic(world):
    root, _, _ = world
    w = A.Watcher(root, {**A.load_config(root), "stall_sec": 30})
    _w(root / "out" / "monitor" / "watch.json",
       {"pid": os.getpid(), "running": {"title": "t", "started_at": _iso(-100), "steps": ["a", "b"], "step_index": 0,
                                         "step": "a"}})
    assert w.nakayoshi().state in ("work", "run")
    key = "nakayoshi"
    mark, _t = w._moved[key]
    w._moved[key] = (mark, _t - 60)                                             # 60 秒進まなかったことにする
    st = w.nakayoshi()
    assert st.state == "panic" and "進んでいません" in st.message


# ---------------------------------------------------------------------------
# 抽出ロイド君（run/server.json ＋ 127.0.0.1 の読むだけの問い合わせ）
# ---------------------------------------------------------------------------
def test_extractor_off_without_server(world):
    root, ex, _ = world
    st = A.Watcher(root).extractor()
    assert st.state == "off" and "動いていません" in st.message


def test_extractor_progress_warn_and_finish(world, fake_ex):
    root, ex, _ = world
    w = A.Watcher(root)
    st = w.extractor()
    assert st.state == "idle"
    fake_ex.active = {"job_id": "j1", "mode": "batch"}
    fake_ex.status = {"id": "j1", "mode": "taisyaku", "state": "running", "done": 30, "total": 120, "percent": 25,
                      "eta": 300, "elapsed": 100, "current": "7203", "rows": 900, "skipped": 0, "failed_n": 0,
                      "logs": [{"t": "10:00:00", "level": "info", "msg": "7203 — 30 行"}]}
    st = w.extractor()
    assert st.state == "work" and st.pct == 25.0 and st.eta == 300 and "7203" in st.step
    assert A.progress_text(st) == "25%  30/120  あと約5分"
    # 新しい warn のログ → あわてる（鍵らしいものは伏せる）
    fake_ex.status = {**fake_ex.status, "done": 31, "logs": [
        {"t": "10:00:05", "level": "warn", "msg": "通信エラー https://x.example/?apikey=SECRET123 token=abc"}]}
    st = w.extractor()
    assert st.state == "panic" and "SECRET123" not in st.message and "abc" not in st.message
    assert any("log_offset=1" in h for h in fake_ex.hits)                       # 読んだ分のログは2度読まない
    # 終わりが近い → 走る
    w._ex_job["warn_at"] = 0
    fake_ex.status = {**fake_ex.status, "done": 110, "percent": 91, "eta": 20, "logs": []}
    assert w.extractor().state == "run"
    # 終わった → 最後の様子を1回読んで「終わった」
    fake_ex.active = {"job_id": None}
    fake_ex.status = {**fake_ex.status, "state": "done", "done": 120, "percent": 100}
    st = w.extractor()
    assert st.state == "done" and st.pct == 100.0


def test_extractor_error_and_batch(world, fake_ex):
    root, _, _ = world
    w = A.Watcher(root)
    fake_ex.active = {"job_id": "b1"}
    fake_ex.status = {"state": "running", "mode": "batch", "done": 5, "total": 10, "percent": 50, "eta": 10,
                      "elapsed": 5, "current": "x", "failed_n": 0, "logs": [],
                      "batch": {"step": 3, "steps": 4, "done_steps": 2, "left_steps": 2, "label": "JPX"}}
    st = w.extractor()
    assert st.pct == pytest.approx(62.5) and st.eta is None and "一括 3/4 段" in st.detail[0]
    fake_ex.status = {**fake_ex.status, "failed_n": 3}
    assert w.extractor().state == "panic"                                       # 失敗が増えた
    fake_ex.active = {"job_id": None}
    fake_ex.status = {"state": "blocked", "mode": "batch", "note": "アクセス制限"}
    st = w.extractor()
    assert st.state == "error" and "アクセス制限" in st.error


def test_extractor_short_job_between_polls(world, fake_ex):
    """問い合わせの間に始まって終わった短いジョブも、取得の履歴（/api/jobs）から「終わった」「エラー」を出す。"""
    root, _, _ = world
    w = A.Watcher(root)
    fake_ex.jobs = [{"id": "s1", "mode": "ewscan", "state": "done", "finished_at": datetime.now().isoformat(timespec="seconds")}]
    st = w.extractor()
    assert st.state == "done" and "ewscan" in st.message
    w._ex_job["jobs_at"] = 0
    fake_ex.jobs = [{"id": "s2", "mode": "jpx", "state": "error", "note": "表が見つからない",
                     "finished_at": (datetime.now() + timedelta(seconds=2)).isoformat(timespec="seconds")}]
    st = w.extractor()
    assert st.state == "error" and "表が見つからない" in st.error
    n = sum(1 for h in fake_ex.hits if h == "/api/jobs")
    w.extractor()
    assert sum(1 for h in fake_ex.hits if h == "/api/jobs") == n                 # 履歴は 10 秒に1回まで


def test_extractor_settings_never_show_secrets(world):
    root, ex, _ = world
    _w(ex / "settings.json", {"trigger_enabled": True, "trigger_times": ["05:30", "17:30"],
                              "alphavantage_api_key": "SECRET-KEY-1", "dow_cookie": "SECRET-COOKIE",
                              "jquants_password": "SECRET-PW"})
    rows = dict(A.Watcher(root).settings()["extractor"])
    assert rows["自動トリガー"] == "オン" and rows["トリガーの時刻"] == "05:30、17:30"
    dumped = json.dumps(A.Watcher(root).poll()["extractor"].to_dict(), ensure_ascii=False)
    assert "SECRET" not in dumped


# ---------------------------------------------------------------------------
# erume（logs/daily のログの終わり）
# ---------------------------------------------------------------------------
LOG_RUN = """
════════
毎日の配信: 結果（2026-12-14）  開始 2026/12/14 22:00:00
════════
進め方: 確認だけ（保存しない）／画像: 仲良し君の出力から作る
────
[1] 画像の取り込み
────
[2] 配信計画
"""


def test_parse_erume_log():
    i = A.parse_erume_log(LOG_RUN)
    assert i["running"] and i["step"] == 2 and i["step_title"] == "配信計画"
    i = A.parse_erume_log(LOG_RUN + "\n✗ 停止しました（終了コード 6）\n\n毎日の配信: 終了 2026/12/14 22:03:00（終了コード 6）→ logs/x\n")
    assert not i["running"] and i["code"] == 6 and "停止しました" in i["error"]
    # 2回目の開始で前の回の結果は消える
    i = A.parse_erume_log("毎日の配信: 終了 x（終了コード 1）\n" + LOG_RUN)
    assert i["running"] and i["code"] is None
    assert A.parse_erume_log("関係ない行\n") == {}
    # 休場日・営業日の判定の失敗は「終了」の行が無い（本物の erume の daily.mjs で確かめた形）
    head = "毎日の配信: 予想結果（2026-12-13）  開始 2026/12/14 20:01:08\n"
    i = A.parse_erume_log(head + "💤 2026-12-13 は市場が休み（日曜）のため配信しません\n")
    assert not i["running"] and i["code"] == 3
    i = A.parse_erume_log(head + "✗ 営業日を判定できません: Traceback (most recent call last):\n  File x\n"
                          "    import jpholiday\nModuleNotFoundError: No module named 'jpholiday'\n")
    assert not i["running"] and i["code"] == 1
    assert i["error"] == "営業日を判定できません（ModuleNotFoundError: No module named 'jpholiday'）"


def test_erume_states_and_settings(world):
    root, _, er = world
    _w(er / "config" / "config.json", {"schedule": {"runs": [{"kind": "result", "time": "22:00", "enabled": True},
                                                             {"kind": "morning", "time": "07:30", "enabled": False}],
                                                    "mode": "check", "source": "predictor", "waitMin": 30}})
    w = A.Watcher(root)
    st = w.erume()
    assert st.state == "idle" and "まだ" in st.message
    log = er / "logs" / "daily" / f"{datetime.now():%Y-%m-%d}_result.log"
    _w(log, LOG_RUN)
    st = w.erume()
    assert st.state == "work" and st.done == 2 and st.total == 3 and "配信計画" in st.step
    _w(log, LOG_RUN + "\n毎日の配信: 終了 x（終了コード 6）→ logs\n")
    st = w.erume()
    assert st.state == "error" and "画面が変わって" in st.error
    _w(log, LOG_RUN + "\n毎日の配信: 終了 x（終了コード 0）→ logs\n")
    # 直前と同じ大きさの書き直しなので、Windows の粗い時刻だと更新時刻まで同じになり、読み直しの印（大きさ・時刻）が
    # 変わらないことがある（CI で2回続けて落ちた）。本物のログは足していくだけなので、ここだけ時刻を進める
    import os
    t = log.stat().st_mtime + 2
    os.utime(log, (t, t))
    assert w.erume().state == "done"
    rows = dict(w.settings(force=True)["erume"])
    assert rows["毎日の配信（結果）"] == "22:00 オン" and rows["毎日の配信（朝の予想）"] == "07:30 オフ"
    assert rows["進め方"] == "確認だけ"


def test_erume_missing_folder(tmp_path):
    root = tmp_path / "r"
    shutil.copytree(ROOT / "config", root / "config")
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    (root / "config" / "control.local.toml").write_text(
        f'[links]\nerume_dir = "{(tmp_path / "nothing").as_posix()}"\n[tne]\nenabled = false\n', encoding="utf-8")
    assert A.Watcher(root).erume().state == "off"


# ---------------------------------------------------------------------------
# デモ・コマンド
# ---------------------------------------------------------------------------
def test_demo_covers_every_state():
    seen = {k: set() for k in A.APPS}
    t = 0.0
    while t < A.DEMO_LOOP:
        for k, s in A.demo_states(t).items():
            seen[k].add(s.state)
            assert s.settings and s.where.startswith("デモ")
        t += 0.5
    every = set().union(*seen.values())
    assert every == set(A.STATE_LABEL)                                          # 7つの状態が全部出る
    assert {"work", "run", "panic", "done", "idle"} <= seen["extractor"]
    assert "error" in seen["erume"] and "off" in seen["erume"]


def test_cli_once_and_json(world, capsys):
    root, _, _ = world
    from stoppred.__main__ import main
    assert main(["appmonitor", "--json", "--demo", "--root", str(root)]) == 0
    d = json.loads(capsys.readouterr().out)
    assert set(d) == set(A.APPS) and d["extractor"]["label"]
    assert main(["appmonitor", "--once", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "■ 抽出ロイド君" in out and "■ erume" in out


def test_cli_disabled(world, capsys):
    root, _, _ = world
    A.save_config(root, enabled=False)
    from stoppred.__main__ import main
    assert main(["appmonitor", "--root", str(root)]) == 0
    assert "使わない設定" in capsys.readouterr().out


def test_poll_never_raises(world, monkeypatch):
    root, _, _ = world
    w = A.Watcher(root)
    monkeypatch.setattr(w, "erume", lambda: 1 / 0)
    res = w.poll()
    assert res["erume"].state == "panic" and "ZeroDivisionError" in res["erume"].message


# ---------------------------------------------------------------------------
# 画面（tkinter と画面があるときだけ）
# ---------------------------------------------------------------------------
def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_window_demo_animates_and_stops_when_hidden(world):
    import time
    import tkinter as tk
    from stoppred.gui import monitor_window as M
    root, _, _ = world
    tkr = tk.Tk()
    try:
        mon = M.AppMonitor(tkr, root, demo=True, toplevel=False)
        for t in (20, 36, 42, 60, 80, 92):                                      # あわてる・走る・終わる・作業中・エラー
            mon.t0 = time.monotonic() - t            # デモの時計（0.5 秒ごとの _demo_tick）も同じ時刻にそろえる
            mon.apply(A.demo_states(t))
            for _ in range(3):
                tkr.update()
                mon._tick()
        ln = mon.lanes["erume"]
        assert ln.st.state == "error" and "画面が変わって" in mon.cv.itemcget(ln.bub_t, "text")
        x0 = mon.lanes["nakayoshi"].robot.cv.coords(mon.lanes["nakayoshi"].robot.head)
        assert x0 and len(x0) == 4
        assert "抽出ロイド君" in mon.set_txt.get("1.0", "end")
        # 隠したら（最小化も同じ扱い）アニメを止める（1 秒に1回見るだけ）
        tkr.withdraw()                                                          # 画面の管理役が無い環境でも隠れる形で
        tkr.update()
        mon._tick()
        assert mon.visible is False
        # 設定の保存（なめらかさ・いつも手前）
        mon.fps_var.set(5)
        mon._num_changed()
        mon.top_var.set(True)
        mon._top_toggled()
        c = A.load_config(root)
        assert c["fps"] == 5 and c["topmost"] is True
        mon.close()
        assert mon.stop.is_set()
    finally:
        try:
            tkr.destroy()
        except tk.TclError:
            pass


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_window_real_mode_reads_in_background(world, fake_ex):
    import time
    import tkinter as tk
    from stoppred.gui import monitor_window as M
    root, _, _ = world
    fake_ex.active = {"job_id": "j9"}
    fake_ex.status = {"state": "running", "mode": "jpx", "done": 3, "total": 10, "percent": 30, "eta": 70,
                      "elapsed": 30, "current": "9984", "failed_n": 0, "logs": []}
    tkr = tk.Tk()
    try:
        mon = M.AppMonitor(tkr, root, demo=False, toplevel=False)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 5 and mon.lanes["extractor"].st.state != "work":
            tkr.update()
            time.sleep(0.05)
        assert mon.lanes["extractor"].st.state == "work"
        assert "30%" in mon.cv.itemcget(mon.lanes["extractor"].prog_t, "text")
        mon.close()
        mon.thread.join(3)
        assert not mon.thread.is_alive()                                        # 閉じたら読み込みのスレッドも終わる
    finally:
        try:
            tkr.destroy()
        except tk.TclError:
            pass


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_main_window_menu_opens_one_monitor(world):
    """メイン画面の「表示 → 3アプリの見守りモニター」: 1つだけ開く・2回目は前に出すだけ・別の窓で開いていれば開かない。"""
    from stoppred.gui.app import App
    root, _, _ = world
    app = App(root, None)
    try:
        app.tk.update()
        app.open_appmonitor(demo=True)
        first = app.appmon
        assert first is not None and first.alive() and first.cfg["demo"] is True
        app.open_appmonitor(demo=True)
        assert app.appmon is first                                              # 2つ目は作らない
        # 開いている間は monitor.bat（別のプロセス）は2つ目を開かずに終わる
        import subprocess
        r = subprocess.run([sys.executable, "-m", "stoppred", "appmonitor", "--root", str(root)], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0 and "もう開いています" in r.stdout
        first.close()
        assert app.appmon is None and app.appmon_lock is None
        app._appmon_start_toggled()                                             # メニューのチェック → 保存
        assert A.load_config(root)["open_on_start"] is bool(app.appmon_start_var.get())
    finally:
        app.on_close()
