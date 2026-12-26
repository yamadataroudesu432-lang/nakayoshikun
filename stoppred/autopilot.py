"""統合自動運転: 抽出ロイド君 → 肥し → 仲良し君 → 肥し → erume → 肥し を、順番と条件を守って流す。

  python -m stoppred autopilot run --slot morning|close [--date D] [--dry-run]   1回流す（続きから）
  python -m stoppred autopilot serve [--dry-run]     見張り続け、時間になったら流す（autopilot.bat）
  python -m stoppred autopilot status [--json]       工程の様子
  python -m stoppred autopilot pause | stop | resume 一時停止（今の工程が終わったら止まる）／緊急停止（今の工程も止める）／再開
  python -m stoppred autopilot retry --slot S [--step 工程]          止まった工程（指定すればその工程から後ろ）をやり直す
  python -m stoppred autopilot resolve --slot S --result sent|unsent 「配信したか不明」を、人がエルメを見て決める
  python -m stoppred autopilot plan --slot S [--mode M]  何をするかを見るだけ（何も書かない・流さない）
  python -m stoppred autopilot dashboard [--port N]      読むだけの画面（127.0.0.1）
  python -m stoppred autopilot compare --slot S          肥しから受け取ったデータが、ファイルと同じかを比べて残す

設定は config/autopilot.toml。各ツールの中身は変えず、それぞれの今あるコマンドだけを呼ぶ。

守ること
  - 上流が確かめられるまで下流を始めない。予想の合図（_DONE・_JUDGED）と中身が合わなければ erume を呼ばない。
  - 配信は自動でやり直さない。途中で切れた・結果が分からないときは「要確認」で止め、人が決めるまで進めない。
  - 配信へ進むのは、7つの証拠（対象日・鮮度・ハッシュ・承認・重複・時刻・記録）が全部そろったときだけ。
  - 配信登録ができただけでは完了にしない。送信を確かめられなければ「要確認」にする。
  - 肥しに入れられなくても予想・配信は止めず、写しを一時保存に残して次の見回りで入れる（stoppred/spool.py）。

記録: out/autopilot/<日付>/<時間帯>.json（工程・回数・理由・版・中身の印）と同じ名前の .log（各ツールの出力）。
      受け渡しの記録・運転の報告は T_N_E/連携/（stoppred/link.py）、知らせは out/autopilot/notices.jsonl。
      今の様子と出来事は out/monitor/autopilot.json・events.jsonl（状況モニターと同じ形）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from stoppred import flightcheck, flightreport, link, spool
from stoppred.control import JST
from stoppred.core.calendar import Calendar, to_date

SCHEMA = "nakayoshi-autopilot/1"
SLOTS = {"morning": "寄り前（予想）", "close": "大引け後（結果）"}
STEPS = {"check": "開始の確認", "extract": "抽出ロイド君で取得", "collect": "取得データの確認", "store_raw": "肥しに取得データを保存",
         "predict": "予想・答え合わせ", "store_predict": "肥しに予想データを保存", "prepare": "erume の配信準備",
         "deliver": "erume の配信", "store_delivery": "肥しに配信結果を保存"}
STATE_TEXT = {"pending": "まだ", "running": "実行中", "done": "完了", "waiting": "待っている", "retry": "やり直し待ち",
              "failed": "失敗", "held": "止めた", "confirm": "要確認", "off": "しない設定", "spooled": "入れ直し待ち"}
PASSED = ("done", "off", "spooled")                 # 次の工程に進んでよい
BLOCKED = ("failed", "held", "confirm")             # 人が直すまで進まない
MARK = {"done": "✓", "off": "－", "spooled": "△", "running": "▶", "pending": "・", "waiting": "…", "retry": "↻"}
RETRYABLE = ("check", "extract", "collect", "predict", "prepare")
KIND = {"morning": "morning", "close": "result"}    # erume の --kind
PURPOSE = {"morning": "predict", "close": "judge"}  # collect の --for
VARIANT = {"morning": "yoso", "close": "record"}    # erume の manifest の variant
# 運転モード → (名前, 流す工程, 配信をどこまで進めてよいか)。check はどのモードでも流す
_STORE = ("store_raw", "store_predict", "store_delivery")
MODES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "full": ("完全自動", tuple(STEPS), "auto"), "semi": ("半自動", tuple(STEPS), "approve"),
    "dryrun": ("ドライラン", tuple(STEPS), "forbid"),
    "extract": ("取得専用", ("extract", "collect", "store_raw"), "forbid"),
    "predict": ("予想専用", ("collect", "predict", "store_predict"), "forbid"),
    "judge": ("答え合わせ専用", ("collect", "predict", "store_predict"), "forbid"),
    "prepare": ("配信準備専用", ("prepare",), "forbid"), "deliver": ("配信専用", ("prepare", "deliver", "store_delivery"), "approve"),
    "store": ("蓄積専用", _STORE, "forbid"), "reimport": ("再取り込み", _STORE, "forbid"), "maintenance": ("メンテナンス", (), "forbid")}
MODE_SLOT = {"predict": "morning", "judge": "close"}
# 配信モード。右へ行くほど先まで進む。off・register は PR #104 のときの名前
DELIVER_MODES = {"forbid": "配信禁止", "dryrun": "ドライラン（計画まで。エルメに触れない）", "draft": "下書きまで", "approve": "毎回承認", "auto": "条件付き完全自動"}
DELIVER_ALIAS = {"off": "forbid", "register": "approve"}
ERUME_MODE = {"dryrun": "check", "draft": "draft", "approve": "register", "auto": "register"}   # stoppred erume の --mode
EXIT_STOPPED, EXIT_TIMEOUT = -1, 124
EXIT_NOT_FOUND = 127
CLEAN_ENV = ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH")
STALE_RUN_HOURS = 6                                 # 取得中の記録がこれより古ければ、動いていないとみなす


class Hold(Exception):
    """この工程で止める。state は次にどう扱うか（STATE_TEXT）。code は異常の番号（docs/API_REFERENCE.md の表）。"""

    def __init__(self, state: str, why: str, code: str = ""):
        super().__init__(why)
        self.state, self.why, self.code = state, why, code


# ---------------------------------------------------------------------------
# 設定・小さな道具
# ---------------------------------------------------------------------------
def load_config(root: Path) -> dict[str, Any]:
    def read(name: str) -> dict[str, Any]:
        try:
            with open(root / "config" / name, "rb") as f:
                return tomllib.load(f)
        except FileNotFoundError:
            return {}

    def merge(a: dict, b: dict) -> dict:
        return {**a, **{k: merge(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else v
                        for k, v in b.items()}}
    cfg = merge(read("autopilot.toml"), read("autopilot.local.toml"))
    dl = cfg["deliver"]
    dl["mode"] = DELIVER_ALIAS.get(dl["mode"], dl["mode"])
    if dl["mode"] not in DELIVER_MODES:
        raise ValueError(f"config/autopilot.toml の [deliver] mode は {'・'.join(DELIVER_MODES)} のどれか（{dl['mode']}）")
    if dl["mode"] == "auto" and not all(str(dl["auto_approval"].get(k) or "").strip() for k in ("by", "at", "note")):
        raise ValueError("[deliver] mode = auto は、開発者の承認の記録（[deliver.auto_approval] の by・at・note）が無ければ選べない")
    if cfg["notify"]["level"] not in flightreport.LEVELS:
        raise ValueError(f"[notify] level は {'・'.join(flightreport.LEVELS)} のどれか")
    if cfg["slots"]["morning"]["extract_until"] > "08:30":
        raise ValueError("[slots.morning] extract_until は 08:30 より後にできない（予想に答えが混ざる）")
    return cfg


def _now() -> datetime:
    return datetime.now(JST).replace(tzinfo=None)      # 取得記録と同じ、時差の付かない日本時間


def _at(d: date, hhmm: str) -> datetime:
    h, m = hhmm.split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m))


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _json(p: Path, kind: type = dict) -> Any:
    """読めない・形が違うときは None（呼ぶ側が止める）。"""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, kind) else None


def _write_json(p: Path, body: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for i in range(10):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:                        # Windows: ほかが読んでいる瞬間
            if i == 9:
                raise
            time.sleep(0.1)


def base_dir(root: Path) -> Path:
    return root / "out" / "autopilot"


def state_path(root: Path, d: date, slot: str) -> Path:
    return base_dir(root) / d.isoformat() / f"{slot}.json"


def flag(root: Path, name: str) -> Path:
    """name = PAUSE（一時停止）か STOP（緊急停止）。"""
    return base_dir(root) / name


def halted(root: Path) -> str:
    if flag(root, "STOP").exists():
        return "緊急停止中"
    return "一時停止中" if flag(root, "PAUSE").exists() else ""


def find_koyashi(root: Path, cfg: dict[str, Any], near: list[Path | None]) -> Path | None:
    """肥し（tamete）のフォルダ。名前ではなく中の目印で決める。"""
    given = str(cfg["koyashi"].get("dir") or "")
    if given:
        p = Path(given).expanduser()
        p = p if p.is_absolute() else (root / p).resolve()
        return p if (p / "app" / "cli.py").is_file() else None
    for parent in dict.fromkeys([root.parent, *[p.parent for p in near if p]]):
        try:
            for d in sorted(parent.iterdir()):
                if (d / "app" / "mado.py").is_file() and (d / "app" / "cli.py").is_file():
                    return d
        except OSError:
            continue
    return None


def _version(d: Path | None) -> str:
    if d is None:
        return "見つからない"
    out = ""
    for p in (d / "docs" / "VERSION", d / "VERSION"):
        if p.is_file():
            out = p.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
            break
    if (d / ".git").exists():
        try:
            r = subprocess.run(["git", "-C", str(d), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                               timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = f"{out} ({r.stdout.strip()})" if r.returncode == 0 else out
        except (OSError, subprocess.SubprocessError):
            pass
    return out or "不明"


def run_child(cmd: list[str], cwd: Path, log: Path, timeout: float, should_stop: Callable[[], bool]) -> tuple[int, str]:
    """1つのコマンドを流し、出力を log に足す。(終了コード, 出力)。緊急停止・時間切れなら子ごと止める。"""
    env = {k: v for k, v in os.environ.items() if k not in CLEAN_ENV}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as f:
        f.write(f"\n===== {_now():%Y-%m-%d %H:%M:%S} {' '.join(cmd)}\n".encode())
        f.flush()
        begin = f.tell()
        try:
            p = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            f.write(f"起動できなかった: {e}\n".encode())
            return EXIT_NOT_FOUND, f"起動できなかった: {e}"
        t0 = time.monotonic()
        code: int | None = None
        while code is None:
            try:
                code = p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                stop = should_stop()
                if stop or time.monotonic() - t0 > timeout:
                    from stoppred.tools.launcher import kill_tree
                    kill_tree(p.pid)
                    p.wait()
                    code = EXIT_STOPPED if stop else EXIT_TIMEOUT
    with open(log, "rb") as f:
        f.seek(begin)
        return code, f.read().decode("utf-8", errors="replace")


def _code(code: int, other: str) -> str:
    """終了コードから異常の番号。起動できない・時間切れは決まった番号、ほかは工程ごとの番号。"""
    return {EXIT_NOT_FOUND: "E101", EXIT_TIMEOUT: "E103"}.get(code, other)


def _reason(out: str, code: int) -> str:
    """出力から、止まった理由らしい行（最初の ✗ か「失敗:」から3行）を選ぶ。無ければ最後の行。"""
    if code == EXIT_TIMEOUT:
        return "時間切れで打ち切った"
    if code == EXIT_STOPPED:
        return "緊急停止で止めた"
    lines = [s.strip() for s in out.splitlines() if s.strip()]
    first = next((i for i, s in enumerate(lines) if s.startswith(("✗", "失敗:"))), len(lines) - 1)
    return f"終了コード {code}: " + " / ".join(lines[max(first, 0):][:3])[:400]


# ---------------------------------------------------------------------------
# 1回分の運転
# ---------------------------------------------------------------------------
class Flight:
    """1日・1つの時間帯の運転。go() は進めるところまで進めて戻る（続きは次の go()）。"""

    def __init__(self, root: str | Path, slot: str, day: date, *, dry_run: bool = False, mode: str = "full",
                 clock: Callable[[], datetime] = _now, runner=run_child):
        from stoppred.collect import extractor_out_dir, load_collect_config
        from stoppred.erume_deliver import erume_dir
        from stoppred.extractor import extractor_app_dir
        from stoppred.monitor import Monitor
        self.root, self.slot, self.day, self.dry = Path(root), slot, day, dry_run
        self.clock, self.runner = clock, runner
        self.mode = "dryrun" if dry_run and mode == "full" else mode
        if MODE_SLOT.get(mode, slot) != slot:
            raise ValueError(f"{MODES[mode][0]}は --slot {MODE_SLOT[mode]} で流す")
        self.hashes: dict[tuple, str] = {}
        self.cfg = load_config(self.root)
        self.win = self.cfg["slots"][slot]
        self.collect_cfg = load_collect_config(self.root)
        self.cal = Calendar.load(self.root / "config" / "holidays.csv")
        # T_N_E の写しではなく本体の output を見る（取得中の記録は本体にしか無い）
        self.ex_out = extractor_out_dir(self.collect_cfg, self.root, tne=False)
        self.extractor = extractor_app_dir(self.ex_out, self.collect_cfg, self.root)
        self.erume, self.erume_how = erume_dir(self.root)
        self.koyashi = find_koyashi(self.root, self.cfg, [self.extractor, self.erume])
        self.path = state_path(self.root, day, slot)
        self.log = self.path.with_suffix(".log")
        self.mon = Monitor(self.root, "autopilot")
        if self.path.exists():
            self.st = _json(self.path)
            if self.st is None or self.st.get("schema") != SCHEMA:
                # 作り直すと配信済みを忘れて二重に送りかねない
                raise ValueError(f"運転の記録が読めない: {self.path}（エルメで配信の有無を確かめ、このファイルを別の名前にしてから流す）")
        else:
            self.st = {"schema": SCHEMA, "slot": slot, "date": day.isoformat(), "steps": {}, "spool": [], "seal": {}}

    def sha(self, p: Path) -> str:
        """同じ大きさ・同じ更新日時の間は計算し直さない（取得データは数千ファイルある）。"""
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime_ns)
        if key not in self.hashes:
            self.hashes[key] = spool.digest(p)
        return self.hashes[key]

    def wants(self, name: str) -> bool:
        return name == "check" or name in MODES[self.mode][1]

    def deliver_mode(self) -> str:
        """設定と運転モードの、控えめなほう。"""
        order, cap = list(DELIVER_MODES), "forbid" if self.dry else MODES[self.mode][2]
        return order[min(order.index(self.cfg["deliver"]["mode"]), order.index(cap))]

    def last_seen(self) -> datetime | None:
        """これまでの運転の記録の、いちばん新しい時刻（時計が戻っていないかを見る）。"""
        days = sorted(p for p in base_dir(self.root).glob("????-??-??") if p.is_dir())[-2:]
        seen = [str((_json(p) or {}).get("updated_at") or "") for d in days for p in d.glob("*.json")]
        return datetime.fromisoformat(max(seen)) if seen and max(seen) else None

    # ---- 記録 ----
    def step(self, name: str) -> dict[str, Any]:
        return self.st["steps"].setdefault(name, {"state": "pending", "attempts": 0, "why": ""})

    def save(self) -> None:
        self.st["updated_at"] = self.clock().isoformat(timespec="seconds")
        _write_json(self.path, self.st)

    def mark(self, name: str, state: str, why: str = "", code: str = "") -> None:
        s = self.step(name)
        s.pop("code", None)
        if state == "running":
            s["started_at"] = self.clock().isoformat(timespec="seconds")
        else:
            s.pop("called", None)
        if code:
            s["code"] = code
        changed = (s["state"], s["why"]) != (state, why)
        s.update(state=state, why=why, at=self.clock().isoformat(timespec="seconds"))
        if state == "done":
            self.key(name)
        self.save()
        link.write(self, name)
        s.pop("by_person", None)
        if not changed:
            return
        print(f"[{self.clock():%H:%M:%S}] {SLOTS[self.slot]} {STEPS[name]}: {STATE_TEXT[state]}" + (f" — {why}" if why else ""),
              flush=True)
        info = {"slot": self.slot, "date": self.day.isoformat(), "step": name, "state": state, "why": why}
        self.mon.state["running"] = info if state == "running" else None
        self.mon.state["last"] = info
        if state in BLOCKED:
            self.mon.state["last_error"] = info
        self.mon.write()
        self.mon.event(f"autopilot_{state}", **info)
        level = "critical" if state in BLOCKED else "warn" if state in ("retry", "spooled") or s.get("partial") else ""
        if level:
            flightreport.notify(self, level, f"{name}/{state}/{s.get('code', '')}",
                                f"{self.day:%m/%d} {SLOTS[self.slot]}の「{STEPS[name]}」: {STATE_TEXT[state]}（{why}）")

    def key(self, name: str) -> None:
        """二重を防ぐ鍵（同じ鍵の仕事が終わっていれば、もう一度しない）。確かめるのは各工程の「もう出来ているか」。"""
        d, seal = self.day.isoformat(), self.st["seal"].get("artifact", "")[:12]
        body = _json(self.artifact()) or {} if name == "predict" else {}
        src = self.st.get("evidence", {}).get("collect", {}).get("hash", "")[:12]
        out = {"extract": f"{self.need_mode()}|{self.st.get('market_date', '')}|{self.slot}",
               "predict": f"{d}|{self.cfg['run']['main_strategy']}|{body.get('rule_version', '')}|{src if self.slot == 'morning' else seal}",
               "prepare": f"{d}|{KIND[self.slot]}|{self.st['seal'].get('image', '')[:12]}", "deliver": f"{d}|{KIND[self.slot]}|erume の設定の宛先"}
        if name in out:
            self.st.setdefault("keys", {})[name] = out[name]

    def partial(self, name: str, notes: list[str]) -> None:
        """進めてよいが、できなかったものがある。"""
        if notes:
            self.step(name)["partial"] = True

    # ---- コマンド ----
    def call(self, cmd: list[str], cwd: Path, minutes: float) -> tuple[int, str]:
        for name, s in self.st["steps"].items():
            if s["state"] == "running" and not s.get("called"):
                s["called"] = True                     # 順番待ち → 実行中
                link.write(self, name)
        return self.ask(cmd, cwd, minutes)

    def ask(self, cmd: list[str], cwd: Path, minutes: float) -> tuple[int, str]:
        """様子を聞くだけのコマンド（工程はまだ始まっていない）。"""
        code, out = self.runner(cmd, cwd, self.log, minutes * 60, lambda: flag(self.root, "STOP").exists())
        if code == EXIT_STOPPED:
            raise Hold("stopped", "緊急停止で止めた")
        return code, out

    def stoppred(self, *args: str, minutes: float | None = None) -> tuple[int, str]:
        return self.call([sys.executable, "-m", "stoppred", *args], self.root, minutes or self.cfg["timeout"]["step_min"])

    def out_dir(self, strategy: str) -> Path:
        return self.root / "out" / self.day.isoformat() / strategy

    # ---- 進める ----
    def go(self) -> str:
        """戻り値は運転全体の様子: done / waiting / blocked / halted。"""
        self.reopen()
        for name in STEPS:
            s = self.step(name)
            if not self.wants(name):
                if s["state"] == "pending":
                    self.mark(name, "off", f"設定で無効（{MODES[self.mode][0]}では流さない）")
                continue
            if name == "deliver":
                self.watch_target()
            if s["state"] in PASSED:
                continue
            if s["state"] in BLOCKED:
                return "blocked"
            if s["state"] == "running":                # 前の運転がこの工程の途中で切れた
                if name == "deliver" and s.get("mode"):
                    self.mark(name, "confirm", "erume を動かしている途中で運転が切れた。エルメで配信されたか確かめる", "E504")
                    self.st["delivery_status"] = "RESULT_UNKNOWN"
                    link.write(self, name)
                    return "blocked"
                self.mark(name, "retry", "前の運転がこの工程の途中で切れた。やり直す", "E102")
                s.pop("next_at", None)
            if halted(self.root):
                return "halted"
            if s.get("next_at") and self.clock().isoformat() < s["next_at"]:
                return "waiting"
            before = s["attempts"]
            s["attempts"] += 1
            s.pop("next_at", None)
            s.pop("partial", None)
            self.mark(name, "running")
            try:
                try:
                    why = getattr(self, f"do_{name}")() or ""
                except Hold:
                    raise
                except Exception as e:  # noqa: BLE001  思わぬ失敗も、回数を数えて止める
                    sent = name == "deliver" and s.get("mode")
                    raise Hold("confirm" if sent else "retry", f"{type(e).__name__}: {e}", "E504" if sent else "E102") from e
                self.mark(name, "done", why)
            except Hold as h:
                state = h.state
                if state == "confirm":
                    self.st["delivery_status"] = "RESULT_UNKNOWN"
                if state in ("waiting", "stopped"):    # 待った分・人が止めた分は回数に数えない
                    s["attempts"] = before
                    state = "retry" if state == "stopped" else state
                elif state == "retry":
                    if name not in RETRYABLE or s["attempts"] >= self.cfg["run"]["max_attempts"]:
                        state = "failed"
                    else:
                        s["next_at"] = (self.clock() + timedelta(minutes=self.cfg["run"]["retry_wait_min"])).isoformat()
                self.mark(name, state, h.why, h.code)
                if state in PASSED:
                    continue
                return "halted" if halted(self.root) else ("blocked" if state in BLOCKED else "waiting")
        return "done"

    def reopen(self) -> None:
        """前は流さなかった工程を、今のモードでは流すとき。「取りやめ」は終わりの様子なので、新しい run_id にする。"""
        names = [n for n in STEPS if self.step(n)["state"] == "off" and self.wants(n) and (n != "deliver" or self.deliver_mode() != "forbid")]
        if not names:
            return
        for n in {*names, *(["store_delivery"] if "deliver" in names and self.wants("store_delivery") else [])}:
            self.st["steps"][n] = {"state": "pending", "attempts": 0, "why": ""}
        self.st["run_seq"] = self.st.get("run_seq", 1) + 1
        self.save()

    def watch_target(self) -> None:
        """配信の目標時刻を過ぎたら知らせる（止めない。止めるのは最終締切）。"""
        if self.deliver_mode() == "forbid" or self.st.get("delivery_status") or self.step("deliver")["state"] in PASSED:
            return
        if self.clock() > _at(self.day, self.win["deliver_target"]):
            flightreport.notify(self, "warn", "late", f"{self.day:%m/%d} {SLOTS[self.slot]}の配信が目標の {self.win['deliver_target']} に遅れている"
                                                      f"（最終締切 {self.win['deliver_until']} までは続ける）")

    # ---- 1. 開始の確認 ----
    def do_check(self) -> str:
        self.cal.require_business_day(self.day)
        self.st["versions"] = {"抽出ロイド君": _version(self.extractor), "仲良し君": _version(self.root),
                               "erume": _version(self.erume), "肥し": _version(self.koyashi)}
        if not (self.extractor / "cli.py").is_file():
            raise Hold("failed", f"抽出ロイド君が見つからない: {self.extractor}（python -m stoppred extractor find --save）", "E101")
        if self.erume is None:
            raise Hold("failed", f"{self.erume_how}（config/control.toml の [links] erume_dir）", "E101")
        bad = flightcheck.preflight(self)
        if differ := flightcheck.erume_open(self):
            bad.append(("E302", differ))
        if bad:
            raise Hold("failed", "始められない: " + "・".join(w for _, w in bad), bad[0][0])
        notes = []
        if self.cfg["koyashi"]["start"] and self.koyashi:
            code, out = self.call([self.koyashi_python(), "-m", "app.ops", "start", "--no-browser"], self.koyashi, 10)
            if code not in (0, 2):                     # 2 = 任意の pgAdmin だけ失敗
                notes.append(f"肥しを起動できなかった（{_reason(out, code)}）")
        if self.cfg["apps"]["start"]:
            code, out = self.stoppred("trio", "start", minutes=20)
            if code != 0:
                notes.append(f"抽出ロイド君・erume を起動できなかった（{_reason(out, code)}）")
        self.partial("check", notes)
        return "・".join(notes)

    # ---- 2. 取得 ----
    def need_mode(self) -> str:
        return self.collect_cfg[PURPOSE[self.slot]]["require_modes"][0]

    def window(self) -> tuple[datetime, datetime | None]:
        """collect と同じ、使ってよい取得の範囲。"""
        sec = self.collect_cfg[PURPOSE[self.slot]]
        if self.slot == "morning":
            return _at(self.cal.prev_business_day(self.day), sec["from"]), _at(self.day, sec["until"])
        return _at(self.day, sec["from"]), None

    def runs(self) -> list[dict[str, Any]]:
        """範囲内に始まった、必要なモードの取得記録（始まった順。取得中のものも入る）。"""
        start, end = self.window()
        out = []
        for p in sorted((self.ex_out / "manifest").glob("*.json")):
            r = _json(p)
            if not r or r.get("mode") != self.need_mode():
                continue
            try:
                at = datetime.fromisoformat(r["started_at"])
                fin = datetime.fromisoformat(r["finished_at"]) if r.get("finished_at") else None
            except (KeyError, TypeError, ValueError):
                continue
            if at >= start and (end is None or (fin or at) <= end):
                out.append({**r, "_at": at, "_file": p.name})
        return sorted(out, key=lambda r: r["_at"])

    def usable_runs(self) -> list[dict[str, Any]]:
        return [r for r in self.runs() if r.get("finished_at") and r.get("state") in ("done", "partial")]

    def do_extract(self) -> str:
        from stoppred.gapfill import active_job
        from stoppred.tools.launcher import is_alive

        def usable() -> dict[str, Any] | None:
            good = self.usable_runs()
            return good[-1] if good else None

        def text(r: dict[str, Any]) -> str:
            if r["state"] == "partial":
                self.step("extract")["partial"] = True
            self.st["market_date"] = max((str(x.get("market_date") or "") for x in r.get("files", [])), default="") or None
            return f"{r['_file']}（{r['state']}）" + (f" {r['note'][:200]}" if r.get("note") else "")

        got = usable()
        if got:
            return text(got)
        now = self.clock()
        for r in self.runs():
            if r.get("state") == "running" and now - r["_at"] < timedelta(hours=STALE_RUN_HOURS) and is_alive(r.get("pid")):
                raise Hold("waiting", f"抽出ロイド君が取得中（{r['_file']}）")
        if active_job(self.extractor):
            raise Hold("waiting", "抽出ロイド君がほかの取得をしている")
        if any(r.get("state") == "blocked" for r in self.runs()):
            raise Hold("failed", "取得元にアクセスを断られている。続けて取りに行かない", "E202")
        self.check_space()
        if now > _at(self.day, self.win["extract_until"]):
            raise Hold("failed", f"{self.need_mode()} の取得記録が無いまま {self.win['extract_until']} を過ぎた", "E703")
        if now < _at(self.day, self.win["extract_from"]):
            raise Hold("waiting", f"取得は {self.win['extract_from']} から")
        from stoppred.extractor import extractor_python
        code, out = self.call([extractor_python(self.extractor), "cli.py", "run", "--mode", self.need_mode()],
                              self.extractor, self.cfg["timeout"]["extract_min"])
        got = usable()
        if code == 0 and got:
            return text(got)
        raise Hold("retry", _reason(out, code) if code else "取得は終わったが、使える取得記録が無い", _code(code, "E102" if code else "E201"))

    def check_space(self) -> None:
        """空きが下限を切ったら、新しい取得も、前の成果物の作り直しもしない。一時保存は消さない。"""
        low = self.cfg["preflight"]["min_free_gb"]
        free = min(spool.free_gb(p) for p in (self.root, self.ex_out, spool.base(self)))
        if free < low:
            raise Hold("held", f"空き容量が {free:.1f}GB しかない（下限 {low}GB）。容量を空けてから retry", "E701")

    # ---- 3. 取得データの確認 ----
    def supply(self) -> list[str]:
        """集める所。肥しからの受け取りは、5営業日続けてファイルと同じと確かめてからだけ使う。"""
        from stoppred import koyashi as K
        mode = K.settings(self.collect_cfg)["mode"]
        if mode == "files":
            return []
        ok, why = flightcheck.resupply_ready(self.root, PURPOSE[self.slot], self.day, self.cal)
        if ok:
            return []
        flightreport.notify(self, "warn", "resupply", f"「{K.MODE_TEXT[mode]}」はまだ使えないので、ファイルから集める（{why}。autopilot compare で比べる）")
        return ["--extractor-out", str(self.ex_out)]

    def do_collect(self) -> str:
        code, out = self.stoppred("collect", "--for", PURPOSE[self.slot], "--date", self.day.isoformat(), "--auto-extract", *self.supply(),
                                  minutes=self.cfg["timeout"]["extract_min"])
        if code != 0:
            raise Hold("retry", _reason(out, code), _code(code, "E301"))
        from stoppred.core.datefmt import default_raw
        raw = default_raw(self.root, self.day)
        rec = _json(raw / ("collect.json" if self.slot == "morning" else "collect_judge.json"))
        if not rec:
            raise Hold("failed", f"集めた記録が無い（手で置いたフォルダは自動運転で使わない）: {raw}", "E301")
        self.check_days(rec)
        self.st["collected_at"] = time.time()
        self.st["raw"] = self.raw_hash(raw, rec)
        if self.slot == "close":
            if not rec.get("names"):
                raise Hold("retry", "当日の4本値が1つも無い", "E301")
            return f"{len(rec['names'])} ファイル"
        code, out = self.stoppred("readiness", "--date", self.day.isoformat(), "--json")
        try:
            r = json.loads(out[out.index("{"):])
        except ValueError:
            raise Hold("retry", _reason(out, code), _code(code, "E303")) from None
        sub = not r["can_predict"] and r["can_substitute"] and self.cfg["run"]["allow_substitute"]
        if not r["can_predict"] and not sub:
            lack = [x["label"] for x in r["inputs"] if x["required"] and x["status"] != "ok"]
            raise Hold("retry", f"必須データが足りない（{'・'.join(lack) or r['note']}）", "E301")
        self.st["substitute"] = sub
        return f"{r['level_text']}・信用度 {r['confidence']:.0%}" + ("（代用して予想する）" if sub else "")

    def check_days(self, rec: dict[str, Any]) -> None:
        """当日の4本値（JPX株価・日報）が、要る日の相場か。取得記録に相場日が無い古い版の分は、予想側の照合に任せる。"""
        want = (self.day if self.slot == "close" else self.cal.prev_business_day(self.day)).isoformat()
        used = {Path(str(f.get("src", "")).replace("\\", "/")).name for f in rec.get("files", [])}
        days: dict[str, str] = {}
        names = {m["file"] for m in rec.get("manifests", [])}
        for name in names:
            for f in (_json(self.ex_out / "manifest" / name) or {}).get("files", []):
                key = "JPX株価" if f.get("source") == "JPX株価" else \
                    "日報" if "日報_株式相場表" in str(f.get("sheet")) else ""
                d = f.get("market_date") or ""
                if key and d and Path(str(f["path"])).name in used:
                    days[key] = max(days.get(key, ""), d)
        if days and max(days.values()) < want:
            raise Hold("retry", f"データが古い（要る相場日 {want}・取れたのは {'・'.join(f'{k} {v}' for k, v in days.items())}）", "E302")

    def raw_hash(self, raw: Path, rec: dict[str, Any]) -> str:
        """集めたファイル全体の印。予想の直前に、確かめたときのままかを見る。"""
        files = [{"file_path": str(x["name"]), "file_hash": self.sha(raw / x["name"]) if (raw / x["name"]).is_file() else ""}
                 for x in rec.get("files", []) if x.get("name")]
        return link.total_hash(files)

    # ---- 4・6・9. 肥しに保存 ----
    def koyashi_python(self) -> str:
        from stoppred.extractor import extractor_python
        return extractor_python(self.koyashi)

    def sources(self, step: str) -> list[tuple[str, list[str]]]:
        """肥しの import-source に渡す (取り込み元, フォルダ)。順番は肥しの auto_plan と同じ。"""
        if step == "store_raw":
            out = [("extractor_files", [str(self.extractor)])]
            if self.slot == "close" and (self.extractor / "data" / "quantsniper.db").is_file():
                out.append(("extractor", [str(self.extractor)]))
            return out
        if step == "store_predict":
            from stoppred import tne
            base = tne.active(self.root)
            return [("nakayoshikun", [str(self.root), *([str(base)] if base else [])])]
        return [("erume", [str(self.erume)])]

    def store(self, step: str) -> str:
        try:
            spool.snapshot(self, step)
        except OSError as e:
            flightreport.notify(self, "critical", f"spool/{step}", f"一時保存に写しを残せなかった（{type(e).__name__}: {e.strerror or e}）")
        if self.koyashi is None:
            raise Hold("spooled", "肥しのフォルダが見つからない（config/autopilot.toml の [koyashi] dir）", "E601")
        since = self.window()[0].date().isoformat()
        told = (self.koyashi / "app" / "io" / "import_result.py").is_file()      # 結果を JSON で返せる版（0.9.33 から）
        jobs = self.sources(step)
        olds = [(jobs[0][0], [str(p)]) for p in spool.old_versions(self, step)]  # 元がもう無い版は写しから。古い順
        results, rows = [], 0
        for src, paths in [*olds, *jobs]:
            code, out = self.call([self.koyashi_python(), "-m", "app.cli", "import-source", src, *paths, "--since", since,
                                   *(["--result-json"] if told else [])], self.koyashi, self.cfg["timeout"]["step_min"])
            res = spool.result_of(out) if told else None
            if code != 0:
                raise Hold("spooled", f"{src}: " + (f"{res.get('error_code')} {res.get('error_message') or ''}".strip()[:300] if res else _reason(out, code)),
                           "E601")
            if res:
                results.append(res)
                rows += sum(int(res["counts"].get(k) or 0) for k in ("new", "updated", "unchanged"))
        done, left = spool.confirm(self, step, results, tidy=bool(self.cfg["spool"]["tidy"]))
        self.st.setdefault("stored", {})[step] = {"rows": rows if results else None, "matched": done if results else None,
                                                  "missed": left if results else None,
                                                  "missed_files": spool.missed(self, step)[:20] if results else []}
        part = [r for r in results if r.get("state") == "PARTIAL_SUCCESS"]
        if part:
            self.step(step)["partial"] = True
        return "・".join(s for s, _ in jobs) + (f"（写しと一致 {done} 件" + (f"・未確認 {left} 件" if left else "") + "）" if results else "")

    def do_store(self, step: str) -> str:
        try:
            why = self.store(step)
        except Hold as h:
            if h.state == "spooled":
                self.st["spool"] = [x for x in self.st["spool"] if x["step"] != step] + [self._spooled(step)]
            raise
        self.st["spool"] = [x for x in self.st["spool"] if x["step"] != step]
        return why

    def _spooled(self, step: str) -> dict[str, str]:
        t = self.clock() + timedelta(minutes=self.cfg["run"]["store_retry_min"])
        return {"step": step, "next_at": t.isoformat(timespec="seconds")}

    def do_store_raw(self) -> str:
        return self.do_store("store_raw")

    def do_store_predict(self) -> str:
        return self.do_store("store_predict")

    def do_store_delivery(self) -> str:
        return self.do_store("store_delivery")

    def drain(self) -> None:
        """肥しに入れられなかった分を入れ直す。"""
        for x in list(self.st["spool"]):
            if halted(self.root) or self.clock().isoformat() < x["next_at"]:
                continue
            try:
                self.mark(x["step"], "done", self.do_store(x["step"]))
            except Hold as h:
                self.mark(x["step"], "spooled", h.why, h.code)

    # ---- 5・10. 予想・答え合わせ ----
    def artifact(self) -> Path:
        return self.out_dir(self.cfg["run"]["main_strategy"]) / ("predict.json" if self.slot == "morning" else "judge.json")

    def check_artifact(self) -> None:
        """配信に使う予想・答え合わせが出来ていて、この日のものか。"""
        d, body, status = self.artifact().parent, _json(self.artifact()), _json(self.artifact().parent / "status.json")
        if not body or not status:
            raise Hold("retry", f"{self.artifact().name} が無いか読めない", self.made_code())
        if body.get("target_date") != self.day.isoformat():
            raise Hold("failed", f"{self.artifact().name} の日付が違う（{body.get('target_date')}）", "E302")
        if not status.get("ok") or not (d / ("_DONE" if self.slot == "morning" else "_JUDGED")).exists():
            err = (status.get("error") or {}).get("message", "")
            raise Hold("retry", status.get("held") or err or "終わりの合図が無い", self.made_code())
        fc = status.get("factcheck") or {}
        if self.slot == "close" and fc and not fc.get("ok"):
            raise Hold("held", f"ファクトチェックで食い違いが {fc.get('problems')} 件ある", "E402")

    def made_code(self) -> str:
        return "E401" if self.slot == "morning" else "E402"

    def check_marker(self, started: float) -> None:
        """終わりの合図が、この回のものか（始める前の古い印・成果物より古い印・書きかけの残りは信じない）。"""
        d = self.artifact().parent
        end = d / ("_DONE" if self.slot == "morning" else "_JUDGED")
        if end.stat().st_mtime < max(started, self.artifact().stat().st_mtime) - 2:
            raise Hold("retry", f"終わりの合図 {end.name} が、この回のものではない（古い）", self.made_code())
        left = [p.name for x in ("*.tmp", "*.part") for p in d.glob(x)]
        if left:
            raise Hold("retry", f"書きかけのファイルが残っている（{left[0]}）", "E304")

    def made(self, strategy: str) -> bool:
        """もう出来ていて、作り直さなくてよいか（ほかの予約が先に流した・配信登録のあと）。"""
        end = self.out_dir(strategy) / ("_DONE" if self.slot == "morning" else "_JUDGED")
        if not end.exists():
            return False
        if self.st.get("remake"):                      # 人が「予想からやり直す」を選んだ
            return self.registered()
        return end.stat().st_mtime >= self.st.get("collected_at", float("inf")) or self.registered()

    def keep_old(self, strategy: str) -> None:
        """作り直す前の予想・答え合わせを <時間帯>/old/ に残す（前の版を消さない）。残せなければ作り直さない。"""
        p = self.out_dir(strategy) / self.artifact().name
        if p.is_file():
            self.check_space()
            old = self.path.with_suffix("") / "old" / f"{strategy}_{p.stem}_{_sha(p)[:12]}.json"
            old.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, old)

    def too_late(self, strategy: str) -> bool:
        """もう出した予想を、締め切りのあとに作り直そうとしているか（答えが混ざる・後からの改変になる）。"""
        return self.closed() and (self.out_dir(strategy) / "_DONE").exists()

    def closed(self) -> bool:
        return self.slot == "morning" and self.clock() > _at(self.day, self.win["deliver_until"])

    def do_predict(self) -> str:
        from stoppred.core.datefmt import default_raw
        run, d, notes, remade = self.cfg["run"], self.day.isoformat(), [], False
        main, started = run["main_strategy"], 0.0
        rec = _json(default_raw(self.root, self.day) / ("collect.json" if self.slot == "morning" else "collect_judge.json"))
        if self.st.get("raw") and self.step("collect")["state"] == "done" and \
                self.raw_hash(default_raw(self.root, self.day), rec or {}) != self.st["raw"] and not self.made(main):
            self.step("collect").update(state="retry", why="確かめたあとで変わったので集め直す")
            raise Hold("retry", "集めたデータが、確かめたときと変わっている（集め直す）", "E304")
        for st in dict.fromkeys([main, *run["strategies"]]):
            if self.made(st):
                continue
            if self.too_late(st):
                notes.append(f"{st} は {self.win['deliver_until']} を過ぎたので作り直さない（前の予想のまま）")
                continue
            self.keep_old(st)
            if self.slot == "morning":
                args = ["predict", "--date", d, "--strategy", st, "--notify", "off"]
                args += ["--allow-missing"] if self.st.get("substitute") else []
                ok = (0, 4)                            # 4 = 候補が10未満（参考で補ってある）
            else:
                args = ["judge", "--date", d, "--strategy", st] + ([] if st == main else ["--skip-missing"])
                ok = (0,)
            if st == main:
                started = time.time()
            code, out = self.stoppred(*args)
            remade |= st == main
            if code not in ok:
                if st == main:
                    raise Hold("retry", _reason(out, code), _code(code, self.made_code()))
                notes.append(f"{st} は出せなかった（終了コード {code}）")
        if self.st.get("remake") and self.closed():
            notes.append("予想タイプは締め切りを過ぎたので作り直さない")
        elif run["run_types"]:
            code, _ = self.stoppred("types", *(["run", "--date", d] if self.slot == "morning" else ["judge"]))
            if code != 0:
                notes.append(f"予想タイプは失敗（終了コード {code}）")
        self.check_artifact()
        if remade:
            self.check_marker(started)
        sha, sealed = _sha(self.artifact()), self.st["seal"].get("artifact")
        if sealed and sha != sealed and (self.registered() or self.closed()) and not remade:
            raise Hold("held", f"配信登録か締め切りのあとで {self.artifact().name} が変わっている（作り直さない）", "E304")
        self.st.pop("remake", None)
        self.st["seal"] = {"artifact": sha}
        self.partial("predict", notes)
        return "・".join(notes)

    # ---- 7. 配信準備 ----
    def erume_config(self) -> dict[str, Any]:
        for name in ("config.json", "config.example.json"):
            p = self.erume / "config" / name
            if p.is_file():
                cfg = _json(p)
                if cfg is None:
                    raise Hold("failed", f"erume の設定が読めない: {p}")
                local = self.erume / "config" / "config.local.json"
                loc = _json(local) if local.is_file() else {}
                if loc is None:
                    raise Hold("failed", f"erume の設定が読めない: {local}")
                return {**cfg, **loc}
        raise Hold("failed", "erume の設定が無い")

    def erume_file(self, name: str = "") -> Path:
        """erume の manifest.json。name を渡せば同じフォルダのそのファイル（erume の lib/ledger.mjs と同じ決め方）。"""
        p = self.erume / str(self.erume_config().get("manifest") or "output/manifest.json")
        return p.with_name(name) if name else p

    def registered(self) -> bool:
        p = self.erume_file("registered.json")
        if not p.exists():
            return False
        rows = _json(p, list)
        if rows is None:
            raise Hold("failed", f"erume の配信登録の記録が読めない: {p}")
        return any(r.get("kind") == KIND[self.slot] and r.get("date") == self.day.isoformat() for r in rows)

    def check_seal(self) -> None:
        self.check_artifact()
        if _sha(self.artifact()) != self.st["seal"].get("artifact"):
            raise Hold("held", f"運転のあとで {self.artifact().name} が変わった（retry --step predict でやり直す）", "E304")

    def do_prepare(self) -> str:
        if not self.wants("predict") and "artifact" not in self.st["seal"]:
            self.check_artifact()                      # 予想は別に出してある（配信準備専用・配信専用）
            self.st["seal"]["artifact"] = _sha(self.artifact())
        self.check_seal()
        if self.registered():
            return "erume の記録では配信登録済み"
        node = shutil.which("node")
        if not node:
            raise Hold("failed", "Node.js（node）が見つからない", "E101")
        for script in ("import_images.py", "plan_delivery.py"):
            code, out = self.call([node, "scripts/py.mjs", f"scripts/{script}", "--kind", KIND[self.slot], "--date",
                                   self.day.isoformat()], self.erume, self.cfg["timeout"]["step_min"])
            if code != 0:
                raise Hold("retry", f"{script} {_reason(out, code)}", _code(code, "E501"))
        rows = [m for m in _json(self.erume_file(), list) or []
                if m.get("variant") == VARIANT[self.slot] and m.get("date") == self.day.isoformat()]
        if len(rows) != 1:
            raise Hold("failed", "erume が取り込んだ画像の記録が合わない", "E501")
        img = self.erume / rows[0]["imagePath"]        # 絶対パスならそのまま
        if not img.is_file() or _sha(img) != rows[0]["sha256"]:
            raise Hold("failed", f"erume の画像が記録と違う: {img}", "E304")
        src = self.erume / rows[0]["source"]
        mine = "提供画像" in src.parts
        if mine and src.stat().st_mtime < self.artifact().stat().st_mtime - 600:
            raise Hold("held", f"画像が {self.artifact().name} より古い: {src}", "E501")
        self.st["seal"].update(image=rows[0]["sha256"], image_path=str(img))
        return "仲良し君の画像" if mine else f"手で置いた画像を使う: {src.name}"

    # ---- 8. 配信 ----
    LACK = {"対象日": "E302", "鮮度": "E302", "ハッシュ": "E304", "承認": "E502", "重複": "E505", "時刻": "E703", "記録": "E303"}

    def do_deliver(self) -> str:
        s, mode = self.step("deliver"), self.deliver_mode()
        if self.registered():
            if self.st.get("delivery_status") == "ABORTED":
                raise Hold("held", "人は「配信されていない」と決めたが、erume には配信登録の記録がある。作り直すときは erume の画面から", "E505")
            return self.delivered("erume の記録では配信登録済み。もう一度は送らない")
        if mode == "forbid":
            raise Hold("off", "ドライラン" if self.dry else "設定で無効（配信禁止）")
        self.st["evidences"] = flightcheck.evidences(self, mode)
        lack = [x for x in self.st["evidences"] if not x["ok"]]
        if lack:
            raise Hold("held", "配信へ進む証拠が足りない: " + "・".join(f"{x['name']}（{x['why']}）" for x in lack), self.LACK[lack[0]["name"]])
        s["mode"] = mode
        self.save()
        try:
            code, out = self.stoppred("erume", "--kind", KIND[self.slot], "--date", self.day.isoformat(), "--mode", ERUME_MODE[mode],
                                      "--caller", "controller", "--delivery-mode", mode, "--deadline", self.win["deliver_until"],
                                      "--image-sha256", self.st["seal"]["image"], minutes=self.cfg["deliver"]["timeout_min"])
        except Hold:                                   # 緊急停止で erume を止めた
            code, out = EXIT_STOPPED, ""
        if code == 8:                                  # ほかの配信の処理が実行中（この回は始めていない）
            s.pop("mode")
            raise Hold("waiting", "erume がほかの配信の処理をしている")
        if mode in ("draft", "dryrun"):
            if code != 0:
                raise Hold("held", _reason(out, code), "E503")
            self.partial("deliver", ["途中まで"])
            self.st["delivery_status"] = "PLANNED"
            return "下書きを保存した" if mode == "draft" else "配信計画まで確かめた（エルメには触れていない）"
        try:
            if self.registered():
                return self.delivered("配信登録した")
        except Hold as h:
            raise Hold("confirm", h.why, "E504") from None
        if code == 4:
            self.st["delivery_status"] = "ABORTED"
            raise Hold("held", f"承認されなかったか、erume が配信を許していない（{_reason(out, code)}）。配信していない", "E502")
        if code in (0, 3):
            self.st["delivery_status"] = "ABORTED"
            raise Hold("held", "erume は終わったが、配信登録の記録が無い（下書きのまま）" if code == 0 else _reason(out, code), "E503")
        if code in (1, 2, 6):                          # 登録のボタンを押す前に止まったか、erume の途中の記録で確かめる
            asked, d = flightcheck.erume_json(self, "register_status.mjs", "--kind", KIND[self.slot], "--date", self.day.isoformat(), "--json")
            if asked == 0 and d and not d.get("registered") and not d.get("unresolved") and d.get("state") in (None, "PLANNED", "ABORTED"):
                self.st["delivery_status"] = "ABORTED"
                raise Hold("held", f"配信登録の前に止まった（{_reason(out, code)}）。配信していない", "E503")
        raise Hold("confirm", f"配信されたか分からない（{_reason(out, code)}）。エルメで確かめてから resolve", "E504")

    def delivered(self, why: str) -> str:
        """配信登録まで。送信は、予約の時刻のあとに follow_sent で確かめる。"""
        if self.st.get("delivery_status") != "SENT_CONFIRMED":
            _, d = flightcheck.erume_json(self, "register_status.mjs", "--kind", KIND[self.slot], "--date", self.day.isoformat(), "--json")
            x = (d or {}).get("attempt") or {}
            self.st["delivery_status"] = "SENT_CONFIRMED" if (d or {}).get("state") == "SENT_CONFIRMED" else "REGISTERED"
            try:
                at = datetime.fromisoformat(str(x["sendAt"])).astimezone(JST).replace(tzinfo=None)
            except (KeyError, ValueError):
                at = _at(self.day, self.win["deliver_until"])      # いつ送るか分からないので、いちばん遅い時刻とみなす
            self.st["send_at"] = at.isoformat(timespec="seconds")
        return why

    def follow_sent(self) -> None:
        """登録した配信が送られたかを、予約の時刻のあとに erume に確かめてもらう。確かめられなければ「要確認」。送り直しはしない。"""
        s = self.step("deliver")
        if s["state"] != "done" or self.st.get("delivery_status") != "REGISTERED" or halted(self.root):
            return
        now, at = self.clock(), datetime.fromisoformat(self.st["send_at"])
        if now < at or now.isoformat() < self.st.get("sent_next_at", ""):
            return
        code, d = flightcheck.erume_json(self, "check_sent.mjs", "--kind", KIND[self.slot], "--date", self.day.isoformat(), "--json")
        seen = [x.get("seen") for x in (d or {}).get("results", [])]
        self.st["sent_next_at"] = (now + timedelta(minutes=self.cfg["run"]["store_retry_min"])).isoformat(timespec="seconds")
        if code == 0 and seen and set(seen) == {"sent"} and d.get("confirmed"):
            self.st["delivery_status"] = "SENT_CONFIRMED"
            self.mark("deliver", "done", "送信を確かめた")
        elif now >= at + timedelta(minutes=self.cfg["deliver"]["sent_wait_min"]):
            self.st["delivery_status"] = "RESULT_UNKNOWN"
            self.mark("deliver", "confirm", "配信登録はできたが、送信されたかを確かめられない。エルメの配信履歴を見てから resolve", "E504")
        else:
            self.save()
            return
        if self.wants("store_delivery"):
            self.st["spool"] = [x for x in self.st["spool"] if x["step"] != "store_delivery"] + \
                [{"step": "store_delivery", "next_at": now.isoformat(timespec="seconds")}]      # 変わった記録を入れ直す
            self.save()


# ---------------------------------------------------------------------------
# 運転（run・serve）
# ---------------------------------------------------------------------------
def _lock(root: Path, name: str):
    from stoppred.watch import SingleInstance
    lk = SingleInstance(base_dir(root) / f"{name}.lock")
    return lk if lk.acquire() else None


def ticket(root: Path, now: datetime) -> None:
    """運転の札（各ツールの予約の見送り）を今の時間帯に合わせる。オフなら外す。"""
    cfg, day = load_config(root), now.date()
    if not cfg["ticket"]["enabled"]:
        link.drop_ticket(root)
        return
    if not Calendar.load(root / "config" / "holidays.csv").is_business_day(day):
        return
    for slot in SLOTS:
        w = cfg["slots"][slot]
        if w["enabled"] and now < _at(day, w["deliver_until"]):
            st = _json(state_path(root, day, slot)) or {}
            link.put_ticket(root, day, slot, st.get("run_seq", 1), now, _at(day, w["deliver_until"]))
            return


def fly(root: Path, slot: str, day: date, *, dry_run: bool = False, only_spool: bool = False, **kw) -> str:
    lk = _lock(root, "run")
    if lk is None:
        return "busy"
    try:
        f = Flight(root, slot, day, dry_run=dry_run, **kw)
        if link.enabled(f):
            link.check_run(f)
        res = "spool" if only_spool else f.go()
        f.follow_sent()
        if res == "done" and f.step("deliver")["state"] in BLOCKED:
            res = "blocked"                            # 送信を確かめられなかった
        f.drain()
        link.sync(f, halted(root))
        if res in ("done", "blocked", "spool") and "check" in f.st["steps"]:
            flightreport.finish(f, res)
            if res == "done":
                flightreport.notify(f, "info", "done", f"{day:%m/%d} {SLOTS[slot]}の運転が終わった（{flightreport.STATUS_TEXT[link.overall(f)]}）")
        return res
    finally:
        lk.fh.close()


def due(root: Path, now: datetime) -> list[tuple[str, date]]:
    """いま見る運転。今日の始まった時間帯と、昨日までの「肥しに入れ直す分」が残っているもの。"""
    cfg, today = load_config(root), now.date()
    out = []
    for back in range(1, 8):
        for slot in SLOTS:
            st = _json(state_path(root, today - timedelta(days=back), slot))
            if st and (st.get("spool") or st.get("delivery_status") == "REGISTERED"):
                out.append((slot, today - timedelta(days=back)))
    if Calendar.load(root / "config" / "holidays.csv").is_business_day(today):
        for slot in SLOTS:
            w = cfg["slots"][slot]
            if not w["enabled"] or now < _at(today, w["extract_from"]):
                continue
            # 時間を過ぎてから初めて動いたときは始めない。始まっていたものは続きを見る
            if now <= _at(today, w["deliver_until"]) or state_path(root, today, slot).exists():
                out.append((slot, today))
    return out


def tick(root: Path, *, dry_run: bool = False, clock: Callable[[], datetime] = _now, **kw) -> dict[str, str]:
    res = {}
    ticket(root, clock())
    for slot, day in due(root, clock()):
        # 前の日の分は肥しに入れ直すだけ。予想・配信は続けない
        only = day != clock().date()
        try:
            res[f"{day} {slot}"] = fly(root, slot, day, dry_run=dry_run, only_spool=only, clock=clock, **kw)
        except Exception as e:  # noqa: BLE001  1つの時間帯の失敗で、ほかの時間帯を止めない
            res[f"{day} {slot}"] = "error"
            print(f"[{_now():%H:%M:%S}] ✗ {SLOTS[slot]} {day}: {type(e).__name__}: {e}", flush=True)
    return res


def serve(root: Path, *, dry_run: bool = False) -> int:
    lk = _lock(root, "serve")
    if lk is None:
        print("統合自動運転はもう動いている（二重には動かさない）")
        return 0
    mode = DELIVER_MODES["forbid" if dry_run else load_config(root)["deliver"]["mode"]]
    print(f"統合自動運転を始めた（配信: {mode}）。止めるときは Ctrl+C か python -m stoppred autopilot stop", flush=True)
    said = ""
    try:
        while True:
            now = halted(root)
            if now != said:
                print(f"[{_now():%H:%M:%S}] {now or '再開した'}", flush=True)
                said = now
            if not now:
                try:
                    tick(root, dry_run=dry_run)
                except Exception as e:  # noqa: BLE001  1回の失敗で見張りを終わらせない
                    print(f"[{_now():%H:%M:%S}] ✗ {type(e).__name__}: {e}", flush=True)
            time.sleep(max(5, load_config(root)["run"]["interval_sec"]))
    except KeyboardInterrupt:
        print("統合自動運転を終わった")
        return 0
    finally:
        link.drop_ticket(root)                         # 見張りを終えたら、各ツールの予約を元どおり動かす
        lk.fh.close()


# ---------------------------------------------------------------------------
# 人の操作
# ---------------------------------------------------------------------------
def reset(st: dict[str, Any], step: str | None) -> str:
    """止まった工程を「まだ」に戻す。step を渡せば、その工程から後ろを全部やり直す。"""
    names = list(STEPS)
    steps = st["steps"]
    if steps.get("deliver", {}).get("state") == "confirm":
        return "配信されたか分からないまま。先にエルメで確かめて autopilot resolve --result sent|unsent"
    if step is None:
        step = next((n for n in names if steps.get(n, {}).get("state") in (*BLOCKED, "retry")), None)
        if step is None:
            return "止まっている工程は無い"
        targets = [step]
    else:
        targets = names[names.index(step):]
        if steps.get("deliver", {}).get("state") == "done" and "deliver" in targets:
            return "この運転はもう配信まで終わっている。二重配信を防ぐため、配信より前からはやり直せない"
        if "predict" in targets:
            st["remake"] = True                        # 出来ている予想も作り直す（do_predict が終わったら消す）
    if any(steps.get(n, {}).get("state") in ("done", "off") for n in targets):
        st["run_seq"] = st.get("run_seq", 1) + 1       # 終わった工程からやり直すのは、新しい運転
    for n in targets:
        steps[n] = {"state": "pending", "attempts": 0, "why": "やり直し", "by_person": True}
    if "deliver" in targets:
        st.pop("evidences", None)
    return ""


def edit(root: Path, slot: str, day: date, change: Callable[[dict[str, Any]], str]) -> int:
    lk = _lock(root, "run")
    if lk is None:
        print("✗ いま運転中。終わってからもう一度（急ぐなら autopilot stop）", file=sys.stderr)
        return 1
    try:
        p = state_path(root, day, slot)
        st = _json(p)
        bad = change(st) if st else f"{day} の{SLOTS[slot]}の運転の記録が無い"
        if bad:
            print(f"✗ {bad}", file=sys.stderr)
            return 1
        _write_json(p, st)
        return 0
    finally:
        lk.fh.close()


def _resolve(result: str) -> Callable[[dict[str, Any]], str]:
    def change(st: dict[str, Any]) -> str:
        s = st["steps"].get("deliver", {})
        if s.get("state") != "confirm":
            return "「要確認」の配信は無い"
        s.pop("mode", None)
        s.pop("code", None)
        s.update({"state": "done", "why": "人が確かめた: 配信されていた"} if result == "sent" else
                 {"state": "pending", "attempts": 0, "why": "人が確かめた: 配信されていない"}, by_person=True)
        st["delivery_status"] = "SENT_CONFIRMED" if result == "sent" else "ABORTED"
        return ""
    return change


def status_lines(root: Path, day: date) -> list[str]:
    out = [f"統合自動運転 {day}（配信: {DELIVER_MODES[load_config(root)['deliver']['mode']]}）" + (f"　{h}" if (h := halted(root)) else "")]
    for slot, title in SLOTS.items():
        st = _json(state_path(root, day, slot))
        out.append(f"■ {title}" + ("" if st else ": まだ流していない"))
        for name, label in STEPS.items() if st else ():
            s = st["steps"].get(name) or {"state": "pending", "why": ""}
            out.append(f"  {MARK.get(s['state'], '✗')} {label}: {STATE_TEXT[s['state']]}" + (f" — {s['why']}" if s["why"] else ""))
        if st and st.get("versions"):
            out.append("  版: " + "・".join(f"{k} {v}" for k, v in st["versions"].items()))
    return out


def cli(args: Any, root: Path) -> int:
    """終了コード: 0 うまくいった・途中（待っている） / 1 止まっている・できない / 3 休場日。"""
    root = Path(root)
    day = to_date(args.date) if args.date else _now().date()
    if args.action in ("run", "retry", "resolve", "plan", "compare") and not args.slot:
        print("✗ --slot morning か --slot close が要る", file=sys.stderr)
        return 1
    if args.action == "serve":
        return serve(root, dry_run=args.dry_run)
    if args.action == "run":
        Calendar.load(root / "config" / "holidays.csv").require_business_day(day)
        res = fly(root, args.slot, day, dry_run=args.dry_run, mode=args.mode)
        if res == "busy":
            print("✗ ほかの運転が動いている", file=sys.stderr)
            return 1
        print("\n".join(status_lines(root, day)))
        return 0 if res in ("done", "waiting") else 1
    if args.action == "plan":
        print("\n".join(flightreport.plan(Flight(root, args.slot, day, dry_run=args.dry_run, mode=args.mode))))
        return 0
    if args.action == "dashboard":
        return flightreport.serve(root, args.port)
    if args.action == "compare":
        Calendar.load(root / "config" / "holidays.csv").require_business_day(day)
        row = flightcheck.compare(root, day, PURPOSE[args.slot])
        ok, why = flightcheck.resupply_ready(root, PURPOSE[args.slot], day, Calendar.load(root / "config" / "holidays.csv"))
        print(f"{'✓ 同じ' if row['ok'] else '✗ 違う: ' + row['why']}（{row['files']} ファイル）。肥し方式: {'使える' if ok else 'まだ使えない'}（{why}）")
        return 0 if row["ok"] else 1
    if args.action in ("pause", "stop"):
        p = flag(root, args.action.upper())
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_now().isoformat(), encoding="utf-8")
        print("一時停止にした（今の工程が終わったら止まる）" if args.action == "pause" else "緊急停止にした（今の工程も止める）")
        return 0
    if args.action == "resume":
        for n in ("PAUSE", "STOP"):
            flag(root, n).unlink(missing_ok=True)
        print("再開した（止まっていた工程の続きから）")
        return 0
    if args.action == "retry":
        return edit(root, args.slot, day, lambda st: reset(st, args.step))
    if args.action == "resolve":
        if not args.result:
            print("✗ --result sent（配信されていた）か unsent（されていない）が要る", file=sys.stderr)
            return 1
        return edit(root, args.slot, day, _resolve(args.result))
    if args.json:
        body = {"date": day.isoformat(), "halted": halted(root), "slots": {s: _json(state_path(root, day, s)) for s in SLOTS}}
        if load_config(root).get("link", {}).get("enabled"):
            body["link"] = {s: link.statuses(root, day, s, (body["slots"][s] or {}).get("run_seq", 1)) for s in SLOTS}
        print(json.dumps(body, ensure_ascii=False, indent=1))
    else:
        print("\n".join(status_lines(root, day)))
    return 0
