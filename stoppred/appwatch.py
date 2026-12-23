"""3アプリの見守りモニター（抽出ロイド君・仲良し君・erume）の「中身」: 今どうなっているかを読むだけの部分。

画面（ロボットのアニメ）は stoppred/gui/monitor_window.py。ここは tkinter を使わないので、テストやコマンドからも呼べる。

どれも **読むだけ**（相手のアプリのファイルを書き換えない・相手に命令を送らない）:

  抽出ロイド君  <抽出ロイド君>/run/server.json（本体が自分で書く。PID とポート）があれば、そのポートに
                GET /api/jobs/active → GET /api/status/<ジョブ>（どちらも読むだけの問い合わせ。127.0.0.1 だけ、1 秒で諦める）
                で 済/全体・％・残り秒・いまの銘柄・失敗数・新しいログ（warn / error）を取る。
                設定は <抽出ロイド君>/settings.json の決まった項目だけ（鍵・パスワード・クッキーは読んでも出さない）。
  仲良し君      out/monitor/<gui|watch|cli>.json（状況モニター。stoppred/monitor.py）の running（手順と今の段）・
                last・last_error と、その PID が生きているか。設定は config/control.toml・watch.toml。
  erume         <erume>/logs/daily/<今日>_<種類>.log（erume の daily.mjs が書く）の終わりの 16KB だけ。
                「毎日の配信: … 開始」「[1]〜[3] 手順」「✗ …」「終了（終了コード N）」を拾う。
                設定は <erume>/config/config.json の schedule（時刻・オン／オフ・進め方）だけ。

相手のフォルダは stoppred/links.py の resolve_peers（[links] の設定・T_N_E・隣のフォルダ）で決め、10 分覚えておく。

軽さ:
  - ファイルは大きさと更新時刻が変わったときだけ読み直す（変わっていなければ前の結果を使う）。
  - プロセス一覧は取らない（PID が生きているかを1つずつ聞くだけ）。
  - 画面が見えている間だけ、[appmonitor] poll_sec（既定 2 秒）ごとに別スレッドで呼ばれる。

状態（state）:  off 止まっている / idle 待機 / work 作業中（歩く）/ run もうすぐ終わる・急いでいる（走る）/
                panic あわてている（再試行・警告・進まない）/ error エラー / done 終わった
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

JST = timezone(timedelta(hours=9))
APPS = ("extractor", "nakayoshi", "erume")
TITLE = {"extractor": "抽出ロイド君", "nakayoshi": "仲良し君", "erume": "erume"}
ROLE = {"extractor": "データを集める（in）", "nakayoshi": "分析して予想する", "erume": "配信する（out）"}
STATE_LABEL = {"off": "止まっている", "idle": "待機中", "work": "作業中", "run": "もうすぐ終わる",
               "panic": "あわてている", "error": "エラー", "done": "終わった"}
DEFAULTS: dict[str, Any] = {
    "enabled": True,          # false ならメニューから開けない（見守りモニターを使わない）
    "open_on_start": False,   # メイン画面を開いたら見守りモニターも開く
    "fps": 8,                 # アニメのこま数（1 秒に何回描くか。4〜15。少ないほど軽い）
    "poll_sec": 2,            # 何秒ごとに3つのアプリの様子を読むか（1〜30）
    "topmost": False,         # いつもほかの窓より手前に出す
    "demo": False,            # 模擬データ（デモ）で動かす
    "stall_sec": 180,         # 作業中なのにこの秒数進まなければ「あわてている」
    "error_hold_sec": 600,    # エラーをこの秒数のあいだ吹き出しで出し続ける
    "extractor_port": 0,      # 抽出ロイド君のポート。0 = run/server.json から（無ければ 5000）
}
# 抽出ロイド君の settings.json から出す項目（これ以外は読んでも出さない。鍵などが入っているため）
EXTRACTOR_KEYS = [("trigger_enabled", "自動トリガー"), ("trigger_times", "トリガーの時刻"),
                  ("trigger_mode", "トリガーで流すモード"), ("trigger_plan", "時刻ごとのモード"),
                  ("weekly_enabled", "週次トリガー"), ("schedule", "定時の取得"),
                  ("tne_enabled", "T_N_E に置く"), ("manifest_enabled", "取得記録（manifest）"),
                  ("resume_enabled", "途中から再開"), ("headless", "ブラウザを隠す"),
                  ("export_format", "出力の形式")]
EXTRACTOR_DEFAULTS = {"trigger_enabled": False, "trigger_times": ["08:45"], "trigger_mode": "batch",
                      "trigger_plan": [], "weekly_enabled": False, "schedule": ["15:20", "16:50"],
                      "tne_enabled": True, "manifest_enabled": True, "resume_enabled": True, "headless": True,
                      "export_format": "xlsx"}
_SECRET = re.compile(r"(?i)(api[_-]?key|token|password|passwd|secret|cookie)\s*[=:]\s*\S+")
_URL_SECRET = re.compile(r"(?i)([?&](?:api[_-]?key|token|key|apikey)=)[^&\s]+")


def _now() -> float:
    return time.time()


def _clean(s: Any, n: int = 80) -> str:
    """画面に出す1行（秘密らしいものは伏せる・長すぎれば切る）。"""
    t = _URL_SECRET.sub(r"\1***", _SECRET.sub(r"\1=***", str(s or ""))).replace("\n", " ").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _fmt_val(v: Any) -> str:
    if isinstance(v, bool):
        return "オン" if v else "オフ"
    if isinstance(v, (list, tuple)):
        if not v:
            return "（なし）"
        return "、".join(_fmt_val(x) if not isinstance(x, (list, tuple)) else " ".join(str(y) for y in x) for x in v)
    if v is None or v == "":
        return "（空）"
    return str(v)


def load_config(root: str | Path) -> dict[str, Any]:
    """config/control.toml（＋ control.local.toml）の [appmonitor]。読めなければ既定。値は範囲に収める。"""
    try:
        from stoppred.control import load_control
        c = dict(load_control(root).get("appmonitor") or {})
    except Exception:  # noqa: BLE001
        c = {}
    out = dict(DEFAULTS)
    out.update({k: v for k, v in c.items() if k in DEFAULTS})

    def _int(k: str, lo: int, hi: int) -> int:
        try:
            return max(lo, min(hi, int(out[k])))
        except (TypeError, ValueError):
            return int(DEFAULTS[k])
    out["fps"] = _int("fps", 4, 15)
    out["poll_sec"] = _int("poll_sec", 1, 30)
    out["stall_sec"] = _int("stall_sec", 30, 3600)
    out["error_hold_sec"] = _int("error_hold_sec", 30, 86400)
    out["extractor_port"] = _int("extractor_port", 0, 65535)
    for k in ("enabled", "open_on_start", "topmost", "demo"):
        out[k] = bool(out[k])
    return out


def save_config(root: str | Path, **values: Any) -> None:
    from stoppred.control import save_control
    save_control(root, {"appmonitor": {k: v for k, v in values.items() if k in DEFAULTS}})


@dataclass
class AppState:
    key: str
    state: str = "off"
    pct: float | None = None          # 0〜100。分からなければ None（行ったり来たりする）
    done: int | None = None
    total: int | None = None
    eta: int | None = None            # 残りの秒（目安）
    elapsed: int | None = None
    step: str = ""                    # いまの手順・いまの銘柄
    message: str = ""                 # 吹き出し（ふつうの言葉）
    error: str = ""                   # エラーの吹き出し（赤）
    detail: list[str] = field(default_factory=list)   # 画面の下に出す説明
    settings: list[tuple[str, str]] = field(default_factory=list)
    where: str = ""                   # 読んだ場所

    @property
    def title(self) -> str:
        return TITLE[self.key]

    @property
    def label(self) -> str:
        return STATE_LABEL.get(self.state, self.state)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["title"], d["label"] = self.title, self.label
        d["settings"] = [list(x) for x in self.settings]
        return d


def eta_text(sec: int | None) -> str:
    if sec is None:
        return ""
    sec = max(0, int(sec))
    if sec < 60:
        return f"あと約{sec}秒"
    if sec < 3600:
        return f"あと約{(sec + 30) // 60}分"
    return f"あと約{sec // 3600}時間{(sec % 3600) // 60}分"


def progress_text(st: AppState) -> str:
    parts = []
    if st.pct is not None:
        parts.append(f"{st.pct:.0f}%")
    if st.done is not None and st.total:
        parts.append(f"{st.done}/{st.total}")
    if st.eta is not None:
        parts.append(eta_text(st.eta))
    elif st.state in ("work", "run", "panic") and st.elapsed is not None:
        parts.append(f"経過 {st.elapsed // 60}分{st.elapsed % 60:02d}秒")
    return "  ".join(parts)


# ---------------------------------------------------------------------------
# 小さな道具
# ---------------------------------------------------------------------------
class _FileCache:
    """大きさと更新時刻が同じなら前の結果を返す。"""

    def __init__(self) -> None:
        self._d: dict[str, tuple[tuple[int, int], Any]] = {}

    def get(self, p: Path, read):
        try:
            st = os.stat(p)
        except OSError:
            self._d.pop(str(p), None)
            return None
        sig = (st.st_size, st.st_mtime_ns)
        hit = self._d.get(str(p))
        if hit and hit[0] == sig:
            return hit[1]
        try:
            val = read(p)
        except (OSError, ValueError):
            val = None
        self._d[str(p)] = (sig, val)
        return val


def _json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8-sig"))


def _tail(p: Path, n: int = 16384) -> str:
    with open(p, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - n))
        data = f.read()
    for enc in ("utf-8", "cp932"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _alive(pid: Any) -> bool:
    try:
        from stoppred.tools.launcher import is_alive
        return is_alive(int(pid or 0))
    except Exception:  # noqa: BLE001
        return False


def _iso_ts(s: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except (TypeError, ValueError):
        return None


_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_json(port: int, path: str, timeout: float = 1.0) -> Any:
    """127.0.0.1 の GET だけ（プロキシを通さない）。"""
    with _NOPROXY.open(f"http://127.0.0.1:{int(port)}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# 見守り役
# ---------------------------------------------------------------------------
class Watcher:
    """3つのアプリの様子を読む。poll() を何度も呼ぶ（呼ぶ間隔は画面が決める）。状態をまたいで覚えることがある
    （進まない時間・抽出ロイド君のログの読んだ位置・最後のエラー）ので、1つ作って使い回す。"""

    def __init__(self, root: str | Path, cfg: dict[str, Any] | None = None) -> None:
        self.root = Path(root)
        self.cfg = cfg or load_config(self.root)
        self.files = _FileCache()
        self._peers: tuple[float, dict[str, Any]] | None = None
        self._moved: dict[str, tuple[Any, float]] = {}       # 進みの印 → 最後に変わった時刻
        self._ex_job: dict[str, Any] = {"id": None, "log_n": 0, "warn_at": 0.0, "warn": "", "failed": 0,
                                        "last": None, "last_at": 0.0, "jobs_at": 0.0}
        self._settings: tuple[float, dict[str, list[tuple[str, str]]]] | None = None

    # ------------------------------------------------------------ 相手のフォルダ
    def peers(self) -> dict[str, Any]:
        if self._peers and _now() - self._peers[0] < 600:
            return self._peers[1]
        try:
            from stoppred.links import links_config, resolve_peers
            p = resolve_peers(self.root, links_config(self.root))
            res = {k: v.app_dir for k, v in p.items()}
        except Exception:  # noqa: BLE001
            res = {"extractor": "", "erume": ""}
        self._peers = (_now(), res)
        return res

    def forget_peers(self) -> None:
        self._peers = None
        self._settings = None

    # ------------------------------------------------------------ 進まない時間
    def _stalled(self, key: str, mark: Any) -> float:
        prev = self._moved.get(key)
        if prev is None or prev[0] != mark:
            self._moved[key] = (mark, _now())
            return 0.0
        return _now() - prev[1]

    # ------------------------------------------------------------ 仲良し君
    def nakayoshi(self) -> AppState:
        st = AppState("nakayoshi", where=str(self.root / "out" / "monitor"))
        mdir = self.root / "out" / "monitor"
        alive, running, lasts, errors = [], [], [], []
        for src, name in (("gui", "メイン画面"), ("watch", "自動読み込み"), ("cli", "コマンド")):
            d = self.files.get(mdir / f"{src}.json", _json)
            if not isinstance(d, dict):
                continue
            live = _alive(d.get("pid"))
            if live:
                alive.append(name)
            r = d.get("running")
            if live and isinstance(r, dict):
                running.append((name, r))
            if isinstance(d.get("last"), dict):
                lasts.append((name, d["last"]))
            if isinstance(d.get("last_error"), dict):
                errors.append((name, d["last_error"]))
        now = _now()
        hold = self.cfg["error_hold_sec"]
        recent_err = None
        for name, e in errors:
            t = _iso_ts(e.get("at"))
            if t and now - t < hold and (recent_err is None or t > recent_err[0]):
                recent_err = (t, name, e)
        last = max(lasts, key=lambda x: str(x[1].get("ended_at") or ""), default=None)
        if running:
            name, r = running[0]
            steps = list(r.get("steps") or [])
            idx = int(r.get("step_index") or 0)
            t0 = _iso_ts(r.get("started_at"))
            st.elapsed = int(now - t0) if t0 else None
            st.step = _clean(r.get("step") or r.get("title"))
            if steps:
                st.done, st.total = idx, len(steps)
                st.pct = min(99.0, idx * 100.0 / len(steps))
                if idx > 0 and st.elapsed:
                    st.eta = int(st.elapsed / idx * (len(steps) - idx))
            st.state = "work"
            if st.pct is not None and _near_end(st):
                st.state = "run"
            st.message = f"{_clean(r.get('title'), 30)}：{st.step}"
            stall = self._stalled("nakayoshi", (r.get("started_at"), idx))
            if recent_err and t0 and recent_err[0] >= t0:
                st.state = "panic"
                st.message = f"うまくいかない手順があった（{_clean(recent_err[2].get('step'), 24)}）。続けています"
            elif stall > self.cfg["stall_sec"]:
                st.state = "panic"
                st.message = f"「{st.step}」が {int(stall // 60)} 分進んでいません"
            st.detail.append(f"{name}で実行中（{_clean(r.get('trigger'))}）")
        else:
            self._stalled("nakayoshi", None)
            st.state = "idle" if alive else "off"
            st.message = ("見張っています（" + "・".join(alive) + "）") if alive else "仲良し君は今は動いていません"
            if last:
                name, l_ = last
                te = _iso_ts(l_.get("ended_at"))
                if te and now - te < 120 and l_.get("result") in ("ok", "warn"):
                    st.state, st.pct = "done", 100.0
                    st.message = f"終わりました：{_clean(l_.get('title'), 30)}"
                st.detail.append(f"前回: {_clean(l_.get('title'), 30)} → {_result_word(l_.get('result'))}"
                                 f"（{str(l_.get('ended_at') or '')[11:16]}）")
        if recent_err and st.state not in ("work", "run", "panic"):
            t, name, e = recent_err
            code = e.get("exit_code")
            st.state = "error"
            st.error = f"{_clean(e.get('step'), 24)} が終了コード {code}（{_code_title(code)}）"
            st.detail.append(f"{name}: {datetime.fromtimestamp(t, JST):%H:%M} {st.error}")
        return st

    # ------------------------------------------------------------ 抽出ロイド君
    def extractor(self) -> AppState:
        app = self.peers().get("extractor") or ""
        st = AppState("extractor", where=app)
        if not app or not Path(app).is_dir():
            st.state, st.message = "off", "抽出ロイド君のフォルダが見つかりません（設定 → つながり）"
            return st
        rec = self.files.get(Path(app) / "run" / "server.json", _json)
        port = self.cfg["extractor_port"] or int((rec or {}).get("port") or 0) or 5000
        if not isinstance(rec, dict) or not _alive(rec.get("pid")):
            if not self.cfg["extractor_port"]:
                st.state, st.message = "off", "抽出ロイド君は今は動いていません"
                return st
        j = self._ex_job
        try:
            active = _http_json(port, "/api/jobs/active")
        except (OSError, ValueError):
            st.state, st.message = "off", f"抽出ロイド君に問い合わせできません（ポート {port}）"
            return st
        jid = (active or {}).get("job_id")
        if jid and jid != j["id"]:
            j.update(id=jid, log_n=0, warn_at=0.0, warn="", failed=0)
        if not jid and j["id"]:                         # いま終わったジョブ: 最後の様子を1回だけ読む
            try:
                j["last"] = _http_json(port, f"/api/status/{j['id']}?log_offset={j['log_n']}")
                j["last_at"] = _now()
            except (OSError, ValueError):
                j["last"] = None
            j["id"] = None
        if not jid and _now() - j.get("jobs_at", 0.0) >= 10:
            # 次の問い合わせまでに始まって終わった短いジョブも拾う（取得の履歴 /api/jobs。待機中に 10 秒に1回だけ）
            j["jobs_at"] = _now()
            try:
                rec = ((_http_json(port, "/api/jobs") or {}).get("jobs") or [None])[0]
            except (OSError, ValueError):
                rec = None
            ft = _iso_ts((rec or {}).get("finished_at"))
            if isinstance(rec, dict) and ft and ft > j.get("last_at", 0.0) + 1 and rec.get("id") != (j.get("last") or {}).get("id"):
                j["last"], j["last_at"] = rec, ft
        if not jid:
            self._stalled("extractor", None)
            last = j.get("last")
            st.state, st.message = "idle", "待機中（次の取得を待っています）"
            if isinstance(last, dict) and _now() - j["last_at"] < self.cfg["error_hold_sec"]:
                s = last.get("state")
                if s in ("error", "blocked"):
                    st.state = "error"
                    st.error = ("アクセス制限で止まりました" if s == "blocked" else "取得がエラーで止まりました") + \
                               (f"：{_clean(last.get('note'), 40)}" if last.get("note") else "")
                elif s == "done" and _now() - j["last_at"] < 120:
                    st.state, st.pct = "done", 100.0
                    st.message = f"取得が終わりました（{_clean(last.get('mode'), 20)}）"
                st.detail.append(f"前回: {_clean(last.get('mode'), 20)} → {s}"
                                 + (f"  失敗 {last['failed_n']} 件" if "failed_n" in last else ""))
            return st
        try:
            s = _http_json(port, f"/api/status/{jid}?log_offset={j['log_n']}")
        except (OSError, ValueError):
            st.state, st.message = "panic", "抽出ロイド君の返事がありません"
            return st
        logs = s.get("logs") or []
        j["log_n"] += len(logs)
        for lg in logs:
            if lg.get("level") in ("warn", "error"):
                j["warn_at"], j["warn"] = _now(), _clean(lg.get("msg"), 50)
        st.done, st.total = s.get("done"), s.get("total")
        st.pct = float(s["percent"]) if s.get("percent") is not None else None
        st.eta = s.get("eta")
        st.elapsed = s.get("elapsed")
        st.step = _clean(s.get("current"), 40)
        b = s.get("batch") or {}
        if b and b.get("steps"):                        # 一括抽出: ロボットの位置は全体（済んだ段＋いまの段の割合）
            n, dn = int(b["steps"]), int(b.get("done_steps") or 0)
            st.pct = min(99.0, (dn + (st.pct or 0) / 100.0) * 100.0 / max(n, 1))
            st.detail.append(f"一括 {b.get('step', dn)}/{n} 段（{_clean(b.get('label'), 24)}）")
            st.eta = None if b.get("left_steps") else st.eta   # 段が残っている間はその段の残りしか分からない
        st.state = "work"
        if st.pct is not None and _near_end(st):
            st.state = "run"
        st.message = f"{_clean(s.get('mode'), 16)}：{st.step}"
        failed = int(s.get("failed_n") or 0)
        if s.get("state") == "stopping":
            st.state, st.message = "panic", "止めています（今の分を保存中）"
        elif failed > j["failed"]:
            st.state, st.message = "panic", f"取れない銘柄があります（失敗 {failed} 件）"
            j["warn_at"] = _now()
        elif _now() - j["warn_at"] < 20 and j["warn"]:
            st.state, st.message = "panic", j["warn"]
        elif self._stalled("extractor", (jid, st.done, st.step)) > self.cfg["stall_sec"]:
            st.state, st.message = "panic", "しばらく進んでいません"
        j["failed"] = failed
        st.detail.append(f"行数 {s.get('rows', 0):,}  スキップ {s.get('skipped', 0)}  失敗 {failed}")
        return st

    # ------------------------------------------------------------ erume
    def erume(self) -> AppState:
        app = self.peers().get("erume") or ""
        st = AppState("erume", where=app)
        if not app or not Path(app).is_dir():
            st.state, st.message = "off", "erume のフォルダが見つかりません（設定 → つながり）"
            return st
        logdir = self._erume_logdir(Path(app))
        st.where = str(logdir)
        f = self._newest_log(logdir)
        if f is None:
            self._stalled("erume", None)
            st.state, st.message = "idle", "今日の配信はまだ始まっていません"
            return st
        info = self.files.get(f, lambda p: parse_erume_log(_tail(p)))
        if not info:
            st.state, st.message = "idle", "配信の記録を読めません"
            return st
        kind = f.stem.split("_", 1)[-1]
        word = {"morning": "朝の予想", "result": "結果"}.get(kind, kind)
        try:
            age = _now() - f.stat().st_mtime
        except OSError:
            age = 0.0
        if info["running"]:
            st.done, st.total = info["step"], 3
            st.pct = min(99.0, info["step"] * 100.0 / 3)
            st.step = info["step_title"]
            st.state = "run" if info["step"] >= 3 else "work"
            st.message = f"{word}の配信：{st.step or '準備中'}"
            if info["error"]:
                st.state, st.message = "panic", info["error"]
            elif age > self.cfg["stall_sec"] * 3:
                st.state, st.message = "panic", f"ログが {int(age // 60)} 分止まっています（承認待ちかも）"
        else:
            code = info["code"]
            if code in (0, 3, 5):
                st.state = "done" if age < 120 else "idle"
                st.pct = 100.0 if st.state == "done" else None
                st.message = {0: f"{word}の配信が終わりました", 3: "今日は休みなので配信しません",
                              5: f"{word}の配信を登録しました"}[code]
            elif age < self.cfg["error_hold_sec"]:
                st.state = "error"
                st.error = {1: "配信が失敗しました", 4: "承認されず保留になりました",
                            6: "LINE の画面が変わっていて止まりました"}.get(code, f"終了コード {code} で止まりました")
                if info["error"]:
                    st.error += f"：{info['error']}"
            else:
                st.state, st.message = "idle", f"前回の{word}は終了コード {code}"
        st.detail.append(f"記録: {f.name}")
        return st

    def _newest_log(self, logdir: Path) -> Path | None:
        """logs/daily の一番新しい <日付>_<種類>.log（18 時間より古ければ無し）。一覧はフォルダの時刻が変わったときだけ取り直す
        （ファイル名の日付は配信の日なので、今日の名前に限らない。夜中をまたいだ回・日付を決めた回も拾う）。"""
        try:
            sig = os.stat(logdir).st_mtime_ns
        except OSError:
            return None
        hit = getattr(self, "_erume_list", None)
        if not hit or hit[0] != (str(logdir), sig):
            try:
                names = [e.path for e in os.scandir(logdir) if e.is_file() and e.name.endswith(".log") and "_" in e.name]
            except OSError:
                names = []
            self._erume_list = ((str(logdir), sig), names)
        best, bt = None, 0.0
        for n in self._erume_list[1]:
            try:
                t = os.stat(n).st_mtime
            except OSError:
                continue
            if t > bt:
                best, bt = Path(n), t
        return best if best is not None and _now() - bt < 18 * 3600 else None

    def _erume_logdir(self, app: Path) -> Path:
        cfg = self.files.get(app / "config" / "config.json", _json) or {}
        sch = (cfg.get("schedule") or {}) if isinstance(cfg, dict) else {}
        d = sch.get("logDir") or os.path.join((cfg.get("upload") or {}).get("screenshotDir") or "logs", "daily") \
            if isinstance(cfg, dict) else "logs/daily"
        p = Path(d)
        return p if p.is_absolute() else app / p

    # ------------------------------------------------------------ 設定の様子
    def settings(self, force: bool = False) -> dict[str, list[tuple[str, str]]]:
        """各アプリの主な設定（オン／オフ・時刻）。15 秒に1回まで読む。"""
        if not force and self._settings and _now() - self._settings[0] < 15:
            return self._settings[1]
        out = {"extractor": self._settings_extractor(), "nakayoshi": self._settings_nakayoshi(),
               "erume": self._settings_erume()}
        self._settings = (_now(), out)
        return out

    def _settings_nakayoshi(self) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = []
        try:
            from stoppred.control import load_control
            c = load_control(self.root)
        except Exception:  # noqa: BLE001
            return [("設定", "読めません（config/control.toml）")]
        try:
            from stoppred.watch import load_watch_config
            w = load_watch_config(self.root)
        except Exception:  # noqa: BLE001
            w = {}
        t = c["trigger"]
        lv = {1: "1 分析まで", 2: "2 予想まで", 3: "3 erume まで"}.get(int(w.get("level", 0) or 0), str(w.get("level", "")))
        rows += [("自動読み込み（watch）", _fmt_val(w.get("enabled", True))), ("どこまで自動", lv),
                 ("ファイルが入ったら予想", _fmt_val(t.get("on_file"))), ("ボタンで予想", _fmt_val(t.get("on_button"))),
                 ("時刻で予想", _fmt_val(t.get("on_time")) + (f"（{_fmt_val(t.get('times'))}）" if t.get("on_time") else "")),
                 ("時刻で erume に送る", _fmt_val(t.get("time_notify"))),
                 ("予想する銘柄数", f"上昇 {c['count']['up']}・下落 {c['count']['down']}"),
                 ("JAX の値幅表の代用", _fmt_val((c.get("substitute") or {}).get("jax_missing", True))),
                 ("当日の4本値の代用", _fmt_val((c.get("substitute") or {}).get("quote_today", True))),
                 ("T_N_E で受け渡し", _fmt_val((c.get("tne") or {}).get("enabled", True))),
                 ("つながりの表示", _fmt_val((c.get("links") or {}).get("enabled", True))),
                 ("状況モニター（out/monitor）", _fmt_val((c.get("monitor") or {}).get("enabled", True)))]
        return rows

    def _settings_extractor(self) -> list[tuple[str, str]]:
        app = self.peers().get("extractor") or ""
        if not app:
            return [("場所", "見つかりません")]
        raw = self.files.get(Path(app) / "settings.json", _json)
        s = dict(EXTRACTOR_DEFAULTS)
        if isinstance(raw, dict):
            s.update({k: raw[k] for k, _ in EXTRACTOR_KEYS if k in raw})
        rows = [(label, _fmt_val(s.get(k))) for k, label in EXTRACTOR_KEYS]
        rows.append(("設定ファイル", "settings.json" if isinstance(raw, dict) else "無い（既定のまま）"))
        return rows

    def _settings_erume(self) -> list[tuple[str, str]]:
        app = self.peers().get("erume") or ""
        if not app:
            return [("場所", "見つかりません")]
        cfg = self.files.get(Path(app) / "config" / "config.json", _json)
        if not isinstance(cfg, dict):
            return [("設定ファイル", "config/config.json が無い")]
        sch = cfg.get("schedule") or {}
        rows = []
        for r in sch.get("runs") or []:
            if isinstance(r, dict):
                word = {"morning": "朝の予想", "result": "結果"}.get(str(r.get("kind")), str(r.get("kind")))
                rows.append((f"毎日の配信（{word}）", f"{r.get('time', '')} {_fmt_val(bool(r.get('enabled', True)))}"))
        mode = {"register": "確認・承認のうえ配信登録", "draft": "下書き保存まで", "check": "確認だけ"}
        rows += [("進め方", mode.get(str(sch.get("mode", "register")), str(sch.get("mode")))),
                 ("画像", "仲良し君の出力から作る" if sch.get("source", "predictor") == "predictor" else "input/images を使う"),
                 ("仲良し君の出力を待つ", f"{sch.get('waitMin', 30)} 分"),
                 ("ブラウザを隠す", _fmt_val(bool(sch.get("headless", False))))]
        return rows

    # ------------------------------------------------------------ まとめて
    def poll(self) -> dict[str, AppState]:
        res: dict[str, AppState] = {}
        for key, fn in (("extractor", self.extractor), ("nakayoshi", self.nakayoshi), ("erume", self.erume)):
            try:
                res[key] = fn()
            except Exception as e:  # noqa: BLE001  見守りで本体を止めない
                res[key] = AppState(key, state="panic", message=_clean(f"読めませんでした: {type(e).__name__}: {e}"))
        sets = self.settings()
        for k, v in res.items():
            v.settings = sets.get(k, [])
        return res


def _near_end(st: AppState) -> bool:
    """「もうすぐ終わる」（走る）: 8 割を超えた、か、半分を過ぎて残りが 30 秒を切った。"""
    return st.pct is not None and (st.pct >= 80 or (st.pct >= 50 and st.eta is not None and st.eta < 30))


def _result_word(r: Any) -> str:
    return {"ok": "成功", "warn": "注意つきで成功", "error": "エラー", "stopped": "中断"}.get(str(r), str(r))


def _code_title(code: Any) -> str:
    try:
        from stoppred.errorcodes import lookup
        c = lookup(code)
        return c.title if c else "不明"
    except Exception:  # noqa: BLE001
        return "不明"


_E_START = re.compile(r"毎日の配信: .*開始")
_E_STEP = re.compile(r"^\[(\d+)\]\s*(.+)$")
_PY_ERR = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception)):\s*(.*)$")
_E_END = re.compile(r"毎日の配信: 終了.*終了コード\s*(-?\d+)")


def parse_erume_log(text: str) -> dict[str, Any]:
    """erume の logs/daily/<日付>_<種類>.log の終わりから、最後の1回分の様子を読む。"""
    info: dict[str, Any] = {"running": False, "step": 0, "step_title": "", "code": None, "error": ""}
    seen = False
    in_tb = ""
    for line in text.splitlines():
        s = line.strip()
        if _E_START.search(s):
            info.update(running=True, step=0, step_title="", code=None, error="")
            seen = True
            continue
        m = _E_STEP.match(s)
        if m and seen:
            info["step"], info["step_title"] = int(m.group(1)), _clean(m.group(2), 40)
            continue
        m = _E_END.search(s)
        if m:
            info.update(running=False, code=int(m.group(1)))
            seen = True
            continue
        if s.startswith("💤") and seen:                # 休場日（daily.mjs はこのとき「終了」の行を書かない）
            info.update(running=False, code=3)
            continue
        m = _PY_ERR.match(s)
        if m and seen and in_tb:                       # Python のエラーの全文は最後の1行だけにまとめる
            info["error"] = _clean(f"{in_tb}（{m.group(1)}: {m.group(2)}）", 70)
            in_tb = ""
            continue
        if s.startswith(("✗", "✖")) and seen:
            head = s.lstrip("✗✖ ")
            in_tb = head.split(": Traceback")[0] if "Traceback" in head else ""
            info["error"] = _clean(in_tb or head, 50)
            if "営業日を判定できません" in s:            # 判定の失敗も「終了」の行を書かずに終わる（終了コード 1）
                info.update(running=False, code=1)
    return info if seen else {}


# ---------------------------------------------------------------------------
# デモ（模擬データ）。テストや見た目の確認に使う。ほかのアプリが無くても全部の状態が順に出る
# ---------------------------------------------------------------------------
DEMO_LOOP = 96.0   # 秒


def demo_states(t: float) -> dict[str, AppState]:
    """t 秒目の3つの様子（DEMO_LOOP 秒で一回り）。抽出ロイド君が集める → 仲良し君が予想 → erume が配信、の順。"""
    t %= DEMO_LOOP
    ex, nk, er = AppState("extractor"), AppState("nakayoshi"), AppState("erume")
    # 抽出ロイド君: 0〜40 秒で集める（18〜24 秒にリトライであわてる）→ 40〜46 秒 終わった → 待機
    if t < 40:
        total = 120
        done = int(total * t / 40)
        ex.done, ex.total, ex.pct = done, total, done * 100.0 / total
        ex.eta, ex.elapsed = int(40 - t), int(t)
        ex.step = f"銘柄 {1300 + done * 7}"
        ex.state = "run" if ex.pct >= 80 else "work"
        ex.message = f"一括抽出：{ex.step}"
        if 18 <= t < 24:
            ex.state, ex.message = "panic", "通信エラー。5秒後にもう一度取りに行きます（デモ）"
    elif t < 46:
        ex.state, ex.pct, ex.message = "done", 100.0, "取得が終わりました（デモ）"
    else:
        ex.state, ex.message = "idle", "待機中（次の取得を待っています）"
    # 仲良し君: 40 秒まで待機 → 40〜70 秒 5手順で予想 → 70〜76 終わった → 待機
    steps = ["取り込み", "分析", "予想", "予想タイプ", "画像"]
    if t < 40:
        nk.state, nk.message = "idle", "見張っています（自動読み込み）"
    elif t < 70:
        i = min(4, int((t - 40) / 6))
        nk.done, nk.total, nk.pct = i, 5, i * 20.0
        nk.elapsed, nk.eta = int(t - 40), int(70 - t)
        nk.step = steps[i]
        nk.state = "run" if i >= 4 else "work"
        nk.message = f"朝の処理：{nk.step}"
    elif t < 76:
        nk.state, nk.pct, nk.message = "done", 100.0, "予想を置きました（_DONE。デモ）"
    else:
        nk.state, nk.message = "idle", "見張っています（自動読み込み）"
    # erume: 70 秒まで眠る（止まっている）→ 70〜88 秒 配信 → 88〜96 エラー
    if t < 70:
        er.state, er.message = "off", "erume は配信の時刻まで休んでいます"
    elif t < 88:
        i = 1 + min(2, int((t - 70) / 6))
        er.done, er.total, er.pct = i, 3, min(99.0, i * 33.3)
        er.elapsed, er.eta = int(t - 70), int(88 - t)
        er.step = ["", "画像の取り込み", "配信計画", "一斉配信（確認のみ）"][i]
        er.state = "run" if i >= 3 else "work"
        er.message = f"結果の配信：{er.step}"
    else:
        er.state, er.error = "error", "LINE の画面が変わっていて止まりました（デモ。終了コード 6）"
    demo_set = {"extractor": [("自動トリガー", "オン"), ("トリガーの時刻", "05:30、17:30"), ("T_N_E に置く", "オン")],
                "nakayoshi": [("どこまで自動", "2 予想まで"), ("ファイルが入ったら予想", "オン"), ("予想する銘柄数", "上昇 5・下落 5")],
                "erume": [("毎日の配信（結果）", "22:00 オン"), ("進め方", "確認だけ")]}
    for s in (ex, nk, er):
        s.settings = demo_set[s.key] + [("（デモ）", "模擬データで動いています")]
        s.where = "デモ（模擬データ）"
    return {"extractor": ex, "nakayoshi": nk, "erume": er}


def cli(args: Any, root: Path) -> int:
    """python -m stoppred appmonitor [--demo] [--json] [--once]。--json か --once は1回だけ読んで出す（画面を開かない）。"""
    cfg = load_config(root)
    if getattr(args, "json", False) or getattr(args, "once", False):
        res = demo_states(float(getattr(args, "demo_t", 30) or 30)) if args.demo else Watcher(root, cfg).poll()
        if args.json:
            print(json.dumps({k: v.to_dict() for k, v in res.items()}, ensure_ascii=False, indent=1))
        else:
            for v in res.values():
                print(f"■ {v.title}（{ROLE[v.key]}）: {v.label}  {progress_text(v)}")
                for s in (v.message, v.error and "✗ " + v.error, *v.detail):
                    if s:
                        print(f"   {s}")
        return 0
    if not cfg["enabled"] and not args.demo:
        print("見守りモニターは使わない設定です（config/control.toml の [appmonitor] enabled = false）。", flush=True)
        return 0
    from stoppred.gui.monitor_window import run_standalone
    return run_standalone(root, demo=bool(args.demo))


__all__ = ["APPS", "AppState", "DEFAULTS", "STATE_LABEL", "TITLE", "Watcher", "demo_states", "eta_text", "load_config",
           "parse_erume_log", "progress_text", "save_config"]
