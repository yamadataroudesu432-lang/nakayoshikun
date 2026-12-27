"""統合自動運転（stoppred/autopilot.py）。順番・止め方・続きから・二重配信の防止。

各ツールは、同じ入口のコマンドを受けて同じ場所に同じ形の記録を書く偽物（World.run）に替える。
本物の4ツールを通した確かめは docs/TEST_REPORT.md（TEST-AUTOPILOT）。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from stoppred import autopilot as A
from stoppred import flightcheck

ROOT = Path(__file__).resolve().parents[1]
T = date(2026, 12, 8)          # 火曜
D = date(2026, 12, 7)
LOCAL = ("[deliver]\nmode = \"{mode}\"\n[preflight]\nmin_free_gb = 0\n[run]\nretry_wait_min = 5\n")


def put(p: Path, body) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return p


class World:
    """4ツールのフォルダと、流されたコマンドの記録。fail[名前] に終了コードを入れるとその回だけ失敗する。"""

    def __init__(self, base: Path):
        self.root, self.ex, self.er, self.ko = (base / n for n in ("nk", "ex", "er", "ko"))
        shutil.copytree(ROOT / "config", self.root / "config", ignore=shutil.ignore_patterns("*.local.toml"))
        self.mode("off")
        for d in (self.root, self.ex, self.er, self.ko):
            put(d / "VERSION", "1.0.0")
        for n in ("register_status.mjs", "check_sent.mjs", "pre_approval.mjs"):
            put(self.er / "scripts" / n, "")
        self.unresolved: list = []       # erume の「結果が分からない配信」
        self.sent = (7, {"confirmed": False, "results": [{"seen": "missing"}]})
        put(self.root / "config" / "collect.local.toml", f"extractor_out = '{(self.ex / 'output').as_posix()}'\n")
        put(self.root / "config" / "control.local.toml", f"[links]\nerume_dir = '{self.er.as_posix()}'\n")
        put(self.ex / "cli.py", "")
        (self.ex / "output" / "manifest").mkdir(parents=True)
        put(self.er / "scripts" / "deliver.mjs", "")
        put(self.er / "config" / "config.json", {"manifest": "output/manifest.json"})
        put(self.ko / "app" / "cli.py", "")
        put(self.ko / "app" / "mado.py", "")
        self.now = datetime(2026, 12, 8, 5, 45)
        self.calls: list[str] = []
        self.asked: list[str] = []
        self.send_at = "2026-12-08T13:00:00.000Z"      # 日本時間 22:00
        self.fail: dict[str, list[int]] = {}
        self.market = D.isoformat()
        self.ready = True
        self.pressed = True              # code=N のとき、登録のボタンを押したあとか
        self.deliver = "register"        # erume の動き: register / nothing（登録記録なしで 0） / code=N

    def mode(self, m: str, extra: str = "") -> None:
        put(self.root / "config" / "autopilot.local.toml", LOCAL.format(mode=m) + extra)

    def manifest(self, state="done", mode="batch_stop_pre", at: datetime | None = None, **kw) -> None:
        at = at or self.now
        put(self.ex / "output" / "manifest" / f"{at:%Y%m%d_%H%M%S}_{mode}.json",
            {"mode": mode, "state": state, "started_at": at.isoformat(), "note": "",
             "finished_at": None if state == "running" else at.isoformat(),
             "files": [{"path": "jpx_日報_株式相場表.csv", "source": "JPX", "sheet": "日報_株式相場表",
                        "market_date": self.market}], **kw})

    def name(self, cmd: list[str]) -> str:
        c = [x for x in cmd[1:] if x != "-m"]
        if c[0] == "stoppred":
            return " ".join(c[1:3]) if c[1] == "types" else c[1] + (f":{c[c.index('--strategy') + 1]}" if "--strategy" in c else "")
        if c[0] == "app.cli":
            return f"store:{c[2]}"
        return {"app.ops": "ops", "cli.py": "extract"}.get(c[0]) or Path(c[1]).stem

    def run(self, cmd, cwd, log, timeout, should_stop):
        if Path(cmd[1]).stem in ("register_status", "check_sent", "pre_approval"):
            return self.ask(cmd)
        n = self.name(cmd)
        self.calls.append(n)
        if self.fail.get(n):
            code = self.fail[n].pop(0)
            return code, f"✗ {n} の失敗"
        day = self.root / "out" / T.isoformat()
        if n == "extract":
            self.manifest(mode=cmd[cmd.index("--mode") + 1])
        elif n == "collect":
            judge = "judge" in cmd
            m = sorted((self.ex / "output" / "manifest").glob("*.json"))[-1].name
            put(self.root / "data" / "raw" / T.isoformat() / ("collect_judge.json" if judge else "collect.json"),
                {"names": ["jpx_日報_株式相場表.csv"], "manifests": [{"file": m}],
                 "files": [{"name": "x", "src": "C:\\out\\jpx_日報_株式相場表.csv"}]})
        elif n == "readiness":
            return (0 if self.ready else 4), "注意\n" + json.dumps(
                {"can_predict": self.ready, "can_substitute": True, "level_text": "予想できる", "confidence": 0.9, "note": "",
                 "inputs": [{"label": "全銘柄株価", "required": True, "status": "ok" if self.ready else "missing"}]})
        elif n.startswith(("predict:", "judge:")):
            kind, st = n.split(":")
            put(day / st / f"{kind}.json", {"target_date": T.isoformat(), "trade_date": D.isoformat(), "n": len(self.calls), "rule_version": "v4",
                                            "generated_at": self.now.isoformat() + "+09:00",
                                            "stop_high": [{"code": "7203"}], "stop_low": [{"code": "9984"}]})
            put(day / st / "status.json", {"ok": True, "factcheck": {"ok": True}})
            put(day / st / ("_DONE" if kind == "predict" else "_JUDGED"), "")
        elif n == "import_images":
            src, img = put(self.er / "提供画像" / "a.png", "img"), put(self.er / "output" / "images" / "a.png", "img")
            put(self.er / "output" / "manifest.json",
                [{"variant": A.VARIANT[cmd[cmd.index("--kind") + 1].replace("result", "close")], "date": T.isoformat(),
                  "source": str(src), "imagePath": str(img), "sha256": hashlib.sha256(b"img").hexdigest()}])
        elif n == "plan_delivery":
            kind = cmd[cmd.index("--kind") + 1]
            put(self.er / "output" / "plan.json", [{"kind": kind, "date": T.isoformat(), "imageSha256": hashlib.sha256(b"img").hexdigest()}])
        elif n == "erume":
            self.erume_args = cmd
            if self.deliver.startswith("code="):
                self.unresolved = [{"state": "RESULT_UNKNOWN"}] if self.pressed else []
                return int(self.deliver[5:]), "✗ 画面が変わった"
            if self.deliver == "register":
                self.register(cmd[cmd.index("--kind") + 1])
        return 0, "ok"

    def ask(self, cmd) -> tuple[int, str]:
        """erume に様子を聞くコマンド（何も変えない）。"""
        self.asked.append(Path(cmd[1]).stem)
        if "check_sent" in cmd[1]:
            return self.sent[0], json.dumps(self.sent[1])
        reg = (self.er / "output" / "registered.json").is_file()
        d = {"registered": reg, "state": "RESULT_UNKNOWN" if self.unresolved else "REGISTERED" if reg else None,
             "attempt": {"sendAt": self.send_at} if reg else None, "unresolved": self.unresolved}
        return (7 if self.unresolved else 0), json.dumps(d)

    def register(self, kind="morning") -> None:
        put(self.er / "output" / "registered.json", [{"kind": kind, "date": T.isoformat(), "name": "x", "at": "x"}])

    def go(self, slot="morning", **kw) -> str:
        return A.fly(self.root, slot, T, clock=lambda: self.now, runner=self.run, **kw)

    def st(self, slot="morning") -> dict:
        return json.loads(A.state_path(self.root, T, slot).read_text(encoding="utf-8"))

    def step(self, name: str, slot="morning") -> str:
        return self.st(slot)["steps"][name]["state"]


@pytest.fixture
def w(tmp_path, monkeypatch):
    from stoppred import erume_deliver, gapfill
    monkeypatch.setattr(gapfill, "active_job", lambda app: None)
    monkeypatch.setattr(erume_deliver, "erume_screen_up", lambda root: True)
    monkeypatch.setattr(shutil, "which", lambda n: "node")
    monkeypatch.delenv("STOPPRED_ERUME_DIR", raising=False)
    monkeypatch.setattr(flightcheck, "tz_hours", lambda: 9)
    return World(tmp_path)


def test_morning_order_and_default_never_delivers(w):
    assert A.load_config(ROOT)["deliver"]["mode"] == "forbid"           # 配った設定では配信しない
    assert w.go() == "done"
    assert w.calls == ["ops", "extract", "collect", "readiness", "store:extractor_files", "predict:stop_next_day",
                       "predict:hold_1week", "predict:long_term", "types run", "store:nakayoshikun",
                       "import_images", "plan_delivery", "store:erume"]
    assert w.step("deliver") == "off"
    n = len(w.calls)
    assert w.go() == "done" and len(w.calls) == n                      # 終わった運転は何も流し直さない


def test_close_judges_then_prepares_result(w):
    w.now, w.market = datetime(2026, 12, 8, 17, 45), T.isoformat()
    w.mode("register")
    assert w.go("close") == "done"
    assert [c for c in w.calls if ":" in c or c in ("extract", "erume", "types judge")] == [
        "extract", "store:extractor_files", "judge:stop_next_day", "judge:hold_1week", "judge:long_term", "types judge",
        "store:nakayoshikun", "erume", "store:erume"]


def test_existing_extraction_is_used_not_repeated(w):
    w.manifest(at=datetime(2026, 12, 8, 5, 30))
    assert w.go() == "done" and "extract" not in w.calls


def test_waits_for_running_extraction_and_ignores_dead_one(w):
    w.manifest(state="running", at=datetime(2026, 12, 8, 5, 30), pid=os.getpid())
    assert w.go() == "waiting" and "extract" not in w.calls
    assert w.st()["steps"]["extract"]["attempts"] == 0                 # 待っただけの回は数えない
    w.manifest(state="running", at=datetime(2026, 12, 8, 5, 30), pid=2 ** 22 + 1)
    assert w.go() == "done" and w.calls.count("extract") == 1


def test_blocked_source_is_not_hit_again(w):
    w.manifest(state="blocked", at=datetime(2026, 12, 8, 5, 30))
    assert w.go() == "blocked" and "extract" not in w.calls


def test_no_extraction_after_deadline(w):
    w.now = datetime(2026, 12, 8, 8, 31)
    assert w.go() == "blocked" and "extract" not in w.calls and w.step("extract") == "failed"


def test_extract_retries_then_stops(w):
    w.fail["extract"] = [1, 1, 1, 1]
    assert w.go() == "waiting"
    assert w.go() == "waiting" and w.calls.count("extract") == 1       # 間を空ける
    for _ in range(2):
        w.now += timedelta(minutes=6)
        res = w.go()
    assert res == "blocked" and w.calls.count("extract") == 3
    assert not [c for c in w.calls if c.startswith("predict")]


@pytest.mark.parametrize("why", ["old", "missing"])
def test_bad_data_never_reaches_predict(w, why):
    w.market, w.ready = ("2026-12-04", True) if why == "old" else (D.isoformat(), False)
    for _ in range(4):
        w.go()
        w.now += timedelta(minutes=6)
    assert w.step("collect") == "failed" and not [c for c in w.calls if c.startswith("predict")]
    assert ("古い" if why == "old" else "全銘柄株価") in w.st()["steps"]["collect"]["why"]


def test_substitute_only_when_allowed(w):
    w.ready = False
    w.mode("off", "allow_substitute = true\n")
    assert w.go() == "done" and w.st()["substitute"] is True


def test_predict_failure_never_reaches_erume(w):
    w.mode("register")
    w.fail["predict:stop_next_day"] = [5, 5, 5]
    for _ in range(4):
        res = w.go()
        w.now += timedelta(minutes=6)
    assert res == "blocked" and not {"import_images", "erume"} & set(w.calls)


def test_side_strategy_failure_does_not_stop(w):
    w.fail["predict:long_term"] = [1]
    assert w.go() == "done" and "long_term" in w.st()["steps"]["predict"]["why"]


def test_factcheck_mismatch_blocks_result(w):
    w.now, w.market = datetime(2026, 12, 8, 17, 45), T.isoformat()
    run = w.run

    def bad(cmd, *a):
        r = run(cmd, *a)
        if w.calls[-1] == "judge:stop_next_day":
            put(w.root / "out" / T.isoformat() / "stop_next_day" / "status.json", {"ok": True, "factcheck": {"ok": False, "problems": 2}})
        return r
    w.run = bad
    assert w.go("close") == "blocked" and w.step("predict", "close") == "held" and "import_images" not in w.calls


def test_register_once(w):
    w.mode("register")
    assert w.go() == "done" and w.go() == "done" and w.calls.count("erume") == 1
    A.state_path(w.root, T, "morning").unlink()                        # 運転の記録を失っても erume の記録で止まる
    assert w.go() == "done" and w.calls.count("erume") == 1


def test_registered_elsewhere_keeps_prediction(w):
    w.mode("register")
    w.go()
    before = (w.root / "out" / T.isoformat() / "stop_next_day" / "predict.json").read_bytes()
    A.state_path(w.root, T, "morning").unlink()
    w.now += timedelta(minutes=30)
    w.go()
    assert (w.root / "out" / T.isoformat() / "stop_next_day" / "predict.json").read_bytes() == before


@pytest.mark.parametrize("deliver, pressed, state", [
    ("code=1", True, "confirm"), ("code=6", True, "confirm"), ("code=7", True, "confirm"), ("code=124", False, "confirm"),
    ("code=1", False, "held"), ("code=6", False, "held"), ("code=4", False, "held"), ("nothing", False, "held")])
def test_unclear_delivery_is_never_repeated(w, deliver, pressed, state):
    """登録のボタンを押したかは、終了コードではなく erume の途中の記録で決める。"""
    w.mode("register")
    w.deliver, w.pressed = deliver, pressed
    assert w.go() == "blocked" and w.step("deliver") == state
    w.now += timedelta(minutes=30)
    assert w.go() == "blocked" and w.calls.count("erume") == 1


def test_crash_during_delivery_needs_a_person(w, capsys):
    w.mode("register")
    run = w.run

    def crash(cmd, *a):
        if w.name(cmd) == "erume":
            raise KeyboardInterrupt
        return run(cmd, *a)
    w.run = crash
    with pytest.raises(KeyboardInterrupt):
        w.go()
    w.run = run
    assert w.go() == "blocked" and w.step("deliver") == "confirm" and "erume" not in w.calls
    assert A.edit(w.root, "morning", T, lambda st: A.reset(st, None)) == 1            # やり直しでは越えられない
    assert A.edit(w.root, "morning", T, lambda st: A.reset(st, "predict")) == 1
    assert A.edit(w.root, "morning", T, A._resolve("unsent")) == 0
    assert w.go() == "done" and w.calls.count("erume") == 1


def test_resolve_sent_does_not_send(w):
    w.mode("register")
    w.deliver = "code=1"
    w.go()
    assert A.edit(w.root, "morning", T, A._resolve("sent")) == 0
    assert w.go() == "done" and w.calls.count("erume") == 1
    assert A.edit(w.root, "morning", T, lambda st: A.reset(st, "predict")) == 1       # 配信後は前からやり直せない


def test_crash_in_safe_step_resumes_there(w):
    run = w.run

    def crash(cmd, *a):
        if w.name(cmd) == "predict:stop_next_day":
            raise KeyboardInterrupt
        return run(cmd, *a)
    w.run = crash
    with pytest.raises(KeyboardInterrupt):
        w.go()
    w.run = run
    assert w.step("predict") == "running" and w.go() == "done"
    run = json.loads(next((w.root / "out" / "autopilot").rglob("run.json")).read_text(encoding="utf-8"))
    assert run["wrong_moves"] == []                       # 途中で切れた工程は「やり直し」を通る
    assert w.calls.count("extract") == 1 and w.calls.count("collect") == 1


def test_dry_run_then_real_run_only_delivers(w):
    w.mode("register")
    assert w.go(dry_run=True) == "done" and "erume" not in w.calls
    n = len(w.calls)
    assert w.go() == "done" and w.calls[n:] == ["erume", "store:erume"]


def test_late_or_changed_is_not_delivered(w):
    w.mode("register")
    w.go(dry_run=True)
    art = w.root / "out" / T.isoformat() / "stop_next_day" / "predict.json"
    keep = art.read_text(encoding="utf-8")
    put(art, {"target_date": T.isoformat(), "n": -1})
    assert w.go() == "blocked" and "変わった" in w.st()["steps"]["deliver"]["why"]
    put(art, keep)
    put(w.er / "output" / "images" / "a.png", "ほかの画像")
    A.edit(w.root, "morning", T, lambda st: A.reset(st, None))
    assert w.go() == "blocked" and "画像が変わった" in w.st()["steps"]["deliver"]["why"]
    put(w.er / "output" / "images" / "a.png", "img")
    A.edit(w.root, "morning", T, lambda st: A.reset(st, None))
    w.now = datetime(2026, 12, 8, 8, 56)
    assert w.go() == "blocked" and "過ぎた" in w.st()["steps"]["deliver"]["why"] and "erume" not in w.calls


def test_no_screen_no_delivery(w, monkeypatch):
    from stoppred import erume_deliver
    monkeypatch.setattr(erume_deliver, "erume_screen_up", lambda root: False)
    w.mode("register")
    assert w.go() == "blocked" and w.step("deliver") == "held" and "erume" not in w.calls


def test_broken_ledgers_stop(w):
    w.mode("register")
    put(w.er / "output" / "registered.json", "{壊れ")
    assert w.go() == "blocked" and "erume" not in w.calls
    put(A.state_path(w.root, T, "morning"), "{壊れ")
    with pytest.raises(ValueError, match="運転の記録が読めない"):
        w.go()


def test_store_failure_is_kept_and_put_in_later(w):
    w.fail["store:extractor_files"] = [1, 1]
    assert w.go() == "done" and w.step("store_raw") == "spooled"
    w.now += timedelta(minutes=11)
    w.go()
    assert w.step("store_raw") == "spooled"
    w.now += timedelta(days=1)                                         # 翌日でも入れ直す。予想・配信は続けない
    n = len(w.calls)
    A.tick(w.root, clock=lambda: datetime(2026, 12, 9, 5, 0), runner=w.run)
    assert w.calls[n:] == ["store:extractor_files"] and w.step("store_raw") == "done" and w.st()["spool"] == []


def test_pause_stop_resume(w):
    assert A.cli(_args("pause"), w.root) == 0
    assert w.go() == "halted" and w.calls == []
    A.cli(_args("resume"), w.root)
    run = w.run

    def stop(cmd, *a):
        if w.name(cmd) == "predict:stop_next_day" and not A.halted(w.root):
            A.cli(_args("stop"), w.root)
            return A.EXIT_STOPPED, ""
        return run(cmd, *a)
    w.run = stop
    assert w.go() == "halted" and w.st()["steps"]["predict"]["attempts"] == 0
    A.cli(_args("resume"), w.root)
    w.run = run
    assert w.go() == "done" and w.calls.count("extract") == 1


def _args(action, **kw):
    from stoppred.__main__ import parser
    a = parser().parse_args(["autopilot", action])
    for k, v in kw.items():
        setattr(a, k, v)
    return a


def test_two_runs_at_once(w):
    lk = A._lock(w.root, "run")
    assert w.go() == "busy" and w.calls == []
    lk.fh.close()


def test_due(w):
    at = lambda *a: [s for s, _ in A.due(w.root, datetime(*a))]        # noqa: E731
    assert at(2026, 12, 8, 5, 30) == [] and at(2026, 12, 8, 5, 40) == ["morning"]
    assert at(2026, 12, 8, 12, 0) == [] and at(2026, 12, 8, 18, 0) == ["close"]
    assert at(2026, 12, 12, 6, 0) == []                                # 土曜


def test_holiday_exit_code(w):
    from stoppred.__main__ import main
    assert main(["autopilot", "run", "--slot", "morning", "--date", "2026-12-12", "--root", str(w.root)]) == 3


def test_unexpected_error_is_counted(w):
    run = w.run
    w.run = lambda cmd, *a: (0, "{壊れた") if w.name(cmd) == "readiness" else run(cmd, *a)
    for _ in range(4):
        res = w.go()
        w.now += timedelta(minutes=6)
    assert res == "blocked" and w.step("collect") == "failed"


def test_run_child(tmp_path):
    log = tmp_path / "a.log"
    never = lambda: False                                              # noqa: E731
    assert A.run_child([sys.executable, "-c", "print('日本語');raise SystemExit(3)"], tmp_path, log, 30, never)[0] == 3
    assert "日本語" in log.read_text(encoding="utf-8")
    assert A.run_child(["no-such-command-x"], tmp_path, log, 30, never)[0] == A.EXIT_NOT_FOUND
    nap = [sys.executable, "-c", "import time;time.sleep(60)"]
    t0 = time.monotonic()
    assert A.run_child(nap, tmp_path, log, 1, never)[0] == A.EXIT_TIMEOUT
    assert A.run_child(nap, tmp_path, log, 60, lambda: True)[0] == A.EXIT_STOPPED
    assert time.monotonic() - t0 < 30


def test_status_text(w):
    w.go()
    text = "\n".join(A.status_lines(w.root, T))
    assert "✓ 抽出ロイド君で取得: 完了" in text and "－ erume の配信: しない設定 — 設定で無効（配信禁止）" in text and "大引け後（結果）: まだ" in text


def predict_file(w, strategy="stop_next_day") -> Path:
    return w.root / "out" / T.isoformat() / strategy / "predict.json"


def olds(w) -> list[Path]:
    return sorted((A.state_path(w.root, T, "morning").with_suffix("") / "old").glob("stop_next_day_*.json"))


def test_retry_predict_really_remakes_changed_file(w):
    """書き換わった予想で止まったとき、predict からのやり直しは予想を作り直す（KI-48）。"""
    w.mode("register")
    w.go(dry_run=True)
    put(predict_file(w), {"target_date": T.isoformat(), "n": -1})
    assert w.go() == "blocked" and "erume" not in w.calls
    n = len(w.calls)
    assert A.edit(w.root, "morning", T, lambda st: A.reset(st, "predict")) == 0
    assert w.go() == "done" and "predict:stop_next_day" in w.calls[n:]
    assert json.loads(predict_file(w).read_text(encoding="utf-8"))["n"] != -1
    assert "remake" not in w.st() and [json.loads(p.read_text(encoding="utf-8"))["n"] for p in olds(w)] == [-1]


@pytest.mark.parametrize("step", ["predict", "collect"])
@pytest.mark.parametrize("changed", [False, True])
def test_prediction_is_not_remade_after_deadline(w, step, changed):
    """締め切りのあとは前の予想のまま続ける。書き換わっていれば受け入れずに止める。"""
    w.go()
    if changed:
        put(predict_file(w), {"target_date": T.isoformat(), "n": -1})
    before, n = predict_file(w).read_bytes(), len(w.calls)
    w.now = datetime(2026, 12, 8, 15, 40)
    assert A.edit(w.root, "morning", T, lambda st: A.reset(st, step)) == 0
    assert w.go() == ("blocked" if changed else "done")
    assert w.step("predict") == ("held" if changed else "done")
    assert predict_file(w).read_bytes() == before and "types run" not in w.calls[n:]
    assert not [c for c in w.calls[n:] if c.startswith("predict")]


def test_first_prediction_after_deadline_still_runs(w):
    w.manifest(at=datetime(2026, 12, 8, 5, 30))
    w.now = datetime(2026, 12, 8, 9, 30)
    assert w.go() == "done" and "predict:stop_next_day" in w.calls and not olds(w)


def test_changed_after_registration_is_not_accepted(w):
    """ほかの予約が先に配信登録していたら作り直さず、書き換わった予想も受け入れない。"""
    w.mode("off")
    w.go()
    w.register()
    put(predict_file(w), {"target_date": T.isoformat(), "n": -1})
    n = len(w.calls)
    A.edit(w.root, "morning", T, lambda st: A.reset(st, "predict"))
    assert w.go() == "blocked" and "が変わっている" in w.st()["steps"]["predict"]["why"]
    assert not [c for c in w.calls[n:] if c.startswith("predict")]
