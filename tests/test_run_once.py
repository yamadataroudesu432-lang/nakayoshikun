"""1度に1つ（core/runlock.py）と統合運転の札（core/runticket.py）。N-10。合成データだけ。"""
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import ROOT
from stoppred import api
from stoppred.contracts import EXIT_BUSY
from stoppred.control import load_control
from stoppred.core import runlock, runticket
from stoppred.evaluate.judge import run_judge
from stoppred.watch import Watcher

JST = timezone(timedelta(hours=9))
DAY = "2026-12-08"
NOW = datetime(2026, 12, 8, 6, 0, tzinfo=JST)


def ticket(base, day=DAY, until=f"{DAY}T08:55:00+09:00", text=None, **kw):
    p = base / runticket.LINK_DIR / runticket.NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text if text is not None else json.dumps(
        {"schema_version": "tool-link/1", "data_type": "run.ticket", "run_id": "20261208-morning-01",
         "target_date": day, "session": "morning", "started_at": f"{DAY}T05:30:00+09:00", "expires_at": until} | kw,
        ensure_ascii=False), encoding="utf-8")
    return p


@pytest.fixture
def tne(tmp_path, monkeypatch):
    base = tmp_path / "T_N_E"
    base.mkdir()
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(base))
    return base


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "app"
    for d in ("config", "strategies"):
        shutil.copytree(ROOT / d, r / d, ignore=shutil.ignore_patterns("*.local.toml"))
    return r


# ---- 札 ----------------------------------------------------------------------
def test_ticket_states(tne, root):
    def state(now=NOW):
        return runticket.check(root, now)[0]
    assert state() == runticket.OFF                                           # 札が無い
    ticket(tne)
    s, why = runticket.check(root, NOW)
    assert s == runticket.ACTIVE and "08:55" in why and "朝" in why
    assert state(datetime(2026, 12, 8, 8, 55, tzinfo=JST)) == runticket.OFF    # 期限切れ
    assert state(datetime(2026, 12, 7, 21, 30, tzinfo=timezone.utc)) == runticket.ACTIVE    # 日本時間で見る
    ticket(tne, day="2026-12-07")
    assert state() == runticket.OFF                                           # 別の日
    for bad in ("{", "[]", '{"target_date": "2026-12-08"}', '{"target_date": 1}'):
        ticket(tne, text=bad)
        s, why = runticket.check(root, NOW)
        assert s == runticket.BROKEN and "読めません" in why
    (root / "config" / "control.local.toml").write_text("[link]\nticket = false\n", encoding="utf-8")
    assert state() == runticket.OFF                                           # 設定で見ない


@pytest.mark.skipif(sys.platform.startswith("win"), reason="bash のスクリプト")
@pytest.mark.parametrize("script", ["daily_predict.sh", "daily_judge.sh"])
def test_daily_scripts_are_held_only_by_a_valid_ticket(tmp_path, tne, script):
    """本物の Python の代わりに、呼ばれた命令を書き残す小さなものを使う（ticket だけは本物）。"""
    r = tmp_path / "repo"
    shutil.copytree(ROOT / "scripts", r / "scripts")
    fake = tmp_path / "py"
    fake.write_text(f'#!/bin/sh\necho "$3" >> "{tmp_path}/calls"\n[ "$3" = ticket ] && cd "{ROOT}" && exec "{sys.executable}" "$@"\nexit 0\n',
                    encoding="utf-8")
    fake.chmod(0o755)
    env = {**os.environ, "PYTHON": str(fake), "WAIT_MIN": "0"}

    def calls(*args):
        (tmp_path / "calls").unlink(missing_ok=True)
        assert subprocess.run(["bash", str(r / "scripts" / script), *args], env=env).returncode == 0
        return (tmp_path / "calls").read_text(encoding="utf-8").split()
    work = "predict" if "predict" in script else "judge"
    assert calls().count(work) == 3                                           # 札が無い → 3パターンを1回ずつ
    now = datetime.now(JST)
    p = ticket(tne, day=now.date().isoformat(), until=(now + timedelta(minutes=5)).isoformat())
    if (now + timedelta(minutes=5)).date() == now.date():
        assert calls() == ["ticket"] + ["backup"] * (work == "judge")                                          # 予約は 0 回
        assert "見送る" in (r / "out" / "daily.log").read_text(encoding="utf-8")
    assert calls(now.date().isoformat()).count(work) == 3                      # 日付を渡して手で流したら通す
    p.unlink()
    assert calls().count(work) == 3


def test_watch_is_held_then_goes_on(tne, root):
    made, logs, now = [], [], {"t": NOW}
    ctl = load_control(root)
    ctl["trigger"].update(on_time=True, times=["06:00"], time_collect=False)
    raw = root / "data" / "raw" / DAY
    raw.mkdir(parents=True)
    (raw / "a.csv").write_text("x", encoding="utf-8")
    old = NOW.timestamp() - 3600
    os.utime(raw / "a.csv", (old, old))
    w = Watcher(root, now=lambda: now["t"], log=logs.append, control=ctl, types=lambda d: 0,
                predict=lambda d, s, raw, notify: made.append(s) or 0,
                analyze=lambda d, raw: {"can_predict": True, "level_text": "", "confidence": 1})
    ticket(tne)
    for _ in range(3):
        w.poll(once=True)
    assert made == [] and sum("見送る" in x for x in logs) == 2                 # 時刻と、ファイルが入った時。1回ずつ書く
    now["t"] = NOW.replace(hour=8, minute=0)
    ticket(tne, until=f"{DAY}T07:30:00+09:00")                                # 期限が切れたら、いつもどおり
    w.poll(once=True)
    assert made


def test_commands_ignore_the_ticket(tne, synth_raw, tmp_path):
    ticket(tne, day=datetime.now(JST).date().isoformat(), until="2999-01-01T00:00:00+09:00")
    r = api.run_predict(DAY, raw_dir=synth_raw, out_root=tmp_path / "out", history_dir=tmp_path / "h", now=NOW)
    assert r.exit_code in (0, 4)


# ---- 1度に1つ ------------------------------------------------------------------
def test_second_one_writes_nothing(synth_raw, tmp_path):
    out = tmp_path / "out"

    def go():
        return api.run_predict(DAY, raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h", now=NOW)
    assert go().exit_code in (0, 4)
    before = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    with runlock.hold(ROOT, DAY, "stop_next_day", out) as got:
        assert got
        r = go()
        assert r.exit_code == EXIT_BUSY and r.payload is None and "ほかで動いています" in r.context.error["message"]
        j = run_judge(DAY, raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h")
        assert j.exit_code == EXIT_BUSY                                       # 予想の最中は答え合わせもしない
        assert {p: p.read_bytes() for p in out.rglob("*") if p.is_file()} == before
        assert api.run_predict(DAY, "hold_1week", raw_dir=synth_raw, out_root=out,
                               history_dir=tmp_path / "h", now=NOW).exit_code != EXIT_BUSY     # 別のパターンは通る
        assert api.run_predict(DAY, raw_dir=synth_raw, out_root=out, history_dir=tmp_path / "h", now=NOW,
                               write=False).payload                           # 書かない呼び方は止めない
    assert go().exit_code in (0, 4)                                           # 終われば次が通る


def test_two_processes_only_one_runs(synth_raw, tmp_path):
    cmd = [sys.executable, "-m", "stoppred", "predict", "--date", DAY, "--raw", str(synth_raw), "--out", str(tmp_path / "out")]
    code = ("import sys, time; from stoppred.core.runlock import hold\n"
            f"with hold({str(ROOT)!r}, {DAY!r}, 'stop_next_day', {str(tmp_path / 'out')!r}) as g:\n"
            " print(g, flush=True); sys.stdin.readline()")
    first = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert first.stdout.readline().strip() == "True"
    assert subprocess.run(cmd, cwd=ROOT, capture_output=True).returncode == EXIT_BUSY
    first.kill()                                                              # 途中で落ちても鍵は残らない
    first.wait()
    assert subprocess.run(cmd, cwd=ROOT, capture_output=True).returncode in (0, 4)


def test_lock_off_and_unwritable(root, monkeypatch):
    from stoppred import watch
    with runlock.hold(root, DAY, "s") as a, runlock.hold(root, DAY, "s") as b:
        assert (a, b) == (True, False)
    (root / "config" / "control.local.toml").write_text("[link]\nlock = false\n", encoding="utf-8")
    with runlock.hold(root, DAY, "s") as a, runlock.hold(root, DAY, "s") as b:
        assert (a, b) == (True, True)
    (root / "config" / "control.local.toml").unlink()

    def boom(self):
        raise PermissionError("書けない")
    monkeypatch.setattr(watch.SingleInstance, "acquire", boom)
    with runlock.hold(root, DAY, "s") as a:
        assert a is True


def test_same_out_has_one_key(root):
    assert runlock.lock_path(root, DAY, "s") == runlock.lock_path(root, DAY, "s", root / "out")
    assert runlock.lock_path(root, DAY, "s") != runlock.lock_path(root, DAY, "s", root / "試し")
    assert date.fromisoformat(DAY)
