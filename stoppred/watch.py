"""自動読み込み（python -m stoppred watch）。_READY を手で置かなくても、data/raw にファイルが入ったら動く。

data/raw の下の日付フォルダ（2026-01-01・2026_01_01・20260101・2026年1月1日・2026/01/01・12月12日 など。
core/datefmt.py）を interval_sec ごとに見て、ファイルが書き終わったら（大きさ・更新時刻が変わらなくなり、
書きかけの .tmp・.crdownload が無く、最後の変更から settle_sec 秒たったら）config/watch.toml の level まで進める。

  level 1  分析する（入力の集まり具合と信用度。python -m stoppred readiness と同じ中身）
  level 2  ＋ 予想銘柄を出す（predict。out/<日付>/<パターン>/ と _DONE）
  level 3  ＋ erume に伝える（config/outputs.toml の [notify] の送り先へすぐ送る）

同じ日・同じパターンで _DONE がもうあれば予想し直さない（repredict = true なら、ファイルが変わったときだけ予想し直す）。
対象日の predict_until（既定 08:30）を過ぎたら自動では予想しない（場中・大引け後のデータが混ざるのを防ぐ）。
ログは out/watch.log、日付ごとの最後の様子は out/<日付>/watch.json。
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

from stoppred.core.datefmt import JST, pick_dir, scan_date_dirs
from stoppred.core.ready import input_files, ready_state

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
    for f in input_files(p, marker=""):                 # _READY も数に入れる（置かれたら動く）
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
                 analyze: Callable[..., Any] | None = None) -> None:
        self.root = Path(root)
        self.cfg = cfg or load_watch_config(self.root)
        self.now = now or (lambda: datetime.now(JST))
        self._log = log
        self._predict = predict
        self._analyze = analyze
        self.days: dict[date, DayState] = {}
        self.sources = self.root / "config" / "sources.toml"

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
        today = self.now().date()
        first = today - timedelta(days=int(self.cfg.get("days_back", 0)))
        for d, paths in sorted(scan_date_dirs(self.root / "data" / "raw", ref=today).items()):
            if d < first:
                continue
            p = pick_dir(paths, d)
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
            did += self.advance(d, st)
            st.handled = st.sig
        return did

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
        for strategy in self.cfg.get("strategies") or ["stop_next_day"]:
            done = (self.root / "out" / d.isoformat() / strategy / "_DONE").exists()
            last = st.predicted.get(strategy)
            if last == st.sig:
                continue                                    # このファイルの組では流した
            if done and (last is None or not self.cfg.get("repredict")):
                st.predicted[strategy] = st.sig
                self.say_once(st, f"done-{strategy}", f"{d} {strategy}: もう予想がある（_DONE）ので流さない")
                continue
            st.predicted[strategy] = st.sig
            code = self.run_predict(d, strategy, st.path, send)
            results[strategy] = code
            held = self._held(d, strategy)
            step = "ステップ3 予想して erume に伝えた" if send else "ステップ2 予想銘柄を出した"
            if held:
                step = f"予想したが提供しない（{held}）"
            elif code == 3:
                step = "休場日なので予想しない"
            self.log(f"{d} {strategy}: {step if code in (0, 3, 4) else '予想が止まった'}（終了コード {code}）")
            did.append(f"predict {d} {strategy} {code}")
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
        kw: dict[str, Any] = {"cwd": str(self.root), "capture_output": True, "timeout": timeout,
                              "env": {**os.environ, "PYTHONUTF8": "1"}}
        if os.name == "nt":
            kw["creationflags"] = 0x00004000 | 0x08000000           # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
        else:
            kw["preexec_fn"] = lambda: os.nice(10)
        try:
            cp = subprocess.run([exe, "-m", "stoppred", *args, "--root", str(self.root)], **kw)
        except subprocess.TimeoutExpired:
            return 1, f"時間切れ（{timeout:.0f} 秒）"
        except OSError as e:
            return 1, f"起動できない: {e}"
        dec = lambda b: (b or b"").decode("utf-8", errors="replace")   # noqa: E731
        return cp.returncode, dec(cp.stdout) + ("\n" + dec(cp.stderr) if cp.stderr else "")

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
        self.log(f"自動読み込みを始めた（{LEVEL_TEXT[lv]}・{self.root / 'data' / 'raw'} を "
                 f"{self.cfg['interval_sec']} 秒ごとに見る）")
        while True:
            try:
                self.poll(once=once)
            except Exception as e:  # noqa: BLE001  1回失敗しても見張りは続ける
                self.log(f"✗ 想定外のエラー {type(e).__name__}: {e}")
            if once:
                return 0
            time.sleep(max(1.0, float(self.cfg.get("interval_sec", 15))))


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
