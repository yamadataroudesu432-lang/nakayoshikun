"""自動読み込み（python -m stoppred watch）。data/raw にファイルが入ったら動く。

data/raw の下の日付フォルダ（2026-01-01・2026_01_01・20260101・2026年1月1日・2026/01/01・12月12日 など。
core/datefmt.py）を interval_sec ごとに見て、ファイルが書き終わったら（大きさ・更新時刻が変わらなくなり、
書きかけの .tmp・.crdownload が無く、最後の変更から settle_sec 秒たったら）config/watch.toml の level まで進める。

  level 1  分析する（入力の集まり具合と信用度。python -m stoppred readiness と同じ中身）
  level 2  ＋ 予想銘柄を出す（predict。out/<日付>/<パターン>/ と _DONE）
  level 3  ＋ erume に伝える（config/outputs.toml の [notify] の送り先へすぐ送る）

同じ日・同じパターンで _DONE がもうあれば予想し直さない（repredict = true なら、ファイルが変わったときだけ予想し直す）。
対象日の predict_until（既定 08:30）を過ぎたら自動では予想しない（場中・大引け後のデータが混ざるのを防ぐ）。
ログは out/watch.log、日付ごとの最後の様子は out/<日付>/watch.json。

トリガー（config/control.toml の [trigger]。メイン画面の「設定」→「トリガー」で切り替え、保存すると次の見回りで読み直す）:
  on_file   ファイルが入った時（上の流れ）。false ならフォルダを見ない
  on_time   時間設定の時間になった時。times の時刻に（time_collect なら ① データを取り込んでから）予想する日の予想を出す
            （予想する日は [target]。既定は 15:30 より前の時刻なら今日、後なら翌営業日）。
            動いた時刻は out/<日付>/trigger.json に残し、見張り役を起動し直しても同じ時刻で二度動かない
分析の中断: out/monitor/stop.request が置かれたら、流している子のプロセスを止め、その日のこのファイルの組では流し直さない。
状況モニター: out/monitor/watch.json（今の状態）と events.jsonl（stoppred/monitor.py）。
"""
from __future__ import annotations

import json
import os
import time
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from stoppred import __version__
from stoppred import control as C
from stoppred.core.datefmt import JST, pick_dir, scan_date_dirs
from stoppred.core.ready import COLLECT_FILE, input_files, ready_state
from stoppred.monitor import Monitor

LEVEL_TEXT = {1: "ステップ1 分析まで", 2: "ステップ2 予想銘柄を出すまで", 3: "ステップ3 erume に伝えるまで"}
DEFAULTS: dict[str, Any] = {
    "enabled": True, "level": 2, "interval_sec": 30, "strategies": ["stop_next_day", "hold_1week", "long_term"],
    "allow_missing": False, "predict_until": "08:30", "days_back": 0, "repredict": False,
}


def load_watch_config(root: str | Path) -> dict[str, Any]:
    """config/watch.toml の [watch]（config/watch.local.toml があれば上書き）。"""
    cfg = dict(DEFAULTS)
    for name in ("watch.toml", "watch.local.toml"):
        p = Path(root) / "config" / name
        if p.exists():
            with open(p, "rb") as f:
                cfg.update(tomllib.load(f).get("watch", {}))
    try:
        cfg["level"] = min(3, max(1, int(cfg["level"])))
    except (TypeError, ValueError):
        cfg["level"] = DEFAULTS["level"]
    return cfg


def _sig(p: Path) -> tuple:
    out = []
    for f in [*input_files(p), p / COLLECT_FILE]:       # collect.json も数に入れる（集め終わったら動く）
        try:
            st = f.stat()
        except OSError:
            continue
        out.append((f.name, st.st_size, st.st_mtime_ns))
    return tuple(sorted(out))


def _hhmm(v: str) -> tuple[int, int]:
    h, m = str(v).split(":")
    return int(h), int(m)


@dataclass
class DayState:
    path: Path
    sig: tuple = ()
    stable: int = 0
    analyzed: tuple | None = None
    handled: tuple | None = None                       # このファイルの組で、やることは済んだ
    predicted: dict[str, tuple] = field(default_factory=dict)
    said: set[str] = field(default_factory=set)        # 同じことを何度もログに書かない


class Watcher:
    def __init__(self, root: str | Path, *, cfg: dict[str, Any] | None = None,
                 now: Callable[[], datetime] | None = None, log: Callable[[str], None] | None = None,
                 predict: Callable[..., Any] | None = None,
                 analyze: Callable[..., Any] | None = None, control: dict[str, Any] | None = None,
                 collect: Callable[..., Any] | None = None, monitor: Monitor | None = None,
                 types: Callable[..., Any] | None = None) -> None:
        self.root = Path(root)
        self.cfg = cfg or load_watch_config(self.root)
        self.now = now or (lambda: datetime.now(JST))
        self._log = log
        self._predict = predict
        self._analyze = analyze
        self._collect = collect
        self._types = types
        self.days: dict[date, DayState] = {}
        self.sources = self.root / "config" / "sources.toml"
        self._fixed_control = control is not None            # テストで渡したときは読み直さない
        self.control = control or C.load_control(self.root)
        self._control_sig = C.config_mtime(self.root)
        self.monitor = monitor or Monitor(self.root, "watch", enabled=bool(self.control["monitor"].get("enabled")),
                                          events_max_kb=int(self.control["monitor"].get("events_max_kb", 1024)))
        self.stopped = False                                 # 中断の頼みで止めた（この回の残りは流さない）
        self._fired: dict[date, set[str]] = {}
        self._publish_triggers(write=False)

    # ------------------------------------------------------------------ ログ
    def log(self, msg: str) -> None:
        line = f"[{self.now():%Y-%m-%d %H:%M:%S}] {msg}"
        if self._log:
            self._log(line)
            return
        print(line, flush=True)
        try:
            out = self.root / "out"
            out.mkdir(parents=True, exist_ok=True)
            with open(out / "watch.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def say_once(self, st: DayState, key: str, msg: str) -> None:
        if key not in st.said:
            st.said.add(key)
            self.log(msg)

    def _write_status(self, d: date, body: dict[str, Any]) -> None:
        try:
            p = self.root / "out" / d.isoformat()
            p.mkdir(parents=True, exist_ok=True)
            (p / "watch.json").write_text(json.dumps(body, ensure_ascii=False, indent=1, default=str) + "\n",
                                          encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------------ 1回分
    def poll(self, *, once: bool = False) -> list[str]:
        """日付フォルダを1回見て、進められるところまで進める。やったことを返す（テスト用）。"""
        did: list[str] = []
        self.reload_control()
        self.stopped = False
        did += self.check_time()
        if not self.control["trigger"].get("on_file", True):
            return did
        today = self.now().date()
        first = today - timedelta(days=int(self.cfg.get("days_back", 0)))
        raw_root = self.root / "data" / "raw"
        self._unzip(raw_root, root=True)                   # data/raw の直下の zip（日付の名前・まとめ）を先に出す
        for d, paths in sorted(scan_date_dirs(raw_root, ref=today).items()):
            if d < first:
                continue
            p = pick_dir(paths, d)
            self._unzip(p)
            st = self.days.get(d)
            if st is None or st.path != p:
                st = self.days[d] = DayState(p)
            sig = _sig(p)
            if sig != st.sig:
                if st.sig:
                    self.log(f"{d} {p.name}: ファイルが変わった（{len(sig)} 本）。書き終わるのを待つ")
                else:
                    self.log(f"{d} {p}: 見つけた（{len(sig)} 本）")
                st.sig, st.stable, st.said = sig, 0, set()
                if not once:
                    continue
            else:
                st.stable += 1
            if st.handled == st.sig:
                continue
            ok, why = ready_state(p, self.sources)
            if not ok:
                self.say_once(st, "wait", f"{d}: 待つ（{why}）")
                continue
            why = self.ticket()
            if why:                                           # 済みにはしない。期限が過ぎたら、いつもどおり進める
                self.say_once(st, "ticket", f"{d}: 自動の予想を見送る（{why}）")
                continue
            did += self.advance(d, st)
            st.handled = st.sig
            if self.stopped:
                break
        return did

    def _unzip(self, folder: Path, *, root: bool = False) -> None:
        """zip があるときだけ展開する（無ければフォルダの一覧を見るだけ）。"""
        from stoppred.core.unzip import pending_zips, unpack_dir, unpack_root
        if not pending_zips(folder):
            return
        try:
            rep = unpack_root(folder) if root else unpack_dir(folder)
        except Exception as e:  # noqa: BLE001
            self.log(f"✗ zip を展開できない {folder}: {type(e).__name__}: {e}")
            return
        for line in rep.lines():
            if not line.startswith("・zip 待つ"):
                self.log(line)

    # ------------------------------------------------------------------ 設定・トリガー
    def reload_control(self) -> None:
        """メイン画面で設定を保存したら読み直す（ファイルの時刻だけ見るので軽い）。"""
        if self._fixed_control:
            return
        sig = C.config_mtime(self.root)
        if sig == self._control_sig:
            return
        self._control_sig = sig
        old = self.control["trigger"]
        self.control = C.load_control(self.root)
        new = self.control["trigger"]
        if (old.get("on_file"), old.get("on_time"), old.get("times")) != \
                (new.get("on_file"), new.get("on_time"), new.get("times")):
            self.log("トリガーの設定が変わった: ファイルが入った時 " + ("入" if new.get("on_file") else "切")
                     + "・時間設定 " + (("入（" + "・".join(new.get("times") or []) + "）") if new.get("on_time") else "切"))
        self._publish_triggers()

    def _publish_triggers(self, write: bool = True) -> None:
        t = self.control["trigger"]
        nxt = C.next_time(t.get("times") or [], self.now()) if t.get("on_time") else None
        prev = self.monitor.state.get("triggers") or {}
        self.monitor.set("triggers", {
            "file": {"enabled": bool(t.get("on_file", True)), "level": int(self.cfg.get("level", 2)),
                     "last_at": (prev.get("file") or {}).get("last_at")},
            "time": {"enabled": bool(t.get("on_time")), "times": list(t.get("times") or []),
                     "next_at": nxt.isoformat(timespec="minutes") if nxt else None,
                     "last_at": (prev.get("time") or {}).get("last_at")},
        }, write=write)

    def _mark_fired(self, kind: str) -> None:
        tr = self.monitor.state.setdefault("triggers", {})
        tr.setdefault(kind, {})["last_at"] = self.now().isoformat(timespec="seconds")

    def _fired_times(self, d: date) -> set[str]:
        if d not in self._fired:
            try:
                body = json.loads((self.root / "out" / d.isoformat() / "trigger.json").read_text(encoding="utf-8"))
                self._fired[d] = set(body.get("time_fired") or [])
            except (OSError, ValueError):
                self._fired[d] = set()
        return self._fired[d]

    def _save_fired(self, d: date) -> None:
        try:
            p = self.root / "out" / d.isoformat()
            p.mkdir(parents=True, exist_ok=True)
            (p / "trigger.json").write_text(json.dumps({"date": d.isoformat(), "time_fired": sorted(self._fired[d])},
                                                       ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError:
            pass

    def _business_day(self, d: date) -> bool:
        try:
            from stoppred.core.calendar import Calendar
            cal = Calendar.load(self.root / "config" / "holidays.csv")
            return bool(cal.is_business_day(d))
        except Exception:  # noqa: BLE001  カレンダーが無ければ土日だけ見る
            return d.weekday() < 5

    def check_time(self) -> list[str]:
        """③ 時間設定の時間になった時。予想する日（[target]）の予想を出す（予想の流れそのものは predict と同じ）。"""
        t = self.control["trigger"]
        if not t.get("on_time") or not t.get("times"):
            return []
        now = self.now()
        d = now.date()
        fired = self._fired_times(d)
        due = C.due_times(t["times"], now, fired)
        if not due:
            return []
        fired.update(due)
        self._save_fired(d)
        at = "・".join(due)
        if t.get("time_business_days_only", True) and not self._business_day(d):
            self.log(f"{d}: 時刻トリガー {at} — 休場日なので予想しない")
            return []
        why = self.ticket()
        if why:
            self.log(f"{d}: 時刻トリガー {at} — 見送る（{why}）")
            return []
        target = C.predict_target(now, self._business_day, self.control)
        self.log(f"{d}: 時刻トリガー {at} で予想を始める（予想する日 {target}）")
        self._mark_fired("time")
        self._publish_triggers(write=False)
        return self.run_timed(target, trigger_at=at)

    def ticket(self) -> str:
        """統合運転の札があって見送るなら、その理由（core/runticket.py）。"""
        from stoppred.core.runticket import check
        return check(self.root, self.now(), ctl=self.control)[1]

    def run_timed(self, d: date, *, trigger_at: str = "") -> list[str]:
        t = self.control["trigger"]
        send = bool(t.get("time_notify"))
        strategies = list(self.cfg.get("strategies") or ["stop_next_day"])
        steps = (["予想用のデータを取り込む"] if t.get("time_collect", True) else []) + [f"予想（{s}）" for s in strategies]
        title = f"時刻トリガー {trigger_at}"
        self.monitor.job_start(title, trigger="time", kind="predict", date=d.isoformat(), steps=steps)
        codes: list[tuple[str, int]] = []
        did: list[str] = []
        i = 0
        if t.get("time_collect", True):
            self.monitor.step(i, steps[i])
            code = self.run_collect(d)
            codes.append((steps[i], code))
            self.monitor.step_done(steps[i], code)
            i += 1
            self.log(f"{d}: ① データを取り込んだ（終了コード {code}）")
            did.append(f"collect {d} {code}")
        raw = None
        try:
            from stoppred.core.datefmt import default_raw
            raw = default_raw(self.root, d)
        except Exception:  # noqa: BLE001
            raw = self.root / "data" / "raw" / d.isoformat()
        for s in strategies:
            if self.stopped:
                break
            self.monitor.step(i, steps[i])
            code = self.run_predict(d, s, raw, send)
            codes.append((steps[i], code))
            self.monitor.step_done(steps[i], code)
            i += 1
            self.log(f"{d} {s}: 時刻トリガーで予想（終了コード {code}）")
            did.append(f"timed {d} {s} {code}")
        did += self._after_predict(d, [int(x.rsplit(" ", 1)[1]) for x in did if x.startswith("timed ")], codes)
        self.monitor.job_done(title, codes, cancelled=self.stopped)
        return did

    def _after_predict(self, d: date, results: list[int], codes: list[tuple[str, int]]) -> list[str]:
        """予想のあとに、予想タイプを全部流す（config/predict_types.toml [run] every_predict。別プロセス・低い優先度）。"""
        if self.stopped or not any(c in (0, 4) for c in results):
            return []
        from stoppred.ptypes import load_catalog
        cat = load_catalog(self.root)
        if not cat["types"] or not cat["run"].get("every_predict", True):
            return []
        label = "予想タイプを全部流す"
        self.monitor.step(len(codes), label)
        code = self.run_types(d)
        codes.append((label, code))
        self.monitor.step_done(label, code)
        self.log(f"{d}: {label}（終了コード {code}。結果は out/{d.isoformat()}/types/）")
        return [f"types {d} {code}"]

    def run_types(self, d: date) -> int:
        if self._types:
            return int(self._types(d))
        code, out = self._child(["types", "run", "--date", d.isoformat()], 3600)
        for line in out.splitlines():
            if line.startswith(("⚠", "✗")):
                self.log(f"  {line}")
        return code

    def run_collect(self, d: date) -> int:
        if self._collect:
            return int(self._collect(d))
        code, out = self._child(["collect", "--date", d.isoformat()], 3600)
        for line in out.splitlines():
            if line.startswith(("⚠", "✗")):
                self.log(f"  {line}")
        return code

    def advance(self, d: date, st: DayState) -> list[str]:
        did: list[str] = []
        level = int(self.cfg["level"])
        status: dict[str, Any] = {"date": d.isoformat(), "raw": str(st.path), "level": level,
                                  "level_text": LEVEL_TEXT[level], "at": self.now().isoformat(timespec="seconds")}
        # ステップ1 分析（readiness と同じ中身。別のプロセスで低い優先度で流し、終わればメモリも返す）
        r = self.analyze(d, st.path)
        if r is None:
            self.log(f"{d}: ステップ1 分析できなかった（out/watch.log の上の行を見る）")
            self._write_status(d, status)
            return did
        missing = [x.get("label", x.get("logical")) for x in r.get("inputs", []) if x.get("status") != "ok"]
        status["readiness"] = {k: r.get(k) for k in ("level", "level_text", "confidence", "coverage",
                                                     "can_predict", "can_substitute", "note")}
        status["readiness"]["missing"] = missing
        if st.analyzed != st.sig:
            st.analyzed = st.sig
            self.log(f"{d}: ステップ1 分析 → {r.get('level_text')}（信用度 {float(r.get('confidence') or 0):.0%}"
                     f"・足りない入力: {'・'.join(missing) or 'なし'}）")
            did.append(f"analyze {d}")
        if level < 2:
            self._write_status(d, status)
            return did

        # ステップ2 予想（ステップ3 は送るかどうかだけの違い）
        can = bool(r.get("can_predict")) or (bool(self.cfg.get("allow_missing")) and bool(r.get("can_substitute")))
        if not can:
            self.say_once(st, "cannot", f"{d}: 予想はまだしない（必須の入力が足りない。"
                                        "config/watch.toml の allow_missing = true なら代用して予想する）")
            status["predict"] = "必須の入力が足りない"
            self._write_status(d, status)
            return did
        h, m = _hhmm(self.cfg.get("predict_until", "08:30"))
        limit = datetime(d.year, d.month, d.day, h, m, tzinfo=JST)
        if self.now() > limit:
            self.say_once(st, "late", f"{d}: {h:02d}:{m:02d} を過ぎたので自動では予想しない（手で流すならメイン画面か predict）")
            status["predict"] = "時刻を過ぎた"
            self._write_status(d, status)
            return did
        send = level >= 3
        if send:
            self._check_notify(st)
        results = {}
        started = False
        codes: list[tuple[str, int]] = []
        for strategy in self.cfg.get("strategies") or ["stop_next_day"]:
            if self.stopped:
                break
            done = (self.root / "out" / d.isoformat() / strategy / "_DONE").exists()
            last = st.predicted.get(strategy)
            if last == st.sig:
                continue                                    # このファイルの組では流した
            if done and (last is None or not self.cfg.get("repredict")):
                st.predicted[strategy] = st.sig
                self.say_once(st, f"done-{strategy}", f"{d} {strategy}: もう予想がある（_DONE）ので流さない")
                continue
            st.predicted[strategy] = st.sig
            if not started:
                started = True
                self._mark_fired("file")
                self.monitor.job_start(f"ファイルが入った（{st.path.name}）", trigger="file", kind="predict",
                                       date=d.isoformat())
            self.monitor.step(len(codes), f"予想（{strategy}）")
            code = self.run_predict(d, strategy, st.path, send)
            codes.append((f"予想（{strategy}）", code))
            self.monitor.step_done(f"予想（{strategy}）", code)
            results[strategy] = code
            if code == -1:
                self.log(f"{d} {strategy}: 中断した（このファイルの組では流し直さない）")
                break
            held = self._held(d, strategy)
            step = "ステップ3 予想して erume に伝えた" if send else "ステップ2 予想銘柄を出した"
            if held:
                step = f"予想したが提供しない（{held}）"
            elif code == 3:
                step = "休場日なので予想しない"
            self.log(f"{d} {strategy}: {step if code in (0, 3, 4) else '予想が止まった'}（終了コード {code}）")
            did.append(f"predict {d} {strategy} {code}")
        if started:
            did += self._after_predict(d, list(results.values()), codes)
            self.monitor.job_done(f"ファイルが入った（{st.path.name}）", codes, cancelled=self.stopped)
        if results:
            status["predict"] = results
        self._write_status(d, status)
        return did

    def _held(self, d: date, strategy: str) -> str:
        try:
            body = json.loads((self.root / "out" / d.isoformat() / strategy / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str(body.get("held") or "")

    def _check_notify(self, st: DayState) -> None:
        targets: list = []
        for name in ("outputs.toml", "outputs.local.toml"):        # pandas を読まないよう toml を直接見る
            try:
                with open(self.root / "config" / name, "rb") as f:
                    targets += (tomllib.load(f).get("notify") or {}).get("targets") or []
            except (OSError, ValueError):
                continue
        if not targets:
            self.say_once(st, "notarget", "⚠ level 3 だが erume の送り先が無い。config/outputs.local.toml に "
                                          "[[notify.targets]]（name = \"erume\"・type = \"command\"）を書く")

    def _child(self, args: list[str], timeout: float) -> tuple[int, str]:
        """python -m stoppred … を別のプロセスで流す（低い優先度・画面なし）。見張り役は軽いまま、
        pandas などの重いものは子のプロセスだけが読み、終わればメモリも返る。"""
        import subprocess
        import sys
        exe = sys.executable
        if os.name == "nt" and exe.lower().endswith("pythonw.exe"):
            exe = exe[:-len("pythonw.exe")] + "python.exe"        # 出力を受け取るため（画面は CREATE_NO_WINDOW で出さない）
        pkg = str(Path(__file__).resolve().parents[1])                # stoppred を入れずに動かしているときも子が読めるように
        pp = os.environ.get("PYTHONPATH", "")
        kw: dict[str, Any] = {"cwd": str(self.root), "capture_output": True, "timeout": timeout,
                              "env": {**os.environ, "PYTHONUTF8": "1",
                                      "PYTHONPATH": pkg + (os.pathsep + pp if pp else "")}}
        if os.name == "nt":
            kw["creationflags"] = 0x00004000 | 0x08000000           # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
        else:
            kw["preexec_fn"] = lambda: os.nice(10)
        kw.pop("capture_output")
        kw.pop("timeout")
        import tempfile
        # 出力は一時ファイルへ（パイプだと読み続ける手間が要る）。待つ間は 1 秒ごとに中断の頼みのファイルがあるかだけ見る
        with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
            try:
                p = subprocess.Popen([exe, "-m", "stoppred", *args, "--root", str(self.root)],
                                     stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, **kw)
            except OSError as e:
                return 1, f"起動できない: {e}"
            t0 = time.monotonic()
            code: int | None = None
            while code is None:
                try:
                    code = p.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    if C.stop_requested(self.root) or C.quit_requested(self.root, "watch"):
                        p.kill()
                        p.wait()
                        C.clear_stop(self.root)
                        self.stopped = True
                        self.monitor.event("stopped", by="stop.request", command=args[0])
                        self.log(f"■ 分析の中断を受けた: {args[0]} を止めた")
                        return -1, "中断"
                    if time.monotonic() - t0 > timeout:
                        p.kill()
                        p.wait()
                        return 1, f"時間切れ（{timeout:.0f} 秒）"
            fo.seek(0)
            fe.seek(0)
            out, err = fo.read(), fe.read()
        dec = lambda b: (b or b"").decode("utf-8", errors="replace")   # noqa: E731
        return code, dec(out) + ("\n" + dec(err) if err else "")

    def analyze(self, d: date, raw: Path) -> dict[str, Any] | None:
        if self._analyze:
            return self._analyze(d, raw)
        code, out = self._child(["readiness", "--date", d.isoformat(), "--raw", str(raw), "--json"], 600)
        try:
            return json.loads(out[out.index("{"):out.rindex("}") + 1])
        except ValueError:
            self.log(f"  ✗ readiness（終了コード {code}）: {out.strip()[-300:]}")
            return None

    def run_predict(self, d: date, strategy: str, raw: Path, send: bool) -> int:
        if self._predict:
            return int(self._predict(d, strategy, raw, send))
        args = ["predict", "--date", d.isoformat(), "--strategy", strategy, "--raw", str(raw),
                "--notify", "on" if send else "off"]
        if self.cfg.get("allow_missing"):
            args.append("--allow-missing")
        code, out = self._child(args, 3600)
        for line in out.splitlines():
            if line.startswith(("⚠", "✗")):
                self.log(f"  {line}")
        return code

    # ------------------------------------------------------------------ 回し続ける
    def run(self, *, once: bool = False) -> int:
        lv = int(self.cfg["level"])
        t = self.control["trigger"]
        self.log(f"自動読み込みを始めた（版 {__version__}・{LEVEL_TEXT[lv]}・{self.root / 'data' / 'raw'} を "
                 f"{self.cfg['interval_sec']} 秒ごとに見る・ファイルが入った時 {'入' if t.get('on_file') else '切'}"
                 f"・時間設定 {('入（' + '・'.join(t.get('times') or []) + '）') if t.get('on_time') else '切'}）")
        self.monitor.event("watch_start", level=lv)
        self.monitor.write()
        follower = None
        if not once:
            try:                                          # 抽出ロイド君・erume が起動したら残りも起動する（[trio] follow）
                from stoppred.trio import Follower
                follower = Follower(self.root)
            except Exception:  # noqa: BLE001
                follower = None
        while True:
            try:
                self.poll(once=once)
            except Exception as e:  # noqa: BLE001  1回失敗しても見張りは続ける
                self.log(f"✗ 想定外のエラー {type(e).__name__}: {e}")
            if once:
                return 0
            # 1秒ずつ眠り、stop_all.bat の「閉じて」（out/monitor/quit_watch.request）を見る
            end = time.monotonic() + max(1.0, float(self.cfg.get("interval_sec", 15)))
            while time.monotonic() < end:
                if C.quit_requested(self.root, "watch"):
                    C.clear_quit(self.root, "watch")
                    self.log("自動読み込みを終えた（stop_all.bat の終了の頼み）")
                    self.monitor.event("watch_quit", by="quit.request")
                    self.monitor.state["running"] = None
                    self.monitor.write()
                    return 0
                if follower is not None:
                    try:
                        hit = follower.tick()
                        if hit:
                            self.log(f"{'抽出ロイド君' if hit == 'extractor' else 'erume'}が起動したので、"
                                     "残りのアプリも一緒に起動する（[trio]。結果は logs/launcher.log）")
                    except Exception as e:  # noqa: BLE001  見張りは止めない
                        self.log(f"⚠ 一緒に起動の見張りでエラー {type(e).__name__}: {e}")
                        follower = None
                time.sleep(min(1.0, max(0.05, end - time.monotonic())))


# ---------------------------------------------------------------------------
# 二重起動を防ぐ（ログオン時のタスクとメイン画面などから2つ動かないように）
# ---------------------------------------------------------------------------
class SingleInstance:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fh.close()
            self.fh = None
            return False
        return True


def _lower_priority() -> None:
    """見張り役そのものも低い優先度で動かす（ほかのアプリの邪魔をしない）。"""
    try:
        if os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)   # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except Exception:  # noqa: BLE001
        pass


def run_watch(root: str | Path, *, level: int | None = None, once: bool = False,
              interval: float | None = None) -> int:
    root = Path(root)
    cfg = load_watch_config(root)
    if level is not None:
        cfg["level"] = min(3, max(1, int(level)))
    if interval is not None:
        cfg["interval_sec"] = interval
    w = Watcher(root, cfg=cfg)
    _lower_priority()
    if not once:
        lock = SingleInstance(root / "out" / "watch.lock")
        if not lock.acquire():
            w.log("自動読み込みはもう動いている（二重には動かさない）")
            return 0
    return w.run(once=once)
