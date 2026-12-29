"""メイン画面そのもの（tkinter）。中身を集めるのは state.py、ここは並べて描くだけ。

  上:   日付（◀ ▶ 今日）・パターン
  左:   日付の一覧（入力がそろったか・予想 _DONE・答え合わせ _JUDGED の印）
  右上: 状態のカード4枚（入力データ・予想・答え合わせ・自動実行）
  その下: データの集まり具合（レベル 0〜5・今予想したときの信用度 %。core/readiness.py）
  右中: 操作ボタン（朝・夜・保守）。押すと `python -m stoppred …` を別プロセスで流す
  右下: タブ（提供スペースの見本・足りないデータ・予想の一覧・実行ログ・run.log・入力ファイル・画像・自動実行の記録・エラーコード）
        操作ボタンとの間の仕切りで高さを自由に変え、タブは別の窓に切り離せる（gui/dock.py）
  左下: ファイルを落として入力フォルダに入れる受け口（gui/dropzone.py → core/intake.py）

ボタン・項目・タブ・列にカーソルを合わせると説明が出る（文は state.HELP）。
ボタンで流したコマンドの出力は「実行ログ」タブと out/gui.log に残る。
"""
from __future__ import annotations

import math
import os
import platform
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from stoppred import __version__
from stoppred import control as C
from stoppred import links as L
from stoppred.gui import state as S
from stoppred.gui import stats as T
from stoppred.monitor import Monitor

NAVY = "#203864"
RED = "#FF0000"
BLUE = "#0000FF"
GRID = "#8C8C8C"
OK_FG = "#137333"
WARN_FG = "#B06000"
NG_FG = "#C5221F"
DIM_FG = "#6B6B6B"
LINK_FG = {"session": "#8FE39B", "ready": "#C9D2E0", "off": "#8C97AA", "missing": "#FFA8A0"}   # 紺の帯の上の色
MARK_FG = {"◎": "#C00000", "☆": "#C07000", "〇": "#00873C", "×": "#7F7F7F", "－": "#7F7F7F"}
UP_BG = "#FDEDED"
DOWN_BG = "#EAF0FB"

UI_FONTS = ["Yu Gothic UI", "Meiryo UI", "Meiryo", "Hiragino Sans", "Hiragino Kaku Gothic ProN",
            "Noto Sans CJK JP", "Noto Sans JP", "IPAPGothic", "IPAGothic", "TakaoPGothic"]
MONO_FONTS = ["BIZ UDGothic", "MS Gothic", "Osaka", "Noto Sans Mono CJK JP", "IPAGothic", "Menlo",
              "Consolas", "DejaVu Sans Mono"]

# 提供スペースの見本の列は config/control.toml の [image]（「設定」→「画像の列」）。stoppred/control.py の image_spec
FOOTNOTE = ["＊〇は予想が的中した場合を指します。◎は大引けの時点でストップ高、ストップ安になっていた銘柄に適用されます"
            "（場中に制限が解除されていても◎）。",
            "☆は場中に一時的にストップ高、ストップ安になり、制限が解除されたまま引けた銘柄です。"]

LIST_COLS = [("direction", "方向", 46, "center"), ("rank", "順位", 40, "e"), ("code", "コード", 56, "center"),
             ("name", "銘柄名", 170, "w"), ("base", "基準値段", 76, "e"), ("stop", "ストップ値段", 86, "e"),
             ("pts", "PTS値段", 76, "e"), ("pts_value", "PTS代金", 88, "e"), ("r", "r", 56, "e"),
             ("conditions", "条件", 56, "center"), ("confidence", "確度・予想信頼度", 96, "center"),
             ("hit_rate", "到達率見積り", 86, "e"), ("mark", "結果", 40, "center"), ("return", "騰落率", 70, "e"),
             ("pnl_100", "100株損益", 80, "e"), ("material", "材料", 170, "w"), ("sector", "業種", 90, "w"),
             ("reason", "理由文", 420, "w")]
JUDGE_ONLY = {"mark", "return", "pnl_100"}

PERMISSION_HINTS = ("WinError 5", "WinError 32", "PermissionError", "アクセスが拒否されました",
                    "別のプロセスが使用中")


def _pick(root: tk.Misc, names: list[str], fallback: str) -> str:
    fams = set(tkfont.families(root))
    for n in names:
        if n in fams:
            return n
    return fallback


def open_path(p: Path) -> None:
    """ファイル・フォルダを OS の既定のアプリで開く。"""
    if sys.platform.startswith("win"):
        os.startfile(str(p))                             # type: ignore[attr-defined]  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


# ---------------------------------------------------------------------------
# コマンドを別プロセスで流す
# ---------------------------------------------------------------------------
class Runner:
    """Step の並びを順に `python -m stoppred …` で流し、出力を1行ずつ queue に入れる。"""

    def __init__(self, root: Path):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.cancelled = False

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, title: str, steps: list[S.Step]) -> None:
        self.cancelled = False
        self.thread = threading.Thread(target=self._work, args=(title, steps), daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.cancelled = True
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    def _work(self, title: str, steps: list[S.Step]) -> None:
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        kw: dict[str, Any] = {}
        if sys.platform.startswith("win"):
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # 黒い画面を出さない
        codes: list[tuple[str, int]] = []
        for st in steps:
            if self.cancelled:
                break
            self.q.put(("step", st))
            hint = False
            try:
                self.proc = subprocess.Popen(S.command_line(st), cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
                assert self.proc.stdout is not None
                for raw in self.proc.stdout:
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    hint = hint or any(h in line for h in PERMISSION_HINTS)
                    self.q.put(("line", line))
                code = self.proc.wait()
            except OSError as e:
                self.q.put(("line", f"✗ 起動できなかった: {e}"))
                code = 127
            if self.cancelled and code != 0:
                code = -1
            if hint:
                self.q.put(("line", "⚠ ファイルが他のアプリ（Excel・メモ帳など）で開かれていると、書き換えられずに"
                                    "「アクセスが拒否されました」になります。そのファイルを閉じてからもう一度押してください。"))
            codes.append((st.label, code))
            self.q.put(("step_done", st, code))
            if st.ok_codes and code not in st.ok_codes and code != -1 and st is not steps[-1]:
                rest = steps[steps.index(st) + 1:]
                self.q.put(("line", f"⏹ 「{st.label}」が終了コード {code} だったので、ここで止めました"
                                    f"（流さなかった工程: {'・'.join(r.label for r in rest)}）"))
                break
        self.proc = None
        self.q.put(("job_done", title, codes, self.cancelled))


# ---------------------------------------------------------------------------
# 画面
# ---------------------------------------------------------------------------
class Tooltip:
    """カーソルを合わせて少し待つと出る説明。text は文字か、イベントを受けて文字を返す関数（タブ・列見出し用）。

    recursive=True なら中の部品にも付ける（カードのように部品が重なっていても、外に出るまで消えない）。
    先に説明を付けた部品（ボタンなど）はそのまま残す。
    """
    owned: set[str] = set()
    active: "Tooltip | None" = None
    zoom = 1.0                                           # 表示倍率（折り返しの幅に掛ける）

    def __init__(self, widget: tk.Misc, text: str | Callable[[Any], str], *, wrap: int = 420, delay: int = 450,
                 recursive: bool = False):
        self.w = widget
        self.text = text
        self.wrap = wrap
        self.delay = delay
        self.tip: tk.Toplevel | None = None
        self.after_id: str | None = None
        self.watch_id: str | None = None
        self.shown_at = 0.0
        self.quiet = False                               # クリック後は、一度外に出るまで出さない
        self.cur = ""
        for t in self._targets(widget, recursive):
            t.bind("<Enter>", self._motion, add="+")
            t.bind("<Motion>", self._motion, add="+")
            t.bind("<Leave>", self._leave, add="+")
            t.bind("<ButtonPress>", self._quiet, add="+")
            t.bind("<MouseWheel>", self._quiet, add="+")
            Tooltip.owned.add(str(t))

    @staticmethod
    def _targets(w: tk.Misc, recursive: bool) -> list[tk.Misc]:
        out = [w]
        if recursive:
            for c in w.winfo_children():
                if str(c) in Tooltip.owned:
                    continue
                out += Tooltip._targets(c, True)
        return out

    def _text_at(self, e: Any) -> str:
        try:
            t = self.text(e) if callable(self.text) else self.text
        except tk.TclError:
            t = ""
        return t or ""

    def _quiet(self, _e: Any = None) -> None:
        # クリックでブラウザなど別の窓が開いても、その上に説明が出てこないようにする
        self.hide()
        self.quiet = True

    def _motion(self, e: Any) -> None:
        t = self._text_at(e)
        if t != self.cur:
            self.hide()
            self.cur = t
        if not t or self.quiet or self.tip is not None or self.after_id is not None:
            return
        self.after_id = self.w.after(self.delay, self.show)

    def _leave(self, _e: Any) -> None:
        self.w.after(20, self._check_leave)

    def _inside(self) -> bool:
        """カーソルがこの部品（か中の部品）の上にあるか。他のアプリの窓に隠れていれば False。"""
        try:
            if not self.w.winfo_viewable():
                return False
            top = self.w.winfo_toplevel()
            if top.wm_state() in ("iconic", "withdrawn"):
                return False
            x, y = self.w.winfo_pointerxy()
            c = self.w.winfo_containing(x, y)
        except (tk.TclError, KeyError):
            return False
        if c is None:
            return False
        name, base = str(c), str(self.w)
        if self.tip is not None and (name == str(self.tip) or name.startswith(str(self.tip) + ".")):
            return False
        return name == base or name.startswith(base + ".")

    def _check_leave(self) -> None:
        if self._inside():
            return                                       # 中の部品に移っただけ
        self.hide()
        self.cur = ""
        self.quiet = False

    def _focused(self) -> bool:
        try:
            return self.w.focus_displayof() is not None
        except (tk.TclError, KeyError):
            return False

    MAX_SHOW = 15.0                                      # 秒。これより長くは出さない

    def _can_show(self) -> bool:
        """この画面が前に出ていて（別のアプリを使っていない）、カーソルが部品の上にあるときだけ出す。"""
        return self._focused() and self._inside()

    def _watch(self) -> None:
        """出ている間は見張り、カーソルが外れた・別のアプリに切り替えた・最小化した・長く出たら消す。"""
        self.watch_id = None
        if self.tip is None:
            return
        try:
            ok = self._can_show() and time.monotonic() - self.shown_at < self.MAX_SHOW
        except Exception:                                # 見張りが止まって残り続けることがないように
            ok = False
        if not ok:
            leave = not self._inside()
            self.hide()
            if leave:
                self.cur = ""
                self.quiet = False
            else:
                self.quiet = True                        # 外に出るまで出し直さない
            return
        self.watch_id = self.w.after(150, self._watch)

    def show(self) -> None:
        self.after_id = None
        if not self.cur or self.quiet or self.tip is not None or not self._can_show():
            return
        try:
            x, y = self.w.winfo_pointerxy()
        except tk.TclError:
            return
        if Tooltip.active is not None and Tooltip.active is not self:
            Tooltip.active.hide()                        # 同時に出すのは一つだけ
        top = self.w.winfo_toplevel()
        tw = tk.Toplevel(top)
        tw.wm_overrideredirect(True)
        # 常に最前面（-topmost）にはしない。持ち主の窓の上にだけ出し、他のアプリの上には重ねない
        try:
            tw.wm_transient(top)
        except tk.TclError:
            pass
        lb = tk.Label(tw, text=self.cur, justify="left", background="#FFFDE7", foreground="#202124",
                      relief="solid", borderwidth=1, wraplength=int(self.wrap * Tooltip.zoom), padx=8, pady=5,
                      font=getattr(Tooltip, "font", None) or "TkDefaultFont")
        lb.pack()
        lb.bind("<Enter>", self._quiet)                  # 説明の上にカーソルが来たら消す
        tw.update_idletasks()
        w, h = tw.winfo_reqwidth(), tw.winfo_reqheight()
        sw, sh = tw.winfo_screenwidth(), tw.winfo_screenheight()
        nx = min(x + 14, sw - w - 4)
        ny = y + 20 if y + 20 + h < sh - 4 else max(0, y - h - 8)
        tw.wm_geometry(f"+{max(0, nx)}+{ny}")
        self.tip = tw
        Tooltip.active = self
        self.shown_at = time.monotonic()
        self.watch_id = self.w.after(150, self._watch)

    def hide(self) -> None:
        for attr in ("after_id", "watch_id"):
            aid = getattr(self, attr)
            if aid is not None:
                try:
                    self.w.after_cancel(aid)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        if self.tip is not None:
            try:
                self.tip.destroy()
            except tk.TclError:
                pass
            self.tip = None
        if Tooltip.active is self:
            Tooltip.active = None

    @classmethod
    def hide_all(cls, _e: Any = None) -> None:
        t = cls.active
        if t is not None:
            t.hide()
            t.cur = ""


def wrap_to_width(frame: tk.Misc, label: tk.Label, pad: int, low: int) -> None:
    """枠の幅に合わせて文字の折り返し幅を変える。狭くなったらすぐ、広くなったら 8 以上変わったときだけ。
    折り返し幅を変えると枠の幅が 1 だけ動くことがあり、毎回合わせると行き来が終わらず画面が固まる（KI-65）。"""
    def fit(e: tk.Event) -> None:
        now, new = int(str(label.cget("wraplength"))), max(low, e.width - pad)
        if not now or new < now or new >= now + 8:
            label.configure(wraplength=new)
    frame.bind("<Configure>", fit)


class Card:
    """状態のカード（見出し・大きい一行・説明）。"""

    def __init__(self, parent: tk.Misc, title: str, fonts: dict[str, Any]):
        self.frame = tk.Frame(parent, bg="white", highlightbackground="#C9CED6", highlightthickness=1,
                              padx=10, pady=6)
        tk.Label(self.frame, text=title, bg="white", fg=DIM_FG, font=fonts["small"], anchor="w").pack(fill="x")
        self.main = tk.Label(self.frame, text="", bg="white", font=fonts["card"], anchor="w", justify="left")
        self.main.pack(fill="x")
        self.detail = tk.Label(self.frame, text="", bg="white", fg="#333333", font=fonts["small"], anchor="nw",
                               justify="left")
        self.detail.pack(fill="both", expand=True)
        wrap_to_width(self.frame, self.detail, 24, 120)

    def set(self, main: str, color: str, detail: str) -> None:
        self.main.configure(text=main, fg=color)
        self.detail.configure(text=detail)


class App:
    def __init__(self, root_dir: Path, start_date: str | None = None):
        self.root_dir = root_dir
        self.tk = tk.Tk()
        self.tk.title(f"仲良し君 {__version__} メイン画面 — {root_dir}")
        self._icon()
        self.scale = max(1.0, self.tk.winfo_fpixels("1i") / 96.0)
        sw, sh = self.tk.winfo_screenwidth(), self.tk.winfo_screenheight()
        w, h = min(int(1360 * self.scale), sw - 40), min(int(860 * self.scale), sh - 80)
        self.tk.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.tk.minsize(min(int(980 * self.scale), sw - 40), min(int(560 * self.scale), sh - 80))
        self.cfg = S.gui_config(root_dir)
        if self.cfg.get("remember_layout", True):          # 前に閉じたときの大きさ・位置（画面に収まるように直す）
            from stoppred.gui.dock import fit_geometry
            g = fit_geometry(self.tk, str(self.cfg.get("window_geometry", "")), 640, 420)
            if g:
                self.tk.geometry(g)
            if self.cfg.get("window_zoomed") and sys.platform.startswith("win"):
                try:
                    self.tk.state("zoomed")
                except tk.TclError:
                    pass
        self._fonts()
        self._style()
        from stoppred.gui.zoom import Zoom, clamp
        self.zoom_var = tk.StringVar(value="100%")
        self.zoom = Zoom(self.tk, self.fonts, on_change=self._zoom_changed,
                         save=lambda p: T.save_local(self.root_dir, zoom=p))
        # 別のアプリに切り替えた・最小化したら説明を消す（中の部品のイベントは無視）
        for ev in ("<FocusOut>", "<Unmap>"):
            self.tk.bind(ev, lambda e: Tooltip.hide_all() if e.widget is self.tk else None, add="+")

        self.cal = S.load_calendar(root_dir)
        self.strats = S.strategies(root_dir)
        self.runner = Runner(root_dir)
        self.ctl = S.control_config(root_dir)
        self.day = self._parse(start_date) or self._target()
        self.monitor = Monitor(root_dir, "gui", enabled=bool(self.ctl["monitor"].get("enabled", True)),
                               events_max_kb=int(self.ctl["monitor"].get("events_max_kb", 1024)))
        self.job_step = 0
        from stoppred.imaging import SPLITS
        self.split_names = SPLITS                        # 画像の出し方（both / separate / up / down → 表示名）
        self.split_var = tk.StringVar(value=SPLITS.get(self.ctl["image"].get("split", "both"), SPLITS["both"]))
        # 実行のしかた（メニュー「設定 → 実行のしかた」で変える。メイン画面には出さない）
        self.allow_var = tk.BooleanVar(value=bool(self.cfg.get("allow_missing", True)))
        self.dry_var = tk.BooleanVar(value=False)
        self.strict_var = tk.BooleanVar(value=False)
        self.force_var = tk.BooleanVar(value=False)
        self.wait_var = tk.StringVar(value="0")
        self.erume_mode_var = tk.StringVar(value=S.bulk_settings(self.cfg)["erume_mode"])
        self.erume_test_var = tk.BooleanVar(value=S.bulk_settings(self.cfg)["erume_test"])
        self.job_title = ""
        self.job_started: datetime | None = None
        self.job_kinds: set[str] = set()
        self.sig: dict[str, Any] = {}
        self.view: tuple[list[dict], bool] = ([], False)
        self.images: list[Path] = []
        self.photo: tk.PhotoImage | None = None
        self.sched_lines: list[str] | None = None
        self._tree_lock = False
        self.raw: S.RawState | None = None
        self.out: S.OutState | None = None
        self.ready_now = None                            # core.readiness.Readiness（表示中の日）
        self.ready_pending: tuple | None = None          # 数えている最中の入力フォルダ
        self.miss_rows: dict[str, Any] = {}
        self.miss_subs: dict[str, str] = {}
        self.level_shown: dict[str, Any] | None = None
        self.links_cfg = L.links_config(root_dir)        # 抽出ロイド君（in）・erume（out）とのつながり
        self.links_res: dict[str, L.LinkState] = {}
        self.links_sig: dict[str, Any] | None = None
        self.links_busy = False
        self.links_q: queue.Queue = queue.Queue()
        self.links_after: str | None = None
        self.links_detail = False

        self._menu()
        self._statusbar()                                # 先に下へ置く（窓が小さくても消えないように）
        # 右の縦スクロールバー: 窓が低い・倍率を上げたときだけ出て、画面の下まで見られる（gui/vscroll.py）
        from stoppred.gui.vscroll import VScroll
        self.scroller = VScroll(self.tk, need=self._need_height, enabled=bool(self.cfg.get("scrollbar", True)),
                                on_scroll=Tooltip.hide_all)
        self.scroller.outer.pack(fill="both", expand=True)
        self.ui = self.scroller.content                  # 見出し・ツールバー・本体はこの枠の上に置く
        self._header()
        self._toolbar()
        self._stats_bar()
        body = ttk.Panedwindow(self.ui, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.body = body
        self._apply_stats_visible()
        self._left(body)
        self._right(body)
        # 右の縦のボタンで「メイン画面」⇔「実行中ログ」を切り替える（gui/livelog.py）
        from stoppred.gui.livelog import LiveLog
        self.live = LiveLog(self.ui, body=body, root_dir=root_dir, fonts=self.fonts, scale=self.scale, tip=self.tip,
                            show_button=bool(self.cfg.get("live_button", True)))
        self.live.on_switch = self.scroller.refresh
        from stoppred.version_info import newer_lines
        new = newer_lines(root_dir)                    # 入れ替え忘れ（もっと新しい版が中か隣にある）。開いたときに1回だけ見る
        if new:
            self.tk.title(f"仲良し君 {__version__}【古い版です。新しい版が別のフォルダにあります】 — {root_dir}")
            self.live.add(f"⚠ {new[0]}")
            self.live.add(f"  → 対処: {new[1]}")

        self.zoom.set(clamp(self.cfg.get("zoom", 100)), save=False)   # 前に選んだ倍率（部品ができてから掛ける）
        for seq, d in (("<Control-plus>", 1), ("<Control-equal>", 1), ("<Control-KP_Add>", 1),
                       ("<Control-semicolon>", 1), ("<Control-minus>", -1), ("<Control-KP_Subtract>", -1)):
            self.tk.bind_all(seq, lambda _e, d=d: self.zoom.step(d) and "break")
        for seq in ("<Control-0>", "<Control-KP_0>", "<Control-KP_Insert>"):
            self.tk.bind_all(seq, lambda _e: self.zoom.reset() and "break")
        self.tk.bind_all("<F9>", lambda _e: self.live.toggle() or "break")

        self.tk.protocol("WM_DELETE_WINDOW", self.on_close)
        self.tk.after(50, lambda: self.refresh(force=True))
        self._layout_done = False
        self.tk.after(120, self._restore_layout)        # 窓が出てから（仕切りの位置は高さが決まってから戻す）
        self.tk.after(300, self.check_schedule)
        self.tk.after(100, self._poll_queue)
        self.tk.after(4000, self._tick)
        self.tk.after(800, self._links_tick)
        if self._appmon_cfg()["open_on_start"] and self._appmon_cfg()["enabled"]:
            self.tk.after(1500, self.open_appmonitor)
        self._clock()

    # ---- 見た目 ----------------------------------------------------------
    def _fonts(self) -> None:
        ui = _pick(self.tk, UI_FONTS, "TkDefaultFont")
        mono = _pick(self.tk, MONO_FONTS, "TkFixedFont")
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                tkfont.nametofont(name).configure(family=ui, size=10)
            except tk.TclError:
                pass
        self.ui_family = ui
        # 名前つきフォントにしておく（表示倍率を変えたとき、大きさを書き換えるだけで全部の部品に効く。zoom.py）
        from stoppred.gui.zoom import BASE_FONTS
        self.fonts = {
            k: tkfont.Font(self.tk, family=mono if k == "mono" else ui, size=pt, weight="bold" if bold else "normal")
            for k, (pt, bold) in BASE_FONTS.items()
        }
        Tooltip.font = self.fonts["base"]

    def tip(self, widget: tk.Misc, key: str | Callable[[Any], str], recursive: bool = False) -> tk.Misc:
        """カーソルを合わせたときの説明を付ける。key は state.HELP のキー（無ければその文字のまま）か関数。"""
        text = S.HELP.get(key, key) if isinstance(key, str) else key
        Tooltip(widget, text, wrap=int(440 * self.scale), recursive=recursive)
        return widget

    def _style(self) -> None:
        st = ttk.Style(self.tk)
        if sys.platform.startswith("linux") and "clam" in st.theme_names():
            st.theme_use("clam")
        self._rowheight(st)
        st.configure("Treeview.Heading", font=self.fonts["bold"])
        st.configure("Big.TButton", font=self.fonts["big"], padding=(10, 6))
        st.configure("Op.TButton", padding=(8, 4))
        st.configure("Stop.TButton", foreground=NG_FG, font=self.fonts["bold"])
        st.configure("Note.TLabel", foreground=DIM_FG, font=self.fonts["small"])
        st.configure("TNotebook.Tab", padding=(12, 4))

    def _rowheight(self, st: ttk.Style | None = None) -> None:
        """表の1行の高さを今の文字の大きさに合わせる（表示倍率を変えたときも呼ぶ）。"""
        f = self.fonts["base"]
        # 文字の大きさから見た高さとも比べる（拡大・縮小できないフォントしか無い Tk では linespace が変わらず、
        # 表示倍率を上げても行が詰まったままになるため。Tk 9.0 の一部の環境で起きた。KI-02）
        lh = max(f.metrics("linespace"), round(abs(int(f.cget("size"))) * 1.8))
        (st or ttk.Style(self.tk)).configure("Treeview", rowheight=lh + max(4, int(8 * lh / 18)))

    # ---- 表示倍率（−・100%・＋、Ctrl+＋ / Ctrl+− / Ctrl+0。stoppred/gui/zoom.py） ----------------
    def _zoom_changed(self, pct: int) -> None:
        self.zoom_var.set(f"{pct}%")
        self._rowheight()
        Tooltip.hide_all()
        Tooltip.zoom = pct / 100
        st = ttk.Style(self.tk)
        z = pct / 100
        st.configure("Big.TButton", padding=(int(10 * z), int(6 * z)))
        st.configure("Op.TButton", padding=(int(8 * z), int(4 * z)))
        st.configure("TNotebook.Tab", padding=(int(12 * z), int(4 * z)))
        prev, self._zoom_prev = getattr(self, "_zoom_prev", 100), pct
        body = getattr(self, "body", None)
        if body is not None and prev != pct:             # 左の「日付の一覧」の幅も倍率に合わせる（画面の半分まで）
            try:
                x = int(body.sashpos(0))
                if x > 20:
                    from stoppred.gui.zoom import col_factor
                    r = col_factor(pct) / col_factor(prev)
                    body.sashpos(0, min(int(x * r), max(200, body.winfo_width() // 2)))
            except (tk.TclError, ValueError):
                pass
        if hasattr(self, "zoom_minus"):
            from stoppred.gui.zoom import MAX, MIN
            self.zoom_minus.state(["disabled"] if pct <= MIN else ["!disabled"])
            self.zoom_plus.state(["disabled"] if pct >= MAX else ["!disabled"])
        if hasattr(self, "scroller"):
            self.scroller.refresh()
            self.tk.after(80, self._fit_top)              # 倍率を上げて操作ボタンが仕切りの下に隠れたら仕切りを下げる

    def _zoom_box(self, parent: tk.Misc) -> None:
        """「−」「100%」「＋」。真ん中の % を押すと 100% に戻る。"""
        box = ttk.Frame(parent)
        self.zoom_plus = ttk.Button(box, text="＋", width=3, command=lambda: self.zoom.step(1))
        self.zoom_plus.pack(side="right")
        b = ttk.Button(box, textvariable=self.zoom_var, width=5, command=self.zoom.reset)
        b.pack(side="right", padx=1)
        self.zoom_minus = ttk.Button(box, text="−", width=3, command=lambda: self.zoom.step(-1))
        self.zoom_minus.pack(side="right")
        ttk.Label(box, text="表示").pack(side="right", padx=(0, 4))
        self.tip(self.zoom_minus, "zoom.minus")
        self.tip(self.zoom_plus, "zoom.plus")
        self.tip(b, "zoom.reset")
        box.pack(side="right", padx=(12, 0))
        self._zoom_changed(self.zoom.pct)

    # ---- 部品 ------------------------------------------------------------
    def _menu(self) -> None:
        m = tk.Menu(self.tk)
        f = tk.Menu(m, tearoff=False)
        f.add_command(label="この日の出力フォルダを開く", command=self.open_out)
        f.add_command(label="この日の入力フォルダを開く", command=self.open_raw)
        f.add_command(label="この日の予想を Excel で開く", command=self.open_xlsx)
        f.add_separator()
        f.add_command(label="仲良し君のフォルダを開く", command=lambda: self.open(self.root_dir))
        f.add_command(label="out フォルダを開く", command=lambda: self.open(self.root_dir / "out", mkdir=True))
        f.add_command(label="data/raw フォルダを開く",
                      command=lambda: self.open(self.root_dir / "data" / "raw", mkdir=True))
        f.add_command(label="config フォルダを開く（設定）", command=lambda: self.open(self.root_dir / "config"))
        f.add_separator()
        f.add_command(label="予想データのダウンロード（Excel / CSV）…", command=self.export_dialog)
        f.add_separator()
        f.add_command(label="閉じる", command=self.on_close)
        m.add_cascade(label="ファイル", menu=f)
        c = tk.Menu(m, tearoff=False)
        c.add_command(label="抽出ロイド君（探す・使う／使わない・足りない分の自動抽出）…",
                      command=lambda: self.open_settings("抽出ロイド君"))
        c.add_command(label="使うファイル（予想に使うファイル名とシート名）…", command=lambda: self.open_settings("使うファイル"))
        c.add_command(label="トリガー（ファイルが入った時・ボタン・時刻）…", command=lambda: self.open_settings("トリガー"))
        c.add_command(label="オプション機能（メイン画面のボタン・削除の決まり）…",
                      command=lambda: self.open_settings("オプション機能"))
        c.add_command(label="予想する銘柄数（上昇・下落 0〜10）…", command=lambda: self.open_settings("銘柄数"))
        c.add_command(label="画像の列…", command=lambda: self.open_settings("画像の列"))
        c.add_command(label="画像の文字と色…", command=lambda: self.open_settings("画像の文字と色"))
        c.add_command(label="ファクトチェック…", command=lambda: self.open_settings("ファクトチェック"))
        c.add_command(label="つながり（抽出ロイド君・erume の表示）…", command=lambda: self.open_settings("つながり"))
        c.add_command(label="一緒に起動（抽出ロイド君・仲良し君・erume）…", command=lambda: self.open_settings("一緒に起動"))
        c.add_command(label="erume の配信（時刻・予約のしかた・配信先のタグ）…",
                      command=lambda: self.open_settings("erume の配信"))
        c.add_separator()
        # 実行のしかた（前はメイン画面の操作の欄にあったチェック。起動のたびに触るものではないのでここへ）
        c.add_checkbutton(label="足りなくても代用して予想する（信用度が下がる）", variable=self.allow_var,
                          command=self._allow_changed)
        c.add_checkbutton(label="警告も停止扱い", variable=self.strict_var, command=self._strict_changed)
        c.add_checkbutton(label="試し実行（ファイルを書かない）", variable=self.dry_var)
        c.add_checkbutton(label="手で置いたフォルダも集め直す", variable=self.force_var)
        w = tk.Menu(c, tearoff=False)
        for n in ("0", "10", "30", "60", "120", "240"):
            w.add_radiobutton(label="待たない" if n == "0" else f"最大 {n} 分待つ", value=n, variable=self.wait_var)
        c.add_cascade(label="取得が終わっていなければ待つ", menu=w)
        em = tk.Menu(c, tearoff=False)
        for k, text in S.ERUME_MODES.items():
            em.add_radiobutton(label=text, value=k, variable=self.erume_mode_var, command=self._erume_mode_changed)
        em.add_separator()
        em.add_checkbutton(label="テスト用のタグに送る（本番の友だちには送らない）", variable=self.erume_test_var,
                           command=self._erume_mode_changed)
        c.add_cascade(label="erume での配信予約のしかた", menu=em)
        m.add_cascade(label="設定", menu=c)
        t = tk.Menu(m, tearoff=False)
        one = tk.Menu(t, tearoff=False)                  # 前はメイン画面にあった朝①②・夜③④のボタン
        one.add_command(label="① 予想用のデータを取り込む", command=lambda: self.run_job("collect"))
        one.add_command(label="② 予想する", command=lambda: self.run_job("predict"))
        one.add_command(label="朝の処理をまとめて（①→②）", command=lambda: self.run_job("morning"))
        one.add_separator()
        one.add_command(label="③ 答え合わせ用のデータを取り込む", command=lambda: self.run_job("collect_judge"))
        one.add_command(label="④ 答え合わせ", command=lambda: self.run_job("judge"))
        one.add_command(label="夜の処理をまとめて（③→④）", command=lambda: self.run_job("evening"))
        t.add_cascade(label="ひとつずつ流す（朝 ①② ・夜 ③④）", menu=one)
        self.opt_menu = tk.Menu(t, tearoff=False)        # オプション機能（_option_buttons が中身を作る）
        t.add_cascade(label="オプション機能（強制予想・分析の中断・削除・URL・画像・ファクトチェック）", menu=self.opt_menu)
        t.add_separator()
        t.add_command(label="セットアップ（自動実行の登録し直しなど）", command=lambda: self.run_job("setup"))
        t.add_command(label="自動実行を消す", command=lambda: self.run_job("unschedule"))
        t.add_command(label="自動実行の登録状況を確認", command=self.check_schedule)
        t.add_command(label="運用チェック（直近5営業日の流れ・つなぎ目を確かめる）", command=lambda: self.run_job("doctor"))
        t.add_separator()
        t.add_command(label="休場日カレンダー更新（足りない年を足す）", command=lambda: self.run_job("calendar"))
        t.add_command(label="休場日カレンダーを作り直す", command=lambda: self.run_job("calendar_refresh"))
        t.add_command(label="休場日カレンダーの確認（書き込まない）", command=lambda: self.run_job("calendar_check"))
        t.add_separator()
        t.add_command(label="入力の検査（check-layout）", command=lambda: self.run_job("check_layout"))
        t.add_command(label="バックテスト（直近20営業日）", command=lambda: self.run_job("backtest"))
        t.add_command(label="較正（到達率表の更新案）", command=lambda: self.run_job("calibrate"))
        t.add_separator()
        t.add_command(label="予想タイプを全部流す（今日の分）", command=lambda: self.run_job("types_run"))
        t.add_command(label="予想タイプを全部流し直す（長期も）", command=lambda: self.run_job("types_run_force"))
        t.add_command(label="予想タイプの答え合わせ", command=lambda: self.run_job("types_judge"))
        t.add_separator()
        t.add_command(label="新しい銘柄を探す（scout）", command=lambda: self.run_job("scout"))
        t.add_command(label="新しい銘柄の結果を開く（scout.csv）", command=self.open_scout)
        t.add_command(label="ローカルAIの設定…（使う人だけ。既定はオフ）", command=self.open_ai_settings)
        if sys.platform.startswith("win"):
            t.add_separator()
            t.add_command(label="デスクトップにメイン画面のショートカットを作る", command=self.make_shortcut)
        m.add_cascade(label="ツール", menu=t)
        v = tk.Menu(m, tearoff=False)
        self.show_stats_var = tk.BooleanVar(value=bool(self.cfg.get("show_stats", True)))
        v.add_checkbutton(label="期間別の成績を上に出す（1週間・1カ月・1年）", variable=self.show_stats_var,
                          command=self._stats_toggled)
        self.links_var = tk.BooleanVar(value=bool(self.links_cfg["enabled"]))
        v.add_checkbutton(label="抽出ロイド君・erume とのつながりを上に出す（in / out）", variable=self.links_var,
                          command=self._links_toggled)
        v.add_command(label="的中記号の設定（オリジナルの記号と式）…", command=self.open_marks)
        v.add_command(label="予想タイプの一覧（全タイプ・足りないデータ・集計・明細）…", command=self.open_types)
        # 3アプリの見守りモニター（gui/monitor_window.py）。[appmonitor] enabled = false なら押せない
        self.appmon = None
        self.appmon_lock = None
        am = self._appmon_cfg()
        v.add_command(label="3アプリの見守りモニター（抽出ロイド君・仲良し君・erume をロボットで見る）…",
                      command=self.open_appmonitor, state="normal" if am["enabled"] else "disabled")
        v.add_command(label="3アプリの見守りモニター（デモ・模擬データ）…", command=lambda: self.open_appmonitor(demo=True))
        self.appmon_start_var = tk.BooleanVar(value=bool(am["open_on_start"]))
        v.add_checkbutton(label="メイン画面を開いたら見守りモニターも開く", variable=self.appmon_start_var,
                          command=self._appmon_start_toggled)
        v.add_separator()
        # 下の欄（ログのモニター）と左下の受け口。切り替えると config/gui.local.toml に残る
        self.drop_var = tk.BooleanVar(value=bool(self.cfg.get("drop_enabled", True)))
        v.add_checkbutton(label="左下にファイルの受け口を出す（ドラッグ＆ドロップ）", variable=self.drop_var,
                          command=self._drop_toggled)
        self.drop_store_var = tk.BooleanVar(value=bool(self.cfg.get("drop_store", False)))
        v.add_checkbutton(label="落としたらすぐ SQLite にもしまう（切でも予想のときにしまう）",
                          variable=self.drop_store_var, command=self._drop_store_toggled)
        self.detach_var = tk.BooleanVar(value=bool(self.cfg.get("tab_detach", True)))
        v.add_checkbutton(label="下の欄のタブを別の窓に切り離せるようにする", variable=self.detach_var,
                          command=self._detach_toggled)
        self.remember_var = tk.BooleanVar(value=bool(self.cfg.get("remember_layout", True)))
        v.add_checkbutton(label="下の欄の高さ・切り離した窓・画面の大きさを次回も同じにする",
                          variable=self.remember_var, command=self._remember_toggled)
        v.add_command(label="下の欄を上いっぱいまで広げる／元に戻す", command=lambda: self.dock.toggle_wide())
        v.add_command(label="切り離した窓を全部メイン画面に戻す", command=lambda: self.dock.dock_all())
        v.add_command(label="エラーコードの一覧", command=lambda: self.show_code())
        v.add_separator()
        v.add_command(label="実行中ログ ⇔ メイン画面（切り替え）", accelerator="F9", command=lambda: self.live.toggle())
        self.live_btn_var = tk.BooleanVar(value=bool(self.cfg.get("live_button", True)))
        v.add_checkbutton(label="右に「実行中ログ」の切り替えボタンを出す", variable=self.live_btn_var,
                          command=self._live_button_toggled)
        self.scroll_var = tk.BooleanVar(value=bool(self.cfg.get("scrollbar", True)))
        v.add_checkbutton(label="画面に収まらないときは右にスクロールバーを出す", variable=self.scroll_var,
                          command=self._scrollbar_toggled)
        v.add_separator()
        v.add_command(label="拡大（＋10%）", accelerator="Ctrl+＋", command=lambda: self.zoom.step(1))
        v.add_command(label="縮小（−10%）", accelerator="Ctrl+−", command=lambda: self.zoom.step(-1))
        v.add_command(label="100% に戻す", accelerator="Ctrl+0", command=self.zoom.reset)
        v.add_separator()
        v.add_command(label="カレンダー（予想と結果の画像）をブラウザで開く", command=self.open_calendar)
        m.add_cascade(label="表示", menu=v)
        h = tk.Menu(m, tearoff=False)
        h.add_command(label="操作ガイド（はじめての方へ）", command=lambda: self.open(self.root_dir / "docs" / "guide" / "index.html"))
        h.add_command(label="取扱説明書（ブラウザ）", command=lambda: self.open(self.root_dir / "docs" / "manual" / "index.html"))
        h.add_command(label="README", command=lambda: self.open(self.root_dir / "README.md"))
        h.add_command(label="終了コードの意味", command=self.show_exit_codes)
        m.add_cascade(label="ヘルプ", menu=h)
        self.tk.configure(menu=m)

    def _header(self) -> None:
        hd = tk.Frame(self.ui, bg=NAVY, padx=14, pady=8)
        hd.pack(fill="x")
        tk.Label(hd, text="仲良し君", bg=NAVY, fg="white", font=self.fonts["title"]).pack(side="left")
        tk.Label(hd, text="　翌営業日のストップ高・ストップ安予想　メイン画面", bg=NAVY, fg="#DDE3EE",
                 font=self.fonts["sub"]).pack(side="left", pady=(4, 0))
        self.clock = tk.Label(hd, text="", bg=NAVY, fg="white", font=self.fonts["sub"])
        self.clock.pack(side="right")
        # つながり: 抽出ロイド君（in ← 受け取る）・erume（out → 渡す）。押すと今すぐ確かめて詳しく出す
        self.links_box = tk.Frame(hd, bg=NAVY)
        self.links_labels: dict[str, tk.Label] = {}
        for key in reversed(L.PEERS):
            lb = tk.Label(self.links_box, text="", bg=NAVY, fg=LINK_FG["ready"], font=self.fonts["sub"],
                          cursor="hand2", padx=6)
            lb.pack(side="right")
            lb.bind("<Button-1>", lambda _e: self.links_now(detail=True))
            self.tip(lb, lambda _e, k=key: self._links_tip(k))
            self.links_labels[key] = lb
        self._links_text()
        if self.links_cfg["enabled"]:
            self.links_box.pack(side="right", padx=(0, 18))

    def _toolbar(self) -> None:
        tb = ttk.Frame(self.ui, padding=(10, 8, 10, 6))
        tb.pack(fill="x")
        self.tip(ttk.Label(tb, text="日付", font=self.fonts["bold"]), "nav.date").pack(side="left")
        self.tip(ttk.Button(tb, text="◀", width=3, command=lambda: self.move(-1)), "nav.prev").pack(side="left", padx=(6, 0))
        self.date_var = tk.StringVar(value=self.day.isoformat())
        e = ttk.Entry(tb, textvariable=self.date_var, width=11, font=self.fonts["big"], justify="center")
        e.pack(side="left", padx=2)
        e.bind("<Return>", lambda _e: self.set_day_from_entry())
        e.bind("<FocusOut>", lambda _e: self.set_day_from_entry())
        self.tip(e, "nav.date")
        self.tip(ttk.Button(tb, text="▶", width=3, command=lambda: self.move(1)), "nav.next").pack(side="left")
        self.tip(ttk.Button(tb, text="今日", command=self.go_today), "nav.today").pack(side="left", padx=(6, 0))
        self.day_note = ttk.Label(tb, text="", font=self.fonts["bold"])
        self.day_note.pack(side="left", padx=10)
        self._zoom_box(tb)
        self.tip(ttk.Button(tb, text="表示を更新", command=lambda: self.refresh(force=True)), "nav.refresh").pack(side="right")
        names = [s.name for s in self.strats]
        self.strategy_var = tk.StringVar(value=names[0])
        cb = ttk.Combobox(tb, textvariable=self.strategy_var, values=names, state="readonly", width=16)
        cb.pack(side="right", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh(force=True))
        self.tip(cb, "nav.strategy")
        self.tip(ttk.Label(tb, text="予想パターン"), "nav.strategy").pack(side="right")

    def _left(self, body: ttk.Panedwindow) -> None:
        lf = ttk.Labelframe(body, text="日付の一覧", padding=4)
        body.add(lf, weight=0)
        self._lf = lf
        cols = ("date", "raw", "pred", "judge")
        tv = ttk.Treeview(lf, columns=cols, show="headings", selectmode="browse", height=20)
        for c, t, wdt in (("date", "日付", 120), ("raw", "入力", 44), ("pred", "予想", 44), ("judge", "答合せ", 52)):
            tv.heading(c, text=t)
            tv.column(c, width=int(wdt * self.scale), anchor="center", stretch=(c == "date"))
        tv.tag_configure("today", font=self.fonts["bold"])
        tv.tag_configure("ng", foreground=NG_FG)
        tv.tag_configure("warn", foreground=WARN_FG)
        sb = ttk.Scrollbar(lf, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        ttk.Label(lf, text="✓ 済み　⚠ 警告つき　✗ 止まった\n（数字は終了コード）　… フォルダだけ",
                  style="Note.TLabel", justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        lf.rowconfigure(0, weight=1)
        lf.columnconfigure(0, weight=1)
        self.drop = None
        if self.cfg.get("drop_enabled", True):          # 左下: ドラッグ＆ドロップでファイルを入れる（gui/dropzone.py）
            from stoppred.gui.dropzone import DropZone
            self.drop = DropZone(lf, self, fonts=self.fonts, scale=self.scale, on_done=self._dropped)
            self.drop.frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
            self.tip(self.drop.frame, "drop.zone", recursive=True)
        tv.bind("<<TreeviewSelect>>", self.on_tree_select)
        self.tip(tv, self._heading_tip(tv, {c: "list.dates" for c in cols}))
        self.tree = tv

    def _right(self, body: ttk.Panedwindow) -> None:
        rf = ttk.Frame(body)
        body.add(rf, weight=1)
        self._rf = rf
        cards = ttk.Frame(rf)
        cards.pack(fill="x", pady=(0, 6))
        self.card_raw = Card(cards, "入力データ（data/raw/日付/）", self.fonts)
        self.card_pred = Card(cards, "予想（out/日付/パターン/）", self.fonts)
        self.card_judge = Card(cards, "答え合わせ", self.fonts)
        self.card_auto = Card(cards, "毎日の自動実行", self.fonts)
        for i, c in enumerate((self.card_raw, self.card_pred, self.card_judge, self.card_auto)):
            c.frame.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            cards.columnconfigure(i, weight=1, uniform="card")
        for c, key in ((self.card_raw, "card.raw"), (self.card_pred, "card.pred"), (self.card_judge, "card.judge"),
                       (self.card_auto, "card.auto")):
            self.tip(c.frame, key, recursive=True)
        self._level_bar(rf)
        # 操作ボタンと下の欄（タブ）の間の仕切り。上下にドラッグして下の欄の高さを自由に変える（gui/dock.py）
        self.vpane = ttk.Panedwindow(rf, orient="vertical")
        self.vpane.pack(fill="both", expand=True)
        top, bottom = ttk.Frame(self.vpane), ttk.Frame(self.vpane)
        self.vpane.add(top, weight=0)
        self.vpane.add(bottom, weight=1)
        self._top = top
        self._ops(top)
        self._tabs(bottom)

    def _level_bar(self, parent: ttk.Frame) -> None:
        """データの集まり具合（レベル 0〜5 の目盛り・今予想したときの信用度・足りないものの要約）。"""
        bar = tk.Frame(parent, bg="white", highlightbackground="#C9CED6", highlightthickness=1, padx=10, pady=4)
        bar.pack(fill="x", pady=(0, 6))
        tk.Label(bar, text="データの集まり具合", bg="white", fg=DIM_FG, font=self.fonts["small"]).grid(
            row=0, column=0, sticky="w")
        seg_w, seg_h, gap = int(20 * self.scale), int(14 * self.scale), int(3 * self.scale)
        self.meter_geom = (seg_w, seg_h, gap)
        self.meter = tk.Canvas(bar, width=5 * seg_w + 4 * gap + 4, height=seg_h + 2, bg="white", highlightthickness=0)
        self.meter.grid(row=0, column=1, padx=(8, 10))
        self.lv_main = tk.Label(bar, text="", bg="white", font=self.fonts["card"])
        self.lv_main.grid(row=0, column=2, sticky="w")
        self.lv_conf = tk.Label(bar, text="", bg="white", font=self.fonts["card"])
        self.lv_conf.grid(row=0, column=3, sticky="w", padx=(16, 0))
        b = ttk.Button(bar, text="足りないデータを見る", command=self.show_missing)
        b.grid(row=0, column=5, sticky="e")
        self.tip(b, "miss.goto")
        self.lv_detail = tk.Label(bar, text="", bg="white", fg="#333333", font=self.fonts["small"], anchor="w",
                                  justify="left")
        self.lv_detail.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(2, 0))
        bar.columnconfigure(4, weight=1)
        wrap_to_width(bar, self.lv_detail, 30, 200)
        self.tip(bar, "card.level", recursive=True)
        self._draw_meter(0, DIM_FG)

    def _ops(self, parent: ttk.Frame) -> None:
        """操作の欄: 「予想を出す」「結果を出す」の2つの一括ボックスと、右に中止・抽出ロイド君で抽出。
        ひとつずつ流すボタン・保守・オプション機能はメニュー（ツール・設定・ファイル）に移した。"""
        self.ops_frame = ttk.Labelframe(parent, text="操作", padding=(8, 4))
        lf = self.ops_frame
        lf.pack(fill="x", pady=(0, 6))
        self.buttons: list[ttk.Button] = []
        self.opt_buttons: list[ttk.Button] = []

        bs = S.bulk_settings(self.cfg)
        self.bulk_kinds = S.predict_kinds(self.root_dir)
        names = dict(self.bulk_kinds)
        kind = bs["kind"] if bs["kind"] in names else self.bulk_kinds[0][0]
        self.bulk_kind_var = tk.StringVar(value=names.get(kind, kind))
        self.bulk_vars: dict[str, dict[str, tk.BooleanVar]] = {}
        self.bulk_checks: dict[str, dict[str, ttk.Checkbutton]] = {}
        self.bulk_split_var = tk.StringVar(value=self.split_names[bs["result_image"]])
        self.bulk_time_vars = {"predict": tk.StringVar(value=bs["predict_time"]),
                               "result": tk.StringVar(value=bs["result_time"])}
        self.bulk_btn: dict[str, ttk.Button] = {}
        self.bulk_note: dict[str, ttk.Label] = {}

        boxes = ttk.Frame(lf)
        boxes.grid(row=0, column=0, sticky="nsew")
        for col, (which, title) in enumerate((("predict", "予想を出す"), ("result", "結果を出す"))):
            box = ttk.Labelframe(boxes, text=title, padding=(8, 2))
            box.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0))
            boxes.columnconfigure(col, weight=1, uniform="bulk")
            self._bulk_box(box, which, bs[which])
        boxes.rowconfigure(0, weight=1)

        side = ttk.Frame(lf)
        side.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.stop_btn = ttk.Button(side, text="■ 中止", style="Stop.TButton", command=self.stop_job, state="disabled")
        self.stop_btn.pack(fill="x", pady=(6, 8))
        self.tip(self.stop_btn, "btn.stop")
        self.side_frame = side
        lf.columnconfigure(0, weight=1)
        self._option_buttons()
        self._bulk_sync()
        self._sync_button_trigger()

    def _bulk_box(self, box: ttk.Labelframe, which: str, chosen: set[str]) -> None:
        r = 0
        if which == "predict":
            top = ttk.Frame(box)
            top.grid(row=r, column=0, columnspan=2, sticky="ew", pady=(2, 2))
            ttk.Label(top, text="予想の種類", font=self.fonts["bold"]).pack(side="left")
            self.bulk_kind_cb = ttk.Combobox(top, textvariable=self.bulk_kind_var, state="readonly", width=34,
                                             values=[t for _k, t in self.bulk_kinds],
                                             postcommand=self._bulk_kinds_reload)   # 開くたびに一覧を見直す（軽い）
            self.bulk_kind_cb.pack(side="left", padx=(6, 0), fill="x", expand=True)
            self.bulk_kind_cb.bind("<<ComboboxSelected>>", lambda _e: self._bulk_changed())
            self.tip(self.bulk_kind_cb, "bulk.kind")
        else:
            self.bulk_kind_note = ttk.Label(box, text="", style="Note.TLabel")
            self.bulk_kind_note.grid(row=r, column=0, columnspan=2, sticky="w", pady=(2, 2))
            self.tip(self.bulk_kind_note, "bulk.kind_result")
        r += 1
        vars_: dict[str, tk.BooleanVar] = {}
        checks: dict[str, ttk.Checkbutton] = {}
        for key, text, _d in S.BULK_STEPS[which]:
            v = tk.BooleanVar(value=key in chosen)
            c = ttk.Checkbutton(box, text=text, variable=v, command=self._bulk_changed)
            c.grid(row=r, column=0, sticky="w", pady=1)
            self.tip(c, f"bulk.{which}.{key}")
            vars_[key], checks[key] = v, c
            extra = None
            if which == "result" and key == "image":
                extra = ttk.Combobox(box, textvariable=self.bulk_split_var, state="readonly", width=16,
                                     values=list(self.split_names.values()))
                extra.bind("<<ComboboxSelected>>", lambda _e: self._bulk_changed())
                self.tip(extra, "bulk.result_image")
            elif key == "erume":
                extra = ttk.Combobox(box, textvariable=self.bulk_time_vars[which], width=18,
                                     values=[*S.TIMING_CHOICES, "07:00" if which == "predict" else "22:00"])
                extra.bind("<<ComboboxSelected>>", lambda _e: self._bulk_changed())
                extra.bind("<FocusOut>", lambda _e: self._bulk_changed())
                self.tip(extra, "bulk.timing")
            if extra is not None:
                extra.grid(row=r, column=1, sticky="e", padx=(6, 0), pady=1)
            r += 1
        self.bulk_vars[which], self.bulk_checks[which] = vars_, checks
        note = ttk.Label(box, text="", style="Note.TLabel")
        note.grid(row=r, column=0, columnspan=2, sticky="w")
        self.bulk_note[which] = note
        r += 1
        b = ttk.Button(box, text=f"▶ {'予想を出す' if which == 'predict' else '結果を出す'}", style="Big.TButton",
                       command=lambda: self.run_bulk(which))
        b.grid(row=r, column=0, columnspan=2, sticky="ew", pady=(2, 4))
        self.tip(b, f"bulk.{which}")
        self.buttons.append(b)
        self.bulk_btn[which] = b
        box.columnconfigure(0, weight=1)

    def bulk_kind(self) -> str:
        label = self.bulk_kind_var.get()
        return next((k for k, t in self.bulk_kinds if t == label), self.bulk_kinds[0][0])

    def _bulk_sync(self) -> None:
        """予想の種類に合わせて、できない工程（予想タイプの画像・erume）を押せなくし、わけを出す。"""
        kind = self.bulk_kind()
        strats = S.bulk_strategies(self.root_dir, kind)
        tid = S.bulk_type_id(kind)
        self.bulk_kind_note.configure(text="予想の種類は左と同じ: " + ("・".join(strats) + (f"（予想タイプ {tid}）" if tid else "")))
        for which in ("predict", "result"):
            why = []
            for key in ("image", "erume"):
                ok, reason = S.bulk_can(self.root_dir, kind, key)
                self.bulk_checks[which][key].state(["!disabled"] if ok else ["disabled"])
                if not ok and reason not in why:
                    why.append(reason)
            self.bulk_note[which].configure(text="※ " + "／".join(why) if why else "")

    def _bulk_changed(self) -> None:
        """一括ボックスの選択を config/gui.local.toml に残す（次に開いたときも同じ）。"""
        self._bulk_sync()
        split = next((k for k, v in self.split_names.items() if v == self.bulk_split_var.get()), "both")
        T.save_local(self.root_dir, bulk_kind=self.bulk_kind(),
                     bulk_predict_steps=sorted(k for k, v in self.bulk_vars["predict"].items() if v.get()),
                     bulk_result_steps=sorted(k for k, v in self.bulk_vars["result"].items() if v.get()),
                     bulk_result_image=split, bulk_erume_mode=self.erume_mode_var.get(),
                     bulk_erume_test=bool(self.erume_test_var.get()),
                     bulk_predict_time=self.bulk_time_vars["predict"].get().strip(),
                     bulk_result_time=self.bulk_time_vars["result"].get().strip())

    def _bulk_kinds_reload(self) -> None:
        """予想パターン・予想タイプが増えた・オフにしたときに選択肢を作り直す（ファイル名と小さい toml を読むだけ）。"""
        kinds = S.predict_kinds(self.root_dir)
        if kinds == self.bulk_kinds:
            return
        cur = self.bulk_kind()
        self.bulk_kinds = kinds
        self.bulk_kind_cb.configure(values=[t for _k, t in kinds])
        names = dict(kinds)
        self.bulk_kind_var.set(names.get(cur, kinds[0][1]))
        self._bulk_sync()

    def run_bulk(self, which: str) -> None:
        """「予想を出す」「結果を出す」: チェックした工程を順に流す。失敗した工程があればそこで止める。"""
        if self.runner.running:
            messagebox.showinfo("仲良し君", "いま別の処理が動いています。終わってから押してください。", parent=self.tk)
            return
        self.set_day_from_entry()
        chosen = {k for k, v in self.bulk_vars[which].items() if v.get()}
        if not chosen:
            messagebox.showinfo("仲良し君", "流す工程に1つ以上チェックを入れてください。", parent=self.tk)
            return
        if which == "predict" and "run" in chosen and not self.ctl["trigger"].get("on_button", True):
            messagebox.showinfo("仲良し君", "「メイン画面のボタン」のトリガーが切になっています（「設定」→「トリガー」）。",
                                parent=self.tk)
            return
        d = self.day if which == "predict" else S.judge_date(self.cal, self.day)
        if "run" in chosen and not S.is_business_day(self.cal, d):
            if not messagebox.askyesno("仲良し君", f"{S.fmt_date(d)} は休場日です（終了コード3で止まります）。\n"
                                                 "それでも流しますか？", parent=self.tk):
                return
        split = next((k for k, v in self.split_names.items() if v == self.bulk_split_var.get()), "both")
        kind = self.bulk_kind()
        try:
            steps = S.build_bulk(which, self.day, kind, chosen, self.options(), root=self.root_dir, cal=self.cal,
                                 result_image=split, erume_mode=self.erume_mode_var.get(),
                                 timing=self.bulk_time_vars[which].get(), erume_test=bool(self.erume_test_var.get()))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("仲良し君", str(e), parent=self.tk)
            return
        if not steps:
            messagebox.showinfo("仲良し君", "この選び方では流す工程がありません（試し実行では画像と erume は流しません）。",
                                parent=self.tk)
            return
        title = S.BULK_TITLES[which]
        self._start_job(f"bulk_{which}", title, steps)
        self.job_kinds |= {"predict" if which == "predict" else "judge"} if "run" in chosen else set()
        if any(st.args[0] == "image" for st in steps):
            self.job_kinds.add("image")

    def _option_buttons(self) -> None:
        """オプション機能（config/control.toml の [options]）。メイン画面に残すのは「抽出ロイド君で抽出」だけで、
        ほかはメニュー「ツール → オプション機能」に並べる（設定を保存したときも呼ぶ）。"""
        for b in self.opt_buttons:
            if b in self.buttons:
                self.buttons.remove(b)
            b.destroy()
        self.opt_buttons = []
        on = self.ctl["options"]
        if on.get("extract_button", True):
            b = ttk.Button(self.side_frame, text="抽出ロイド君で抽出", style="Op.TButton",
                           command=lambda: self.run_job("extract"))
            b.pack(fill="x", pady=2)
            self.tip(b, "btn.extract")
            self.buttons.append(b)
            self.opt_buttons.append(b)
        m = getattr(self, "opt_menu", None)
        if m is None:
            return
        m.delete(0, "end")
        self.opt_menu_labels: list[str] = []
        for key, text, cmd in (("force_predict", "強制的に予想を出す", lambda: self.run_job("force_predict")),
                               ("stop_analysis", "分析の中断（自動読み込みの分析・予想も止める）", self.stop_analysis),
                               ("cleanup", "いらないデータの削除…", self.cleanup),
                               ("url_analyze", "取得できなかったURLの一括解析", lambda: self.run_job("url_analyze")),
                               ("url_extract", "取得できなかったURLの一括抽出", lambda: self.run_job("url_extract")),
                               ("image_export", "画像を書き出す（いまの設定の出し方で）", self.export_image),
                               ("factcheck", "結果配信のファクトチェック", lambda: self.run_job("factcheck"))):
            if on.get(key, True):
                m.add_command(label=text, command=cmd)
                self.opt_menu_labels.append(text)
        if not self.opt_menu_labels:
            m.add_command(label="（「設定」→「オプション機能」で出せます）", state="disabled")

    def split_key(self) -> str:
        names = {v: k for k, v in self.split_names.items()}
        return names.get(self.split_var.get(), "both")

    def _split_changed(self) -> None:
        """画像の出し方を変えたら保存し（次に開いたときも同じ）、見本を描き直す。"""
        C.save_control(self.root_dir, {"image": {"split": self.split_key()}})
        self.ctl = S.control_config(self.root_dir)
        self.draw_preview()

    def export_image(self) -> None:
        self.run_job(f"image_{self.split_key()}")

    def _erume_reload(self) -> None:
        """「設定」→「erume の配信」で変えた予約のしかた・時刻・テスト送信を、メイン画面の選択にも合わせる（gui.local.toml を読むだけ）。"""
        try:
            bs = S.bulk_settings(S.gui_config(self.root_dir))
        except Exception:  # noqa: BLE001
            return
        self.erume_mode_var.set(bs["erume_mode"])
        self.erume_test_var.set(bs["erume_test"])
        for which in ("predict", "result"):
            self.bulk_time_vars[which].set(bs[f"{which}_time"])

    def _erume_mode_changed(self) -> None:
        T.save_local(self.root_dir, bulk_erume_mode=self.erume_mode_var.get(), bulk_erume_test=bool(self.erume_test_var.get()))

    def _sync_button_trigger(self) -> None:
        """② メイン画面のボタンのトリガーが切なら、「予想を出す」を押せなくする（メニューの予想は run_job が止める）。"""
        allowed = bool(self.ctl["trigger"].get("on_button", True))
        b = getattr(self, "bulk_btn", {}).get("predict")
        if b is not None:
            b.state(["!disabled"] if allowed and not self.runner.running else ["disabled"])

    def _tabs(self, parent: ttk.Frame) -> None:
        from stoppred.gui.dock import TabDock
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True)
        self.nb = nb
        self.dock = TabDock(self.tk, nb, self.vpane, save=lambda **v: T.save_local(self.root_dir, **v),
                            detach=bool(self.cfg.get("tab_detach", True)),
                            remember=bool(self.cfg.get("remember_layout", True)))
        add = self.dock.add

        def tab_text(e: Any) -> str:
            k = self.dock.key_at(e.x, e.y)
            if not k:
                return ""
            tip = S.HELP.get(k, "")
            if self.dock.can_detach:
                tip += "\n（タブをつかんで外へ引き出す・ダブルクリックで別の窓に。右クリックでメニュー）"
            return tip
        self.tip(nb, tab_text)

        # 提供スペースの見本
        f = self._tab_frame(nb)
        add(f, "提供スペース", "tab.preview")
        self.preview_note = ttk.Label(f, text="", style="Note.TLabel")
        self.preview_note.pack(fill="x")
        sbar = ttk.Frame(f)
        sbar.pack(fill="x", pady=(2, 2))
        self.sel_btn = ttk.Button(sbar, text="選んだところを画像に", command=self.export_selection, state="disabled")
        self.sel_btn.pack(side="left")
        self.tip(self.sel_btn, "btn.sheet_select")
        self.tip(ttk.Button(sbar, text="手直しを全部元に戻す", command=self.sheet_reset), "btn.sheet_reset").pack(
            side="left", padx=(6, 0))
        self.sheet_note = ttk.Label(sbar, text="", style="Note.TLabel")
        self.sheet_note.pack(side="left", padx=(10, 0))
        self.sheet_sel: tuple[float, float, float, float] | None = None
        self.sheet_cells, self.sheet_heads = [], []
        self.sheet_edits: dict[str, Any] = {}
        cf = ttk.Frame(f)
        cf.pack(fill="both", expand=True)
        self.preview = tk.Canvas(cf, bg="#F4F5F7", highlightthickness=0)
        ys = ttk.Scrollbar(cf, orient="vertical", command=self.preview.yview)
        self.preview.configure(yscrollcommand=ys.set)
        self.preview.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.preview.bind("<Configure>", lambda _e: self.draw_preview())
        self.preview.bind("<ButtonPress-1>", self._sheet_press)
        self.preview.bind("<B1-Motion>", self._sheet_drag)
        self.preview.bind("<ButtonRelease-1>", self._sheet_release)
        self.preview.bind("<Double-Button-1>", self._sheet_edit_cell)
        self.preview.bind("<Button-3>", self._sheet_menu)
        self.preview.bind("<Button-2>", self._sheet_menu)          # macOS の右クリック
        self._wheel(self.preview)
        self.tab_preview = f

        # 足りないデータ（取得元つき）
        f = self._tab_frame(nb)
        add(f, "足りないデータ", "tab.missing")
        self._missing_tab(f)
        self.tab_missing = f

        # 予想の一覧
        f = self._tab_frame(nb)
        add(f, "予想の一覧", "tab.list")
        cols = [c[0] for c in LIST_COLS]
        tv = ttk.Treeview(f, columns=cols, show="headings")
        for key, title, wdt, anchor in LIST_COLS:
            tv.heading(key, text=title)
            tv.column(key, width=int(wdt * self.scale), anchor=anchor, stretch=False)
        tv.tag_configure("up", background=UP_BG)
        tv.tag_configure("down", background=DOWN_BG)
        tv.tag_configure("ref", foreground=DIM_FG)
        ys = ttk.Scrollbar(f, orient="vertical", command=tv.yview)
        xs = ttk.Scrollbar(f, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        self.list_note = ttk.Label(f, text="", style="Note.TLabel", justify="left")
        self.list_note.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        self.tip(tv, self._heading_tip(tv, {k: f"lcol.{k}" for k, *_ in LIST_COLS}))
        self.list = tv

        # 実行ログ
        f = self._tab_frame(nb)
        add(f, "実行ログ", "tab.log")
        self.log = self._text(f)
        self.tab_log = f

        # run.log
        f = self._tab_frame(nb)
        add(f, "run.log", "tab.runlog")
        self.runlog_note = ttk.Label(f, text="", style="Note.TLabel")
        self.runlog_note.pack(fill="x")
        self.runlog = self._text(f)

        # 入力ファイル
        f = self._tab_frame(nb)
        add(f, "入力ファイル", "tab.files")
        pw = ttk.Panedwindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        top = ttk.Frame(pw)
        self.collect_text = self._text(top, height=8)
        pw.add(top, weight=1)
        bot = ttk.Frame(pw)
        pw.add(bot, weight=2)
        tv = ttk.Treeview(bot, columns=("name", "size", "mtime"), show="headings")
        for c, t, wdt, a in (("name", "ファイル", 520, "w"), ("size", "大きさ", 90, "e"), ("mtime", "更新", 110, "center")):
            tv.heading(c, text=t)
            tv.column(c, width=int(wdt * self.scale), anchor=a, stretch=(c == "name"))
        ys = ttk.Scrollbar(bot, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=ys.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        ttk.Label(bot, text="ダブルクリックで開く。Excel で開いたままにすると collect などが書き換えられない"
                            "（アクセスが拒否されました）ので、見たら閉じてください。",
                  style="Note.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        bot.rowconfigure(0, weight=1)
        bot.columnconfigure(0, weight=1)
        tv.bind("<Double-1>", self.on_file_open)
        self.files = tv

        # 画像
        f = self._tab_frame(nb)
        add(f, "画像", "tab.images")
        self.tab_images = f
        self.img_note = ttk.Label(f, text="", style="Note.TLabel", justify="left")
        self.img_note.pack(fill="x")
        pw = ttk.Panedwindow(f, orient="horizontal")
        pw.pack(fill="both", expand=True)
        lb_frame = ttk.Frame(pw)
        self.img_list = tk.Listbox(lb_frame, activestyle="none", font=self.fonts["small"], exportselection=False)
        self.img_list.pack(fill="both", expand=True)
        self.img_list.bind("<<ListboxSelect>>", lambda _e: self.show_image())
        self.img_list.bind("<Double-1>", lambda _e: self.open_image())
        pw.add(lb_frame, weight=1)
        cf = ttk.Frame(pw)
        self.img_canvas = tk.Canvas(cf, bg="#F4F5F7", highlightthickness=0)
        ys = ttk.Scrollbar(cf, orient="vertical", command=self.img_canvas.yview)
        self.img_canvas.configure(yscrollcommand=ys.set)
        self.img_canvas.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.img_canvas.bind("<Configure>", lambda _e: self.show_image())
        self._wheel(self.img_canvas)
        pw.add(cf, weight=4)

        # 自動実行の記録
        f = self._tab_frame(nb)
        add(f, "自動実行の記録", "tab.auto")
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        self.tip(ttk.Button(bar, text="登録状況を確認", command=self.check_schedule),
                 "タスク スケジューラ（macOS・Linux は crontab）に、毎日の自動実行が登録されているか確かめる。").pack(side="left")
        self.tip(ttk.Button(bar, text="daily.log を開く",
                            command=lambda: self.open(self.root_dir / "out" / "daily.log")),
                 "自動実行の記録（out/daily.log）を開く。").pack(side="left", padx=4)
        self.tip(ttk.Button(bar, text="setup.log を開く",
                            command=lambda: self.open(self.root_dir / "out" / "setup.log")),
                 "セットアップの記録（out/setup.log）を開く。").pack(side="left")
        self.auto_text = self._text(f)

        # エラーコード（stoppred/errorcodes.py。終了コード・E01〜E21・入力の診断・起動の BAT）
        f = self._tab_frame(nb)
        add(f, "エラーコード", "tab.codes")
        self.tab_codes = f
        self._codes_tab(f)

    def _tab_frame(self, nb: ttk.Notebook) -> tk.Frame:
        """タブの中身の入れ物。別の窓に切り離せるように tk.Frame にする（ttk.Frame は `wm manage` できない）。"""
        bg = ttk.Style(self.tk).lookup("TFrame", "background") or None
        return tk.Frame(nb, padx=4, pady=4, **({"bg": bg} if bg else {}))

    def _codes_tab(self, f: tk.Frame) -> None:
        from stoppred import errorcodes as E
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Label(bar, text="さがす").pack(side="left")
        self.codes_q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.codes_q, width=28)
        e.pack(side="left", padx=(4, 10))
        self.tip(e, "コード（1・E02・D-encoding など）や言葉（休場日・文字化け など）で絞り込む。")
        ttk.Label(bar, text="種類").pack(side="left")
        self.codes_g = tk.StringVar(value="すべて")
        cb = ttk.Combobox(bar, textvariable=self.codes_g, values=["すべて", *E.GROUPS], state="readonly", width=16)
        cb.pack(side="left", padx=(4, 10))
        ttk.Label(bar, text="終了コードは日付の一覧・実行ログの数字、E は run.log の警告、D は入力の検査、B は BAT の画面に出る。",
                  style="Note.TLabel").pack(side="left")
        pw = ttk.Panedwindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        top = ttk.Frame(pw)
        pw.add(top, weight=3)
        cols = (("code", "コード", 90, "center"), ("group", "種類", 110, "w"), ("title", "意味", 300, "w"),
                ("todo", "対処", 560, "w"))
        tv = ttk.Treeview(top, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for c, t, w, a in cols:
            tv.heading(c, text=t)
            tv.column(c, width=int(w * self.scale), anchor=a, stretch=(c == "todo"))
        ys = ttk.Scrollbar(top, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=ys.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        top.rowconfigure(0, weight=1)
        top.columnconfigure(0, weight=1)
        bot = ttk.Frame(pw)
        pw.add(bot, weight=1)
        self.codes_detail = self._text(bot, height=6)
        self.codes_detail.configure(wrap="char")
        self.codes_tv = tv

        def fill(*_a) -> None:
            g = self.codes_g.get()
            tv.delete(*tv.get_children())
            hits = E.search(self.codes_q.get(), "" if g == "すべて" else g)
            if not hits and g != "すべて" and self.codes_q.get().strip():
                hits = E.search(self.codes_q.get())          # 選んだ種類に無ければ全部から探す
                if hits:
                    self.codes_g.set("すべて")
            for c in hits:
                tv.insert("", "end", iid=f"{c.group}|{c.code}", values=(c.code, c.group, c.title, c.todo))
            kids = tv.get_children()
            if kids:
                tv.selection_set(kids[0])
            else:
                self.set_text(self.codes_detail, "当てはまるコードが無い。言葉を短くするか、種類を「すべて」にする。")

        def show(_e=None) -> None:
            sel = tv.selection()
            if not sel:
                return
            g, _, code = sel[0].partition("|")
            c = next((x for x in E.CODES if x.group == g and x.code == code), None)
            if c:
                self.set_text(self.codes_detail, E.describe(c))
        tv.bind("<<TreeviewSelect>>", show)
        self.codes_q.trace_add("write", fill)
        cb.bind("<<ComboboxSelected>>", fill)
        fill()

    def show_code(self, code: str | int | None = None) -> None:
        """「エラーコード」タブを出し、code を選ぶ（ヘルプ → 終了コードの意味 から）。"""
        self.codes_g.set("すべて")
        self.codes_q.set("" if code is None else str(code))
        self.dock.show(self.tab_codes)

    MISS_COLS = [("mark", "", 30, "center"), ("label", "データ", 230, "w"), ("need", "必須", 46, "center"),
                 ("status", "状態", 210, "w"), ("site", "サイト名", 200, "w"), ("url", "URL", 330, "w"),
                 ("file", "ファイル名", 280, "w"), ("when", "いつ出る", 260, "w"),
                 ("how", "無いときの扱い（代用して予想）", 420, "w"), ("keep", "無いと残る", 76, "e")]

    def _missing_tab(self, f: ttk.Frame) -> None:
        """足りないデータの一覧（取得元のサイト名・URL・ファイル名・いつ出るか・無いときの扱い）。"""
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 4))
        for text, cmd, key in (("数え直す", self.recount, "miss.recount"),
                               ("入力フォルダを開く", self.open_raw, "miss.open_raw"),
                               ("URL をコピー", self.copy_source_url, "miss.copy_url"),
                               ("取得元を開く", self.open_source_url, "miss.open_url")):
            self.tip(ttk.Button(bar, text=text, command=cmd), key).pack(side="right", padx=(6, 0))
        self.miss_note = ttk.Label(bar, text="", justify="left", font=self.fonts["bold"])
        self.miss_note.pack(side="left", fill="x", expand=True)
        self.tip(self.miss_note, "card.level")
        pw = ttk.Panedwindow(f, orient="horizontal")
        pw.pack(fill="both", expand=True)

        def place_sash(_e=None) -> None:               # 表が横に長いので、最初だけ右の説明欄の幅を空ける
            w = pw.winfo_width()
            if w > 300 and not getattr(self, "_miss_sash", False):
                self._miss_sash = True
                pw.after_idle(lambda: pw.sashpos(0, int(w * 0.62)))
        pw.bind("<Configure>", place_sash)
        top = ttk.Frame(pw)
        pw.add(top, weight=3)
        cols = [c[0] for c in self.MISS_COLS]
        tv = ttk.Treeview(top, columns=cols, show="headings", selectmode="browse")
        for key, title, wdt, anchor in self.MISS_COLS:
            tv.heading(key, text=title)
            tv.column(key, width=int(wdt * self.scale), anchor=anchor, stretch=False)
        tv.tag_configure("ng", foreground=NG_FG)
        tv.tag_configure("warn", foreground=WARN_FG)
        tv.tag_configure("ok", foreground=OK_FG)
        ys = ttk.Scrollbar(top, orient="vertical", command=tv.yview)
        xs = ttk.Scrollbar(top, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        top.rowconfigure(0, weight=1)
        top.columnconfigure(0, weight=1)
        tv.bind("<<TreeviewSelect>>", lambda _e: self.show_missing_detail())
        tv.bind("<Double-1>", lambda _e: self.open_source_url())
        self.tip(tv, self._heading_tip(tv, {k: f"col.{k}" for k, *_ in self.MISS_COLS}, cells=True))
        self.miss_tv = tv
        bot = ttk.Frame(pw)
        pw.add(bot, weight=2)
        self.miss_detail = self._text(bot, height=8)
        self.miss_detail.configure(wrap="char", font=self.fonts["base"])

    def _heading_tip(self, tv: ttk.Treeview, keys: dict[str, str], cells: bool = False) -> Callable[[Any], str]:
        """表の列見出しに説明を出す関数。cells=True なら、欄に収まらない長い文字も全文を出す。"""
        def text(e: Any) -> str:
            region = tv.identify_region(e.x, e.y)
            col = tv.identify_column(e.x)
            if not col.startswith("#"):
                return ""
            try:
                i = int(col[1:]) - 1
            except ValueError:
                return ""
            shown = list(tv["displaycolumns"])
            names = list(tv["columns"]) if not shown or shown == ["#all"] else shown
            if not 0 <= i < len(names):
                return ""
            name = names[i]
            if region == "heading":
                return S.HELP.get(keys.get(name, ""), "")
            if cells and region == "cell":
                item = tv.identify_row(e.y)
                if not item:
                    return ""
                v = str(tv.set(item, name) or "")
                if len(v) > 18:
                    return f"{tv.heading(name, 'text') or name}: {v}"
            return ""
        return text

    def _statusbar(self) -> None:
        sb = ttk.Frame(self.tk, padding=(10, 2, 10, 6))
        sb.pack(side="bottom", fill="x")
        self.status = ttk.Label(sb, text="待機中")
        self.status.pack(side="left")
        self.progress = ttk.Progressbar(sb, mode="indeterminate", length=int(200 * self.scale))
        self.progress.pack(side="right")

    def _text(self, parent: tk.Misc, height: int = 10) -> tk.Text:
        fr = ttk.Frame(parent)
        fr.pack(fill="both", expand=True)
        t = tk.Text(fr, wrap="none", font=self.fonts["mono"], height=height, relief="flat",
                    background="white", padx=6, pady=4, undo=False)
        ys = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        xs = ttk.Scrollbar(fr, orient="horizontal", command=t.xview)
        t.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        t.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        fr.rowconfigure(0, weight=1)
        fr.columnconfigure(0, weight=1)
        t.tag_configure("ng", foreground=NG_FG)
        t.tag_configure("warn", foreground=WARN_FG)
        t.tag_configure("ok", foreground=OK_FG)
        t.tag_configure("head", foreground=NAVY, font=self.fonts["bold"])
        t.tag_configure("dim", foreground=DIM_FG)
        t.configure(state="disabled")
        return t

    def _wheel(self, canvas: tk.Canvas) -> None:
        def on_wheel(e):
            if e.num == 4:
                canvas.yview_scroll(-3, "units")
            elif e.num == 5:
                canvas.yview_scroll(3, "units")
            else:
                canvas.yview_scroll(int(-e.delta / (120 if sys.platform.startswith("win") else 1)), "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            canvas.bind(seq, on_wheel)

    # ---- テキスト欄 ------------------------------------------------------
    @staticmethod
    def _line_tag(line: str) -> str:
        s = line.lstrip()
        if s.startswith(("✗", "[x]", "Traceback")) or "エラー" in s[:12]:
            return "ng"
        if s.startswith("⚠"):
            return "warn"
        if s.startswith(("✓", "[ok]")):
            return "ok"
        if s.startswith(("▶", "■", "=====")):
            return "head"
        return ""

    def set_text(self, t: tk.Text, text: str, *, keep_end: bool = False) -> None:
        y = t.yview()
        t.configure(state="normal")
        t.delete("1.0", "end")
        for line in text.splitlines():
            t.insert("end", line + "\n", self._line_tag(line))
        t.configure(state="disabled")
        if keep_end:
            t.see("end")
        else:
            t.yview_moveto(y[0])

    def append_log(self, line: str, tag: str | None = None) -> None:
        t = self.log
        at_end = t.yview()[1] > 0.999
        t.configure(state="normal")
        t.insert("end", line + "\n", tag if tag is not None else self._line_tag(line))
        n = int(t.index("end-1c").split(".")[0])
        if n > 20000:
            t.delete("1.0", f"{n - 20000}.0")
        t.configure(state="disabled")
        if at_end:
            t.see("end")
        try:
            out = self.root_dir / "out"
            out.mkdir(exist_ok=True)
            with open(out / "gui.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    # ---- 日付 ------------------------------------------------------------
    @staticmethod
    def _parse(s: str | None) -> date | None:
        if not s:
            return None
        s = s.strip().replace("/", "-")
        try:
            if len(s) == 8 and s.isdigit():
                return date(int(s[:4]), int(s[4:6]), int(s[6:]))
            y, m, d = (int(x) for x in s.split("-"))
            return date(y, m, d)
        except ValueError:
            return None

    def _live_button_toggled(self) -> None:
        on = bool(self.live_btn_var.get())
        try:
            T.save_local(self.root_dir, live_button=on)
        except OSError as e:
            messagebox.showwarning("仲良し君", f"設定を保存できませんでした（今回だけ切り替えます）:\n{e}", parent=self.tk)
        self.live.set_button_visible(on)

    def _drop_toggled(self) -> None:
        on = bool(self.drop_var.get())
        self.cfg["drop_enabled"] = on
        T.save_local(self.root_dir, drop_enabled=on)
        if on and self.drop is None:
            from stoppred.gui.dropzone import DropZone
            lf = self.tree.master
            self.drop = DropZone(lf, self, fonts=self.fonts, scale=self.scale, on_done=self._dropped)
            self.tip(self.drop.frame, "drop.zone", recursive=True)
        if self.drop is not None:
            if on:
                self.drop.frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
            else:
                self.drop.frame.grid_remove()

    def _drop_store_toggled(self) -> None:
        self.cfg["drop_store"] = bool(self.drop_store_var.get())
        T.save_local(self.root_dir, drop_store=self.cfg["drop_store"])

    def _detach_toggled(self) -> None:
        on = bool(self.detach_var.get())
        self.cfg["tab_detach"] = on
        self.dock.can_detach = on
        if not on:
            self.dock.dock_all()
        T.save_local(self.root_dir, tab_detach=on)

    def _remember_toggled(self) -> None:
        on = bool(self.remember_var.get())
        self.cfg["remember_layout"] = on
        self.dock.remember = on
        T.save_local(self.root_dir, remember_layout=on)
        if on:
            self._save_layout()

    def _save_layout(self) -> None:
        """下の欄の高さ・タブの並び・切り離した窓・画面の大きさを config/gui.local.toml に残す。"""
        if not self.cfg.get("remember_layout", True):
            return
        try:
            zoomed = self.tk.state() == "zoomed"
            T.save_local(self.root_dir, **self.dock.state(), window_geometry=self.tk.geometry(),
                         window_zoomed=zoomed)
        except (OSError, tk.TclError):
            pass

    def _need_height(self) -> int:
        """画面の下まで見せるのに要る高さ（これより窓が低いと右にスクロールバーを出す）。
        表・下の欄のタブ・日付の一覧は縮められる（それぞれにスクロールがある）ので、決まった分だけ見込む。"""
        if self.live.showing:                            # 実行中ログは窓に合わせる（文字欄が自分でスクロールする）
            return 0
        z = self.zoom.pct / 100
        tabs_min = int(200 * z * self.scale)             # 下の欄（タブ）に最低これだけ残す
        list_min = int(140 * z * self.scale)             # 日付の一覧に最低これだけ残す
        right = (self._rf.winfo_reqheight() - self.vpane.winfo_reqheight()
                 + self._top.winfo_reqheight() + int(8 * self.scale) + tabs_min)
        left = self._lf.winfo_reqheight() - self.tree.winfo_reqheight() + list_min
        side = self.live.side.winfo_reqheight() if self.live.side.winfo_ismapped() else 0
        fixed = self.ui.winfo_reqheight() - max(self.body.winfo_reqheight(), side)
        return fixed + max(right, left, side) + 4

    def _fit_top(self) -> None:
        """操作ボタンの欄が仕切りより高くて下が隠れているときだけ、仕切りを下げて全部見せる。
        下の欄はスクロールバーで見に行けるので、ボタンを隠すより下げる方を選ぶ。"""
        try:
            need = self._top.winfo_reqheight()
            if self.vpane.sashpos(0) < need:
                self.vpane.sashpos(0, need)
                self.scroller.refresh()
        except (tk.TclError, AttributeError):
            pass

    def _scrollbar_toggled(self) -> None:
        on = bool(self.scroll_var.get())
        try:
            T.save_local(self.root_dir, scrollbar=on)
        except OSError as e:
            messagebox.showwarning("仲良し君", f"設定を保存できませんでした（今回だけ切り替えます）:\n{e}", parent=self.tk)
        self.scroller.set_enabled(on)

    def _restore_layout(self, tries: int = 0) -> None:
        if not self.cfg.get("remember_layout", True):
            return
        if self.vpane.winfo_height() < 100 and tries < 20:     # 高さが決まるまで待つ（最大2秒）
            self.tk.after(100, lambda: self._restore_layout(tries + 1))
            return
        if self._layout_done:                                  # 戻すのは1回だけ（後から動かした仕切りを戻さない）
            return
        self._layout_done = True
        self.dock.restore(self.cfg)
        self._fit_top()

    def _dropped(self, res: Any) -> None:
        """ドラッグ＆ドロップで入れ終わった。表示を数え直し、設定が入なら SQLite にもしまう。"""
        if not res.copied:
            return
        self.live.add(f"✓ ドラッグ＆ドロップで {len(res.copied)} 本のファイルを入力フォルダに入れました")
        self.refresh(force=True)
        if not self.cfg.get("drop_store", False):
            return
        from stoppred.core.store import load_config
        if not load_config(self.root_dir).get("enabled", True):
            return
        if self.runner.running:
            self.append_log("・SQLite にしまうのは、いま動いている処理のあと（次の予想のとき）に回す", "dim")
            return
        days = sorted(res.dates) or [self.day]
        steps = [S.Step(f"読み込んだデータを SQLite にしまう（{d.isoformat()}）",
                        ("store", "import", "--from", d.isoformat(), "--to", d.isoformat())) for d in days[:31]]
        self._start_job("store_import", "落としたファイルを SQLite にしまう", steps)

    def set_day(self, d: date) -> None:
        if d != self.day and getattr(self, "live", None) is not None:
            self.live.add(f"・表示する日付を {d.isoformat()} に切り替えました")
        self.day = d
        self.date_var.set(d.isoformat())
        if self.drop is not None and not self.drop.busy:
            self.drop.idle_text()                       # 受け口の「→ data/raw/<日付>/」を表示中の日に合わせる
        self.refresh(force=True)

    def set_day_from_entry(self) -> None:
        d = self._parse(self.date_var.get())
        if d is None:
            self.day_note.configure(text="日付は 2026-12-11 の形で", foreground=NG_FG)
            return
        if d != self.day:
            self.set_day(d)

    def move(self, n: int) -> None:
        self.set_day(S.shift_business_day(self.cal, self.day, n))

    def go_today(self) -> None:
        self.cal = S.load_calendar(self.root_dir)
        self.set_day(self._target())

    def _target(self) -> date:
        """予想する日（設定の [target]。既定は大引け 15:30 より後なら翌営業日）。"""
        return S.default_target(self.cal, target=self.ctl.get("target"))

    @property
    def strategy(self) -> str:
        return self.strategy_var.get() or "stop_next_day"

    def _horizon(self) -> int:
        return next((s.horizon_days for s in self.strats if s.name == self.strategy), 1)

    # ---- 期間別の成績（上の帯）-------------------------------------------
    def _stats_bar(self) -> None:
        """直近1週間・1カ月・1年の 件数・利益%・的中記号の割合（stats.py）。records.csv が変わったときだけ数え直す。"""
        self.stats_frame = ttk.Frame(self.ui, padding=(10, 0, 10, 6))
        self.stats_boxes = ttk.Frame(self.stats_frame)
        self.stats_boxes.pack(side="left")
        self.stats_note = ttk.Label(self.stats_frame, text="", foreground=DIM_FG)
        self.stats_note.pack(side="left")
        self._build_stats_boxes()

    def _build_stats_boxes(self) -> None:
        """記号の並び（決まった記号＋オリジナルの記号）で帯を作り直す。記号の設定を保存したときにも呼ぶ。"""
        from stoppred.core import marks as MK
        self.stats_symbols = MK.symbols(self.root_dir)
        for w in self.stats_boxes.winfo_children():
            w.destroy()
        self.stats_cells: list[dict[str, tk.Label]] = []
        bg = "white"
        for label, _days in T.PERIODS:
            box = tk.Frame(self.stats_boxes, bg=bg, highlightthickness=1, highlightbackground="#D6D9E0",
                           padx=8, pady=3)
            box.pack(side="left", padx=(0, 8))
            cells: dict[str, tk.Label] = {}
            tk.Label(box, text=label, bg=bg, fg=NAVY, font=self.fonts["bold"]).pack(side="left")
            for key, fg in [("n", DIM_FG), ("profit", "#1F1F1F")] + [(m, MARK_FG.get(m, WARN_FG)) for m in self.stats_symbols]:
                cells[key] = tk.Label(box, text="", bg=bg, fg=fg, font=self.fonts["small"])
                cells[key].pack(side="left", padx=(6, 0))
            self.stats_cells.append(cells)
            self.tip(box, "stats.bar", recursive=True)
        self.sig.pop("stats", None)

    def _apply_stats_visible(self) -> None:
        if self.show_stats_var.get():
            self.stats_frame.pack(fill="x", before=self.body)
            self.sig.pop("stats", None)
            self._update_stats()
        else:
            self.stats_frame.pack_forget()
        if hasattr(self, "scroller"):
            self.scroller.refresh()

    def _stats_toggled(self) -> None:
        try:
            T.save_local(self.root_dir, show_stats=bool(self.show_stats_var.get()))
        except OSError as e:
            messagebox.showwarning("仲良し君", f"設定を保存できませんでした（今回だけ切り替えます）:\n{e}", parent=self.tk)
        self._apply_stats_visible()

    def _update_stats(self) -> None:
        if not self.show_stats_var.get():
            return
        today = S.jst_now().date()
        sig, recs = T.records(self.root_dir, self.strategy)
        key = (self.strategy, sig, today)
        if self.sig.get("stats") == key:
            return
        self.sig["stats"] = key
        ps = T.period_stats(recs, today, self.stats_symbols)
        for cells, p in zip(self.stats_cells, ps):
            cells["n"].configure(text=f"{p.n}件")
            pc = p.profit_pct
            cells["profit"].configure(text=f"利益 {T.fmt_profit(pc)}",
                                      fg=RED if (pc or 0) > 0 else BLUE if (pc or 0) < 0 else "#1F1F1F")
            for m in self.stats_symbols:
                cells[m].configure(text=f"{m}{T.fmt_rate(p.rates.get(m))}")
        self.stats_note.configure(text="" if recs else f"まだ答え合わせの記録がありません（{self.strategy}）")

    def open_types(self) -> None:
        """予想タイプの一覧（管理用。stoppred/gui/types_window.py）。"""
        from stoppred.gui.types_window import TypesWindow
        TypesWindow(self.tk, self.root_dir, fonts=self.fonts, run_job=self.run_job, open_path=self.open,
                    day=lambda: self.day)

    def _appmon_cfg(self) -> dict:
        from stoppred.appwatch import load_config
        return load_config(self.root_dir)

    def open_appmonitor(self, demo: bool | None = None) -> None:
        """3アプリの見守りモニター。1つだけ開く（開いていれば前に出す。monitor.bat で別に開いていればそう伝える）。"""
        if self.appmon is not None and self.appmon.alive():
            if demo is not None and bool(self.appmon.cfg["demo"]) != demo:
                self.appmon.demo_var.set(demo)
                self.appmon._demo_toggled()
            self.appmon.show()
            return
        from stoppred.watch import SingleInstance
        lk = SingleInstance(self.root_dir / "logs" / "run" / "appmonitor.lock")
        if not lk.acquire():
            messagebox.showinfo("仲良し君", "見守りモニターは別の窓（monitor.bat）でもう開いています。タスクバーを見てください。",
                                parent=self.tk)
            return
        self.appmon_lock = lk
        from stoppred.gui.monitor_window import AppMonitor
        self.appmon = AppMonitor(self.tk, self.root_dir, demo=demo, on_close=self._appmon_closed)
        self.live.add("見守りモニターを開きました" + ("（デモ）" if demo else ""))

    def _appmon_closed(self) -> None:
        self.appmon = None
        if self.appmon_lock is not None:
            try:
                self.appmon_lock.fh.close()
            except (OSError, AttributeError):
                pass
            self.appmon_lock = None

    def _appmon_start_toggled(self) -> None:
        from stoppred.appwatch import save_config
        try:
            save_config(self.root_dir, open_on_start=bool(self.appmon_start_var.get()))
        except OSError as e:
            messagebox.showerror("仲良し君", f"設定を保存できませんでした:\n{e}", parent=self.tk)

    def open_marks(self) -> None:
        from stoppred.gui.marks_dialog import MarksDialog
        MarksDialog(self.tk, self.root_dir, fonts=self.fonts, on_saved=self._marks_saved, strategy=self.strategy)

    def _marks_saved(self) -> None:
        self._build_stats_boxes()
        self._update_stats()

    def open_calendar(self) -> None:
        """カレンダーの HTML を（材料が変わっていれば）作り直してブラウザで開く。作るのは別スレッド。"""
        from stoppred.gui import calendar_page as C
        self.status.configure(text="カレンダーを作っています…")

        q = self.runner.q

        def work():                                      # tkinter には触らない。結果は queue に入れ、_poll_queue が受け取る（KI-18）
            try:
                p, _ = C.build(self.root_dir)
                q.put(("calendar", p, ""))
            except Exception as e:  # noqa: BLE001
                q.put(("calendar", None, f"カレンダーを作れませんでした:\n{e}"))
        threading.Thread(target=work, daemon=True).start()

    # ---- 読み直し --------------------------------------------------------
    def _tick(self) -> None:
        try:
            self.refresh()
        finally:
            self.tk.after(4000, self._tick)

    def _clock(self) -> None:
        now = S.jst_now()
        self.clock.configure(text=f"いま {now:%Y-%m-%d %H:%M}（{S.WEEKDAY_JA[now.weekday()]}）日本時間")
        if self.runner.running and self.job_started:
            sec = int((datetime.now() - self.job_started).total_seconds())
            self.status.configure(text=f"実行中: {self.job_title}（{sec // 60:02d}:{sec % 60:02d}）")
        if self.links_busy:
            self._links_poll()
        if C.raise_path(self.root_dir).exists() and C.take_raise(self.root_dir):   # 2つ目を開こうとした → こちらを前に
            try:
                self.tk.deiconify()
                self.tk.lift()
                self.tk.attributes("-topmost", True)
                self.tk.after(300, lambda: self.tk.attributes("-topmost", False))
                self.tk.focus_force()
            except tk.TclError:
                pass
        if C.quit_requested(self.root_dir, "gui"):        # stop_all.bat の「閉じて」: 確かめずに止めて閉じる
            C.clear_quit(self.root_dir, "gui")
            if self.runner.running:
                self.runner.stop()
            self.tk.destroy()
            return
        self.tk.after(1000, self._clock)

    def refresh(self, force: bool = False) -> None:
        root, d, st = self.root_dir, self.day, self.strategy
        if force:
            self.cal = S.load_calendar(root)
            self.sig = {}
        note = S.calendar_note(self.cal, d)
        jd = S.judge_date(self.cal, d)
        hint = "" if note or jd == d else \
            f"　この日を予想（相場日 {S.fmt_date(S.shift_business_day(self.cal, d, -1))}。答え合わせのボタンは {jd.isoformat()} の分）"
        self.day_note.configure(text=f"{S.fmt_date(d)}" + (f"　{note}" if note else hint),
                                foreground=WARN_FG if note else "")
        self.ops_frame.configure(text=f"操作（{S.fmt_date(d)}・{st}）")

        rows = S.list_dates(root, st, extra=(d, self._target()))
        if self.sig.get("dates") != rows:
            self.sig["dates"] = rows
            self._fill_tree(rows)
        else:
            self._select_in_tree()

        raw = S.raw_state(root, d)
        out = S.out_state(root, d, st)
        self.raw, self.out = raw, out
        key = (d, st, raw.signature(), out.signature())
        if self.sig.get("view") != key:
            self.sig["view"] = key
            self.sig.pop("ready", None)                  # 予想ができたら、レベルを実際に使った値に描き直す
            self.view = S.view_rows(out)
            self._cards(raw, out)
            self.draw_preview()
            self._fill_list()
            self._fill_files(raw)
            self._fill_images()
        self._fill_runlog(out)
        self._fill_auto()
        self._update_stats()
        self._update_readiness()
        self.scroller.refresh()                          # 中身の高さが変わったかもしれない（計り直しは軽い）

    # ---- データの集まり具合 ----------------------------------------------
    def _update_readiness(self) -> None:
        """表示中の日の入力フォルダを数える。時間がかかることがあるので別スレッドで数え、終わったら描く。"""
        d = self.day
        r = S.cached_readiness(self.root_dir, d)
        if r is not None:
            if self.sig.get("ready") is not r:
                self.sig["ready"] = r
                self._show_readiness(r)
            return
        sig = S.raw_signature(self.root_dir, d)
        if self.ready_pending == sig:
            return
        self.ready_pending = sig
        if self.ready_now is None or self.ready_now.target_date != d:
            self._show_readiness(None, "数えています…")
        root, cal, q = self.root_dir, self.cal, self.runner.q

        def work():
            try:
                q.put(("readiness", d, S.readiness(root, d, cal), ""))
            except Exception as e:  # noqa: BLE001
                q.put(("readiness", d, None, f"数えられなかった: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _draw_meter(self, level: int, color: str) -> None:
        c = self.meter
        c.delete("all")
        w, h, gap = self.meter_geom
        for i in range(5):
            x = 1 + i * (w + gap)
            c.create_rectangle(x, 1, x + w, 1 + h, fill=color if i < level else "#E3E6EA", outline="")

    def _show_readiness(self, r: Any, msg: str = "") -> None:
        self.ready_now = r
        self.scroller.refresh()                          # 足りないものの要約で帯の高さが変わることがある
        if r is None:
            self._draw_meter(0, DIM_FG)
            self.lv_main.configure(text=msg or "－", fg=DIM_FG)
            self.lv_conf.configure(text="")
            self.lv_detail.configure(text="")
            self._fill_missing(None, msg)
            return
        out = self.out
        try:
            pm = out.file("predict.json").stat().st_mtime if out and out.predict else None
        except OSError:
            pm = None
        v = S.level_view(r, out.predict if out else None, pm, self.raw.latest if self.raw else 0.0)
        self.level_shown = v
        lv, conf = v["level"], v["confidence"]
        color = S.level_color(lv)
        self._draw_meter(lv, color)
        self.lv_main.configure(text=f"レベル {lv} / 5", fg=color)
        allow = self.allow_var.get()
        lines = []
        subst = bool(v["subs"]) or (not r.can_predict)
        if not r.exists:
            self.lv_conf.configure(text="信用度 －", fg=DIM_FG)
            lines.append("入力フォルダがまだ無い。「予想を出す」（予想に使うデータを取り込む）で作る")
        elif v["actual"]:
            self.lv_conf.configure(text=f"この日の予想の信用度 {S.pct(conf)}" + ("（代用あり）" if v["subs"] else ""),
                                   fg=color)
        elif r.can_predict:
            self.lv_conf.configure(text=f"今予想したときの信用度 {S.pct(conf)}", fg=color)
        elif r.can_substitute and allow:
            self.lv_conf.configure(text=f"今予想したときの信用度 {S.pct(conf)}（代用あり）", fg=color)
        elif r.can_substitute:
            self.lv_conf.configure(text=f"代用すれば信用度 {S.pct(conf)}", fg=WARN_FG)
        else:
            self.lv_conf.configure(text="予想できない", fg=NG_FG)
        if r.exists:
            head = f"{v['level_text']}・集まり具合 {S.pct(v['coverage'])}"
            if v["actual"]:
                head += "・予想を流したときに実際に使った値（入力はそのあと変わっていない）"
                n_unused = sum(1 for x in r.rows if x.logical in v["unused"] and x.status == "ok")
                if n_unused and conf < v["estimate"] - 0.005:
                    # 予想の前は「ファイルがあるか」だけで見積もる。読んでみたら使えないものがあると、押したあと下がる
                    head += (f"・予想の前の見積もり {S.pct(v['estimate'])} より低いのは、ファイルはあるのに使えなかったものが "
                             f"{n_unused} 件あったため（「足りないデータを見る」で中身とわけが分かる）")
            if r.note:
                head += f"・{r.note}"
            lines.append(head)
            unused = v["unused"]
            req = [x for x in r.rows if x.required and (x.status in ("missing", "wrongday") or x.logical in unused)]
            alt = [x for x in r.rows if x.status == "substitute" and x.logical not in unused]
            rec = [x for x in r.rows if not x.required and (x.status != "ok" or x.logical in unused)]
            parts = []
            if req:
                parts.append("必須が足りない: " + "・".join(
                    f"{x.label}（{'読めなかった' if x.logical in unused and x.status == 'ok' else x.status_text}）"
                    for x in req))
            if alt:
                parts.append("別のデータで代わりを作る: " + "・".join(x.label for x in alt))
            if rec:
                parts.append(f"推奨が {len(rec)} 件無い")
            if r.can_predict and not subst and alt:
                parts.append("「予想を出す」で代わりのデータを使って予想できる")
            elif r.can_predict and not subst:
                parts.append("そのまま予想できる")
            elif r.can_predict or r.can_substitute:
                parts.append("「予想を出す」で代用して予想する" if allow
                             else "「足りなくても代用して予想する」に印を付けると予想できる（今のままだと止まる）")
            else:
                parts.append("当日の終値の元（JPX株価・日報・JAX ナイト・夜間PTS）がどれも無いので予想できない")
            lines.append("　".join(parts))
        self.lv_detail.configure(text="\n".join(lines))
        self._fill_missing(r, subs=v["unused"])

    def _fill_missing(self, r: Any, msg: str = "", subs: dict[str, str] | None = None) -> None:
        tv = self.miss_tv
        sel = tv.selection()
        tv.delete(*tv.get_children())
        self.miss_rows = {}
        if r is None:
            self.miss_note.configure(text=msg)
            self.set_text(self.miss_detail, "")
            return
        info = S.source_info(self.root_dir)
        meas = info.get("measured", {}) if isinstance(info.get("measured"), dict) else {}
        trade = r.trade_date
        v = self.level_shown or {}
        bad_n = sum(1 for x in r.rows if x.status != "ok" or x.logical in (subs or {}))
        summ = (f"レベル {v['level']}/5・信用度 {S.pct(v['confidence'])}・集まり具合 {S.pct(v['coverage'])}"
                if v and r.exists else r.summary())
        self.miss_note.configure(text=(f"相場日 {trade:%m/%d} の分　" if trade else "") + f"{summ}　"
                                      + (f"足りない {bad_n} 件" if bad_n else "全部そろっている"))
        self.miss_basis = (f"信用度は「全部そろったときの予想と同じ銘柄がどれだけ残るか」の目安で、当たる確率ではありません。"
                           f"足りないデータごとの「無いと残る」を掛けたものです（{meas.get('note', '過去の日で測った値')}）。"
                           + ("この日は予想を流したときに実際に使った値を出しています。" if v.get("actual") else
                              "まだ予想していないので、ファイルの有無から見積もった値です（中身が読めないものは流すまで分からない）。"))

        subs = subs or {}
        self.miss_subs = subs
        how = (self.level_shown or {}).get("how") or {}
        self.miss_how = how

        def bad(x) -> bool:
            return x.status in ("missing", "wrongday") or x.logical in subs

        def order(x) -> tuple:
            if not bad(x) and x.status == "ok":
                return (3, 0)
            if x.required and bad(x):
                return (0, 0)
            return (1 if x.status != "fallback" else 2, 0 if x.required else 1)
        rows = sorted(r.rows, key=order)
        for x in rows:
            i = x.info or {}
            status = x.status_text + (f"（{x.note}）" if x.note else "")
            if x.status == "ok" and x.files:
                status = f"あり（{x.files[0]}" + (" ほか）" if len(x.files) > 1 else "）")
            if x.logical in subs and x.status == "ok":
                status = f"ファイルはあるが使えなかった（{subs[x.logical] or '中身が読めない・別の日'}）"
            if how.get(x.logical):
                status += f" → 代用: {how[x.logical]}"
            keep = i.get("keep")
            mark = ("✗" if x.required else "⚠") if x.logical in subs and x.status == "ok" else x.mark
            vals = (mark, x.label, "必須" if x.required else "推奨", status, i.get("site", ""),
                    S.fill_placeholders(str(i.get("url", "")), trade), S.fill_placeholders(str(i.get("file", "")), trade),
                    i.get("when", ""), i.get("substitute", ""), S.pct(keep) if keep is not None else "")
            if not bad(x) and x.status == "ok":
                tag = "ok"
            elif x.required and bad(x):
                tag = "ng"
            else:
                tag = "warn"
            tv.insert("", "end", iid=x.logical, values=vals, tags=(tag,))
            self.miss_rows[x.logical] = x
        keep_sel = [i for i in sel if tv.exists(i)]
        first = next((x.logical for x in rows if bad(x) or x.status != "ok"), rows[0].logical if rows else None)
        target = keep_sel[0] if keep_sel else first
        if target:
            tv.selection_set(target)
            tv.see(target)
        self.show_missing_detail()

    def show_missing(self) -> None:
        """「足りないデータを見る」: 「足りないデータ」タブを前に出し、確かに見えるようにする。
        実行中ログの画面になっていればメイン画面に戻し、下の欄が仕切りで潰れていれば広げる。まだ数えていなければ数える。"""
        try:
            self.live.show(False)
        except Exception:  # noqa: BLE001
            pass
        self.dock.show(self.tab_missing)
        if not self.dock.is_out(self.tab_missing):
            self.dock.ensure_visible()
        if self.ready_now is None and self.ready_pending is None:
            self.recount()
        try:
            self.miss_tv.focus_set()
        except tk.TclError:
            pass

    def _selected_source(self):
        sel = self.miss_tv.selection()
        return self.miss_rows.get(sel[0]) if sel else None

    def show_missing_detail(self) -> None:
        x = self._selected_source()
        r = self.ready_now
        if x is None or r is None:
            self.set_text(self.miss_detail, "")
            return
        i = x.info or {}
        trade = r.trade_date
        url = S.fill_placeholders(str(i.get("url", "")), trade)
        status = x.status_text + (f"（{x.note}）" if x.note else "")
        subs = getattr(self, "miss_subs", {}) or {}
        if x.logical in subs and x.status == "ok":
            status = (f"ファイルはあるが使えなかった → {'代用した' if x.required else '使わずに予想した'}"
                      f"（{subs[x.logical] or '中身が読めない・別の日'}）")
        lines = [f"■ {x.label}　{'必須' if x.required else '推奨'}　{x.mark} {status}",
                 f"  何に使う　　: {i.get('role', '')}",
                 f"  取得元　　　: {i.get('site', '')}",
                 f"  URL　　　　 : {url}",
                 f"  ファイル名　: {S.fill_placeholders(str(i.get('file', '')), trade)}　（data/raw/{self.day.isoformat()}/ に置かれる）",
                 f"  いつ出る　　: {i.get('when', '')}",
                 f"  抽出ロイド君: {i.get('extractor', '')}"]
        if x.files:
            lines.append(f"  今あるファイル: {'・'.join(x.files)}")
        lines.append(f"  無いとき　　: {i.get('substitute', '')}")
        done = (getattr(self, "miss_how", {}) or {}).get(x.logical)
        if done:
            lines.append(f"  今回の代用　: {done}")
        if i.get("keep") is not None:
            lines.append(f"  無いと残る　: {S.pct(i.get('keep'))}（これが無いとき、全部そろったときと同じ銘柄が残る割合）")
        lines += ["", "行をダブルクリックすると取得元のページが開きます。", getattr(self, "miss_basis", "")]
        self.set_text(self.miss_detail, "\n".join(lines))

    def open_source_url(self) -> None:
        x = self._selected_source()
        if x is None:
            return
        url = S.fill_placeholders(str((x.info or {}).get("url", "")), self.ready_now.trade_date if self.ready_now else None)
        if url.startswith(("http://", "https://")):
            webbrowser.open(url)
            self.status.configure(text=f"ブラウザで開きました: {url}")

    def copy_source_url(self) -> None:
        x = self._selected_source()
        if x is None:
            return
        url = S.fill_placeholders(str((x.info or {}).get("url", "")), self.ready_now.trade_date if self.ready_now else None)
        self.tk.clipboard_clear()
        self.tk.clipboard_append(url)
        self.status.configure(text=f"URL をコピーしました: {url}")

    def recount(self) -> None:
        S.forget_readiness()
        self.ready_pending = None
        self.sig.pop("ready", None)
        self._update_readiness()

    def _allow_changed(self) -> None:
        if self.allow_var.get() and self.strict_var.get():
            self.strict_var.set(False)
        if self.ready_now is not None:
            self._show_readiness(self.ready_now)

    def _strict_changed(self) -> None:
        if self.strict_var.get() and self.allow_var.get():
            self.allow_var.set(False)
            self._allow_changed()

    def _fill_tree(self, rows: list[S.DateRow]) -> None:
        self._tree_lock = True
        try:
            tv = self.tree
            tv.delete(*tv.get_children())
            today = self._target()
            for r in rows:
                tags = []
                if r.day == today:
                    tags.append("today")
                if r.predict.startswith("✗") or r.judge.startswith("✗"):
                    tags.append("ng")
                elif r.predict.startswith("⚠"):
                    tags.append("warn")
                label = f"{r.day.isoformat()}（{S.WEEKDAY_JA[r.day.weekday()]}）"
                tv.insert("", "end", iid=r.day.isoformat(), values=(label, r.raw, r.predict, r.judge), tags=tags)
        finally:
            self._tree_lock = False
        self._select_in_tree()

    def _select_in_tree(self) -> None:
        iid = self.day.isoformat()
        if self.tree.exists(iid) and self.tree.selection() != (iid,):
            self._tree_lock = True
            try:
                self.tree.selection_set(iid)
                self.tree.see(iid)
            finally:
                self._tree_lock = False

    def on_tree_select(self, _e=None) -> None:
        if self._tree_lock:
            return
        sel = self.tree.selection()
        if sel:
            d = self._parse(sel[0])
            if d and d != self.day:
                self.set_day(d)

    # ---- カード ----------------------------------------------------------
    def _cards(self, raw: S.RawState, out: S.OutState) -> None:
        # 入力データ
        if not raw.exists:
            self.card_raw.set("－ まだ無い", DIM_FG, "「予想を出す」（予想に使うデータを取り込む）で抽出ロイド君の取得から作る。"
                                                  "手で置くときは data/raw/日付/ に入れるだけ（自動で読む）")
        else:
            lines = [f"{raw.n_files} ファイル・最終更新 {S.mtime_str(raw.latest)}"]
            c = raw.collect or {}
            if c:
                lines.append(f"集めた: {S.iso_time(c.get('collected_at'))}（取得記録 {len(c.get('manifests', []))} 件）")
                miss = c.get("missing_required") or []
                if miss:
                    lines.append("⚠ 必須が足りない: " + "・".join(map(str, miss)))
                if c.get("warnings"):
                    lines.append(f"⚠ 警告 {len(c['warnings'])} 件（入力ファイルのタブ）")
            elif raw.ready:
                lines.append("手で置いたフォルダ（collect.json なし）")
            cj = raw.collect_judge or {}
            if cj:
                lines.append(f"答え合わせ用を足した: {S.iso_time(cj.get('collected_at'))}")
            if raw.ready:
                self.card_raw.set("✓ 読み込める", OK_FG, "\n".join(lines))
            else:
                self.card_raw.set("… まだ読まない", WARN_FG, "\n".join(lines + [raw.why]))

        # 予想
        p = out.predict or {}
        err = out.last_error
        if out.done:
            code = int(p.get("exit_code", 0) or 0)
            up = p.get("stop_high", []) or []
            dn = p.get("stop_low", []) or []
            nref = sum(1 for r in up + dn if r.get("reference"))
            lines = [f"作成 {S.iso_time(p.get('generated_at'))}・相場日 {p.get('trade_date', '-')}",
                     f"S高 {len(up)}・S安 {len(dn)}（参考 {nref}）・警告 {len(p.get('warnings', []) or [])} 件"]
            dq = S.quality_text(p)
            if dq:
                lines.append(dq)
            notes = S.data_notes_text(p)
            if notes:
                lines.append(notes)
            subst = bool((p.get("data_quality") or {}).get("substituted"))
            if code:
                lines.insert(0, f"終了コード {code}: {S.exit_text(code)}")
            if code or subst:
                self.card_pred.set("⚠ 予想あり（代用あり）" if subst else "⚠ 予想あり（_DONE）", WARN_FG, "\n".join(lines))
            else:
                self.card_pred.set("✓ 予想あり（_DONE）", OK_FG, "\n".join(lines))
        elif err and err[0] == "predict":
            todo = S.EXIT_TODO.get(err[1], "")
            self.card_pred.set(f"✗ 止まった（終了コード {err[1]}）", NG_FG if err[1] != 3 else WARN_FG,
                               f"{S.exit_text(err[1])}\n{err[2][:160]}" + (f"\n→ {todo}" if todo else ""))
        elif out.predict is not None:
            self.card_pred.set("⚠ _DONE が無い", WARN_FG, "predict.json はあるが書き終わりの合図が無い。もう一度予想する")
        else:
            self.card_pred.set("－ まだ予想していない", DIM_FG,
                               f"自動実行は平日 {S.schedule_times(self.root_dir)['predict']}。今すぐなら「予想を出す」")

        # 答え合わせ
        if out.judged:
            j = out.judge or {}
            lines = S.summary_text(j) or ["結果なし"]
            lines.insert(0, f"作成 {S.iso_time(j.get('generated_at'))}")
            self.card_judge.set("✓ 答え合わせ済み", OK_FG, "\n".join(lines))
        elif err and err[0] == "judge":
            self.card_judge.set(f"✗ 止まった（終了コード {err[1]}）", NG_FG, f"{err[2][:200]}")
        elif out.done:
            h = self._horizon()
            if h > 1:
                t = S.settle_date(self.cal, self.day, h)
                self.card_judge.set("－ まだ", DIM_FG, f"{S.fmt_date(t)} の大引け後に答え合わせ（{h}営業日目の終値）。"
                                                      f"その日の「夜の処理」で流れる")
            else:
                self.card_judge.set("－ まだ", DIM_FG, f"大引け後（自動実行は平日 {S.schedule_times(self.root_dir)['judge']}）。"
                                                      "今すぐなら「結果を出す」")
        else:
            self.card_judge.set("－", DIM_FG, "予想ができてから")

    def _fill_auto(self) -> None:
        root = self.root_dir
        times = S.schedule_times(root)
        daily = root / "out" / "daily.log"
        setup = root / "out" / "setup.log"
        sig = []
        for p in (daily, setup):
            try:
                sig.append(p.stat().st_mtime)
            except OSError:
                sig.append(None)
        key = (tuple(sig), tuple(self.sched_lines or ()), tuple(times.items()))
        if self.sig.get("auto") == key:
            return
        self.sig["auto"] = key
        last = ""
        for ln in reversed(S.tail(daily, 300).splitlines()):
            if "終了コード" in ln:
                last = ln.strip()
                break
        sched = self.sched_lines
        if sched is None:
            head, color = "確認中…", DIM_FG
        elif sched and all(s.startswith("✓") for s in sched):
            head, color = "✓ 登録あり", OK_FG
        elif any(s.startswith("✓") for s in sched):
            head, color = "⚠ 一部だけ登録", WARN_FG
        elif sched and all(s.startswith("⚠") for s in sched):
            head, color = "⚠ 確認できない", WARN_FG
        else:
            head, color = "✗ 登録されていない", NG_FG
        nxt = self._next_run(times)
        lines = [f"予想 平日 {times['predict']}・答え合わせ 平日 {times['judge']}・較正 土 {times['calibrate']}"]
        if nxt:
            lines.append(f"次: {nxt}")
        if last:
            lines.append(f"最後: {last}")
        if not times["enabled"]:
            head, color = "－ 使わない設定", DIM_FG
        self.card_auto.set(head, color, "\n".join(lines))

        ext, ok = S.extractor_location(root)
        text = ["■ 登録状況（Windows はタスク スケジューラ、macOS / Linux は crontab）"]
        text += ["  " + s for s in (sched if sched is not None else ["確認中…"])]
        text.append("  時刻は config/setup.toml（変えたら「セットアップ」を押すと登録し直す）")
        text.append("")
        text.append("■ 抽出ロイド君の output フォルダ")
        text.append(("  ✓ " if ok else "  ⚠ ") + ext)
        try:
            from stoppred.extractor import load_settings
            ls = load_settings(root)
            text.append(f"  データを使う: {'はい' if ls.use_extractor else 'いいえ（collect は何もしない）'}"
                        f"　足りない分の自動抽出: {'する' if ls.auto_extract else 'しない'}（メニューの「設定」で変える）")
        except Exception:  # noqa: BLE001
            pass
        text.append("")
        text.append("■ out/daily.log（自動実行の記録・最後の200行）")
        text += ["  " + ln for ln in (S.tail(daily, 200).splitlines() or ["（まだ無い）"])]
        text.append("")
        text.append("■ out/setup.log（セットアップの記録・最後の120行）")
        text += ["  " + ln for ln in (S.tail(setup, 120).splitlines() or ["（まだ無い）"])]
        self.set_text(self.auto_text, "\n".join(text))

    def _next_run(self, times: dict[str, Any]) -> str:
        now = S.jst_now().replace(tzinfo=None)               # 自動実行の時刻は日本時間
        best = None
        for key, title in (("predict", "予想"), ("judge", "答え合わせ"), ("calibrate", "較正")):
            try:
                h, m = (int(x) for x in str(times[key]).split(":"))
            except ValueError:
                continue
            for i in range(0, 8):
                d = (now + timedelta(days=i)).date()
                runs_today = d.weekday() == 5 if key == "calibrate" else d.weekday() < 5   # 較正は土曜・他は平日
                if not runs_today:
                    continue
                t = datetime(d.year, d.month, d.day, h, m)
                if t > now:
                    if best is None or t < best[0]:
                        best = (t, title)
                    break
        if not best:
            return ""
        t, title = best
        when = "今日" if t.date() == now.date() else ("明日" if t.date() == now.date() + timedelta(days=1)
                                                    else f"{t:%m/%d}（{S.WEEKDAY_JA[t.weekday()]}）")
        return f"{title} {when} {t:%H:%M}"

    def check_schedule(self) -> None:
        self.sched_lines = None
        self.sig.pop("auto", None)

        def work():
            try:
                lines = S.schedule_status(self.root_dir)
            except Exception as e:  # noqa: BLE001
                lines = [f"⚠ 確かめられなかった: {e}"]
            self.runner.q.put(("schedule", lines))
        threading.Thread(target=work, daemon=True).start()

    # ---- 提供スペースの見本 ----------------------------------------------
    def draw_preview(self) -> None:
        c = self.preview
        c.delete("all")
        rows, judged = self.view
        cw = max(c.winfo_width(), 200)
        pad = 12
        out = self.out
        if not rows:
            msg = f"{S.fmt_date(self.day)} の予想はまだありません"
            err = out.last_error if out else None
            if out and out.predict is not None:
                code = int(out.predict.get("exit_code", 0) or 0)
                msg = (f"{S.fmt_date(self.day)} の予想は0銘柄でした（{self.strategy}・終了コード {code}）\n\n"
                       "条件に合う銘柄が無かった。理由は run.log と「予想の一覧」の警告を見てください")
            elif err and err[0] == "predict":
                msg += f"\n\n✗ 止まった（終了コード {err[1]}: {S.exit_text(err[1])}）\n{err[2][:200]}"
            else:
                msg += "\n\n「予想を出す」で作れます"
            c.create_text(cw / 2, 80, text=msg, font=self.fonts["big"], fill=DIM_FG, justify="center",
                          width=cw - 40)
            c.configure(scrollregion=(0, 0, cw, 200))
            self.preview_note.configure(text="")
            return
        src = (out.judge if judged else out.predict) if out else {}
        made = S.iso_time((src or {}).get("generated_at"))
        dq = S.quality_text((out.predict if out else None) or {})
        warn = f"\n⚠ {dq}" if dq and ((out.predict or {}).get("data_quality") or {}).get("substituted") else ""
        self.preview_note.configure(
            text=f"{'的中記録' if judged else '予想'}の提供スペースと同じ並びの見本（{self.strategy}・作成 {made}）。"
                 "配信する画像そのものは erume が作ります。" + warn,
            foreground=WARN_FG if warn else DIM_FG)

        spec = C.image_spec(self.ctl, judged)
        keys = [k for k, _, _, _ in spec]
        cols = [(label, w, anchor) for _, label, w, anchor in spec]
        W = max(cw - 2 * pad, 560)
        total = sum(w for _, w, _ in cols)
        xs = [pad]
        for _, w, _ in cols:
            xs.append(xs[-1] + W * w / total)
        # 文字の大きさ（画素）は幅に合わせる。高 DPI の画面でも同じ見え方になるよう、論理の幅で決めて倍率を掛ける
        fs = int(max(11, min(22, W / self.scale / max(40.0, total * 6.0))) * self.scale)
        f_cell = tkfont.Font(c, family=self.ui_family, size=-fs)
        f_head = tkfont.Font(c, family=self.ui_family, size=-int(fs * 1.25), weight="bold")
        f_block = tkfont.Font(c, family=self.ui_family, size=-int(fs * 1.5), weight="bold")
        f_note = tkfont.Font(c, family=self.ui_family, size=-max(int(10 * self.scale), int(fs * 0.72)))
        self._preview_fonts = (f_cell, f_head, f_block, f_note)        # 描き終わるまで消さない
        row_h = int(fs * 1.85)
        head_h = int(row_h * 1.3)
        y = pad
        day_txt = self.day.strftime("%Y/%m/%d")
        split = self.ctl["image"].get("split", "both")
        shown_dirs = {"up": ("up",), "down": ("down",)}.get(split, ("up", "down"))
        from stoppred import sheet as SH
        self.sheet_kind = "judge" if judged else "predict"
        self.sheet_edits = SH.load_edits(self._sheet_dir(), self.sheet_kind)
        counts = C.pick_counts(self.ctl)                # 予想する銘柄数（設定 → 銘柄数）。行数をこれに合わせる
        groups = SH.build(src or {}, judged=judged, keys=keys, edits=self.sheet_edits, dirs=shown_dirs,
                          counts=counts)
        self.sheet_groups_all = SH.build(src or {}, judged=judged, keys=keys, edits=self.sheet_edits, counts=counts,
                                         show_hidden=True)
        self.sheet_keys, self.sheet_judged = keys, judged
        self.sheet_cells: list[tuple[float, float, float, float, str, str, str]] = []   # x0 y0 x1 y1 方向 行 列
        self.sheet_heads: list[tuple[float, float, float, float, str]] = []
        if not groups and not any(counts[d] for d in shown_dirs):
            c.create_text(cw / 2, 80, text="この出し方で出す方向の銘柄数が 0 です（設定 → 銘柄数）", font=self.fonts["big"],
                          fill=DIM_FG, justify="center", width=cw - 40)
            c.configure(scrollregion=(0, 0, cw, 200))
            return
        for gi, g in enumerate(groups):
            if split == "separate" and gi > 0:
                y += int(row_h * 0.8)                   # 別々の2枚になることが分かるよう、間を空ける
            color = RED if g.direction == "up" else BLUE
            for i, (name, _, _) in enumerate(cols):
                c.create_rectangle(xs[i], y, xs[i + 1], y + head_h, fill=NAVY, outline=GRID)
                c.create_text((xs[i] + xs[i + 1]) / 2, y + head_h / 2, text=self._fit(f_head, name, xs[i + 1] - xs[i] - 6),
                              fill="white", font=f_head)
                self.sheet_heads.append((xs[i], y, xs[i + 1], y + head_h, keys[i]))
            y += head_h
            top = y
            for r in g.rows:
                for i, (_, _, anchor) in enumerate(cols):
                    x0, x1 = xs[i], xs[i + 1]
                    self.sheet_cells.append((x0, y, x1, y + row_h, g.direction, r.rid, keys[i]))
                    if keys[i] in SH.FIXED:
                        continue
                    edited = keys[i] in r.edited
                    c.create_rectangle(x0, y, x1, y + row_h, fill="#FFF8DC" if edited or r.added else "white",
                                       outline=GRID)
                    text, fg = r.values[i]
                    fg = DIM_FG if fg == "#6B6B6B" else fg
                    text = self._fit(f_cell, text, x1 - x0 - 12)
                    if anchor == "c":
                        c.create_text((x0 + x1) / 2, y + row_h / 2, text=text, font=f_cell, fill=fg)
                    elif anchor == "e":
                        c.create_text(x1 - 6, y + row_h / 2, text=text, font=f_cell, fill=fg, anchor="e")
                    else:
                        c.create_text(x0 + 6, y + row_h / 2, text=text, font=f_cell, fill=fg, anchor="w")
                y += row_h
            for i, k in enumerate(keys):
                if k == "date":
                    c.create_rectangle(xs[i], top, xs[i + 1], y, fill="white", outline=GRID)
                    c.create_text((xs[i] + xs[i + 1]) / 2, (top + y) / 2, text=day_txt, font=f_cell)
                elif k == "direction":
                    c.create_rectangle(xs[i], top, xs[i + 1], y, fill=color, outline=GRID)
                    c.create_text((xs[i] + xs[i + 1]) / 2, (top + y) / 2, text=g.title, font=f_block, fill="white")
        if judged:
            lines = [self._fit(f_note, s, W - 16) for s in FOOTNOTE]
            lh = f_note.metrics("linespace")
            h = lh * len(lines) + 12
            c.create_rectangle(xs[0], y, xs[-1], y + h, fill="white", outline=GRID)
            for i, s in enumerate(lines):
                c.create_text(xs[0] + 8, y + 6 + lh * i, text=s, font=f_note, anchor="nw")
            y += h
        c.configure(scrollregion=(0, 0, cw, y + pad))
        self._draw_selection()
        hidden = len(self.sheet_edits.get("hidden") or [])
        self.sheet_note.configure(text="ダブルクリックで文字を書き換え・右クリックで行と列の編集・ドラッグで範囲を選ぶと"
                                       "「選んだところを画像に」" + (f"　（隠した行 {hidden}）" if hidden else ""))

    # ---- 提供スペースの表の編集（stoppred/sheet.py。予想の記録は書き換えない） --------------------
    def _sheet_dir(self) -> Path:
        return self.root_dir / "out" / self.day.isoformat() / self.strategy

    def _sheet_save(self) -> None:
        from stoppred import sheet as SH
        SH.save_edits(self._sheet_dir(), self.sheet_kind, self.sheet_edits)
        self.draw_preview()

    def _xy(self, e: Any) -> tuple[float, float]:
        return self.preview.canvasx(e.x), self.preview.canvasy(e.y)

    def _cell_at(self, x: float, y: float):
        for cell in self.sheet_cells:
            if cell[0] <= x < cell[2] and cell[1] <= y < cell[3]:
                return cell
        return None

    def _head_at(self, x: float, y: float):
        for h in self.sheet_heads:
            if h[0] <= x < h[2] and h[1] <= y < h[3]:
                return h
        return None

    def _sheet_press(self, e: Any) -> None:
        x, y = self._xy(e)
        self._drag0 = (x, y)
        self.sheet_sel = None
        self._draw_selection()

    def _sheet_drag(self, e: Any) -> None:
        if not getattr(self, "_drag0", None):
            return
        x, y = self._xy(e)
        x0, y0 = self._drag0
        self.sheet_sel = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
        self._draw_selection()

    def _sheet_release(self, e: Any) -> None:
        if self.sheet_sel and (self.sheet_sel[2] - self.sheet_sel[0] < 4 and self.sheet_sel[3] - self.sheet_sel[1] < 4):
            self.sheet_sel = None
        if self.sheet_sel is None and getattr(self, "_drag0", None):     # クリックだけなら、そのセル1つを選ぶ
            cell = self._cell_at(*self._drag0)
            if cell:
                self.sheet_sel = (cell[0] + 1, cell[1] + 1, cell[2] - 1, cell[3] - 1)
        self._drag0 = None
        self._draw_selection()

    def selected(self) -> tuple[list[str], dict[str, list[str]]]:
        """選んだ範囲の列（並びどおり）と、方向ごとの行。"""
        if not self.sheet_sel:
            return [], {}
        x0, y0, x1, y1 = self.sheet_sel
        cols: list[str] = []
        rows: dict[str, list[str]] = {}
        for cx0, cy0, cx1, cy1, d, rid, k in self.sheet_cells:
            if cx0 < x1 and cx1 > x0 and cy0 < y1 and cy1 > y0:
                if k not in cols:
                    cols.append(k)
                if rid not in rows.setdefault(d, []):
                    rows[d].append(rid)
        order = {k: i for i, k in enumerate(self.sheet_keys)}
        return sorted(cols, key=lambda k: order.get(k, 99)), {d: v for d, v in rows.items() if v}

    def _draw_selection(self) -> None:
        c = self.preview
        c.delete("sel")
        cols, rows = self.selected()
        on = bool(cols and rows)
        self.sel_btn.state(["!disabled"] if on else ["disabled"])
        if not on:
            return
        for cx0, cy0, cx1, cy1, d, rid, k in self.sheet_cells:
            if k in cols and rid in rows.get(d, []):
                c.create_rectangle(cx0 + 1, cy0 + 1, cx1 - 1, cy1 - 1, outline="#1A73E8", width=2, tags="sel")
        n = sum(len(v) for v in rows.values())
        self.status.configure(text=f"選んだ範囲: {len(cols)} 列 × {n} 行（「選んだところを画像に」で PNG に）")

    def export_selection(self) -> None:
        cols, rows = self.selected()
        if not (cols and rows):
            return
        from stoppred.imaging import write_selection
        try:
            p, why = write_selection(self.root_dir, self._sheet_dir(), kind=self.sheet_kind, cols=cols, rows=rows,
                                     cfg=self.ctl)
        except Exception as e:  # noqa: BLE001
            p, why = None, f"{type(e).__name__}: {e}"
        if why or p is None:
            messagebox.showerror("仲良し君", f"画像を書けませんでした:\n{why}", parent=self.tk)
            return
        self.monitor.event("image_selection", path=str(p))
        self.status.configure(text=f"選んだところを画像にしました → {p}")
        self.sig.pop("images", None)
        self._fill_images()
        self.dock.show(self.tab_images)

    def sheet_reset(self) -> None:
        from stoppred import sheet as SH
        if SH.is_empty(self.sheet_edits):
            return
        if messagebox.askyesno("仲良し君", "この日の見本の手直し（書き換えた文字・足した行・隠した行・並べ替え）を全部元に戻しますか？",
                               parent=self.tk):
            self.sheet_edits = SH.empty()
            self._sheet_save()

    def _sheet_edit_cell(self, e: Any) -> None:
        x, y = self._xy(e)
        head = self._head_at(x, y)
        if head:
            self._rename_column(head[4])
            return
        cell = self._cell_at(x, y)
        if not cell or cell[6] in ("date", "direction"):
            return
        x0, y0, x1, y1, d, rid, k = cell
        from stoppred import sheet as SH
        row = next((r for g in self.sheet_groups_all if g.direction == d for r in g.rows if r.rid == rid), None)
        cur = row.values[self.sheet_keys.index(k)][0] if row else ""
        ent = tk.Entry(self.preview, font=self._preview_fonts[0], relief="solid", bd=1)
        ent.insert(0, cur)
        ent.select_range(0, "end")
        win = self.preview.create_window(x0, y0, anchor="nw", window=ent, width=x1 - x0, height=y1 - y0)
        ent.focus_set()

        closed = []

        def done(save: bool) -> None:
            if closed:                                  # Enter のあとの FocusOut で二度書かない
                return
            closed.append(1)
            if save and ent.get() != cur:
                SH.set_cell(self.sheet_edits, d, rid, k, ent.get())
            self.preview.delete(win)
            ent.destroy()
            if save:
                self._sheet_save()
        ent.bind("<Return>", lambda _e: done(True))
        ent.bind("<KP_Enter>", lambda _e: done(True))
        ent.bind("<Escape>", lambda _e: done(False))
        ent.bind("<FocusOut>", lambda _e: done(True) if ent.winfo_exists() else None)

    def _rename_column(self, key: str) -> None:
        from tkinter import simpledialog
        cur = dict((k, lab) for k, lab, _, _ in C.image_spec(self.ctl, self.sheet_judged)).get(key, key)
        name = simpledialog.askstring("仲良し君", "列の見出しの名前（空にすると元の名前に戻す）:", initialvalue=cur,
                                      parent=self.tk)
        if name is None:
            return
        C.rename_column(self.root_dir, key, name)
        self._settings_saved()

    def _column_op(self, key: str, op: str, other: str = "") -> None:
        C.edit_columns(self.root_dir, self.sheet_judged, op, key, other)
        self._settings_saved()

    def _sheet_menu(self, e: Any) -> None:
        from stoppred import sheet as SH
        x, y = self._xy(e)
        m = tk.Menu(self.tk, tearoff=False)
        head = self._head_at(x, y)
        cell = None if head else self._cell_at(x, y)
        cols, rows = self.selected()
        if cols and rows:
            m.add_command(label="選んだところを画像に", command=self.export_selection)
            m.add_separator()
        key = head[4] if head else (cell[6] if cell else None)
        if key:
            judged = self.sheet_judged
            cur = C.load_control(self.root_dir)["image"][C.column_key(judged)]
            free = [k for k, v in C.IMAGE_COLUMNS.items() if k not in cur and (judged or not v[3])]
            addm = tk.Menu(m, tearoff=False)
            repm = tk.Menu(m, tearoff=False)
            for k in free:
                addm.add_command(label=C.IMAGE_COLUMNS[k][0], command=lambda k=k: self._column_op(key, "add", k))
                repm.add_command(label=C.IMAGE_COLUMNS[k][0], command=lambda k=k: self._column_op(key, "replace", k))
            fixed = key in SH.FIXED
            m.add_command(label="列: 見出しの名前を変える…", command=lambda: self._rename_column(key))
            m.add_cascade(label="列: 右に列を足す", menu=addm, state="normal" if free else "disabled")
            m.add_cascade(label="列: この列に入れるものを変える", menu=repm, state="disabled" if fixed or not free else "normal")
            m.add_command(label="列: 左へ", command=lambda: self._column_op(key, "left"), state="disabled" if fixed else "normal")
            m.add_command(label="列: 右へ", command=lambda: self._column_op(key, "right"), state="disabled" if fixed else "normal")
            m.add_command(label="列: この列を外す", command=lambda: self._column_op(key, "remove"),
                          state="disabled" if fixed or len(cur) <= 1 else "normal")
        if cell:
            _, _, _, _, d, rid, k = cell

            def act(fn, *a):
                fn(self.sheet_edits, *a)
                self._sheet_save()
            m.add_separator()
            if k not in SH.FIXED:
                m.add_command(label="行: この文字を書き換える…（ダブルクリックでも）",
                              command=lambda: self._sheet_edit_cell(e))
            m.add_command(label="行: 上へ", command=lambda: act(SH.move_row, self.sheet_groups_all, d, rid, -1))
            m.add_command(label="行: 下へ", command=lambda: act(SH.move_row, self.sheet_groups_all, d, rid, 1))
            m.add_command(label="行: この下に空の行を足す",
                          command=lambda: (SH.add_row(self.sheet_edits, self.sheet_groups_all, d, rid), self._sheet_save()))
            m.add_command(label="行: この行を消す（元からある行は隠す）", command=lambda: act(SH.remove_row, d, rid))
            m.add_command(label="行: この行の書き換えを元に戻す", command=lambda: act(SH.reset_row, d, rid))
        if self.sheet_edits.get("hidden"):
            m.add_command(label="隠した行を全部戻す", command=lambda: (SH.unhide_all(self.sheet_edits), self._sheet_save()))
        m.add_command(label="手直しを全部元に戻す", command=self.sheet_reset)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def _preview_values(self, r: dict[str, Any], judged: bool, keys: list[str] | None = None) -> list[tuple[str, str]]:
        """見本の1行の (文字, 色)。画像の書き出し（stoppred/imaging.py）と同じものを使う。"""
        from stoppred.imaging import cell_values
        keys = keys or [k for k, _, _, _ in C.image_spec(self.ctl, judged)]
        return [(t, DIM_FG if c == "#6B6B6B" else c) for t, c in cell_values(r, judged, keys)]

    @staticmethod
    def _fit(f: tkfont.Font, text: str, width: float) -> str:
        if f.measure(text) <= width:
            return text
        while text and f.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    # ---- 一覧・ファイル・画像・run.log ------------------------------------
    def _fill_list(self) -> None:
        tv = self.list
        tv.delete(*tv.get_children())
        rows, judged = self.view
        tv.configure(displaycolumns=[c[0] for c in LIST_COLS if judged or c[0] not in JUDGE_ONLY])
        for r in sorted(rows, key=lambda r: (r["direction"] != "up", int(r.get("rank") or 0))):
            vals = []
            for key, *_ in LIST_COLS:
                v = r.get(key)
                if key == "direction":
                    v = "S高" if r["direction"] == "up" else "S安"
                elif key == "name":
                    v = S.display_name(r)
                elif key in ("base", "stop", "pts"):
                    v = S.fmt_price(v)
                elif key == "pts_value":
                    v = S.fmt_man(v)
                elif key == "r":
                    v = S.fmt_num(v, 3)
                elif key == "hit_rate":
                    v = S.fmt_pct(v, 1).lstrip("+")
                elif key == "confidence":               # 確度の記号に予想信頼度（%）を並べる: ◎ 84.7%
                    pc = S.fmt_pct(r.get("hit_rate"), 0).lstrip("+")
                    v = f"{v or ''} {pc}".strip()
                elif key == "return":
                    v = S.fmt_pct(v)
                elif key == "pnl_100":
                    v = "" if v is None else f"{float(v):+,.0f}円"
                vals.append("" if v is None else v)
            tags = [r["direction"]] + (["ref"] if r.get("reference") else [])
            tv.insert("", "end", values=vals, tags=tags)
        out = self.out
        src = ((out.judge if judged else out.predict) if out else None) or {}
        warns = src.get("warnings", []) or []
        note = "（参考）は条件該当が10未満のとき r 順で補った行（灰色）。" if rows else ""
        if warns:
            note += f"\n警告 {len(warns)} 件: " + " / ".join(warns[:4]) + (" …" if len(warns) > 4 else "")
        self.list_note.configure(text=note)

    def _fill_files(self, raw: S.RawState) -> None:
        tv = self.files
        tv.delete(*tv.get_children())
        for f in raw.files:
            tv.insert("", "end", iid=f.name, values=(f.name, S.human_size(f.size), S.mtime_str(f.mtime)))
        lines = [f"■ {raw.path}"]
        if not raw.exists:
            lines.append("  まだ無い")
        elif not raw.collect:
            lines.append("  collect.json が無い（手で置いたフォルダか、まだ「① 予想用のデータを取り込む」を流していない）")
        for title, c in (("予想用（collect.json）", raw.collect), ("答え合わせ用（collect_judge.json）", raw.collect_judge)):
            if not c:
                continue
            lines.append(f"■ {title}  集めた時刻 {S.iso_time(c.get('collected_at'))}")
            w = c.get("window") or {}
            if w:
                lines.append(f"  使った取得の時間帯: {w.get('from', '')} 〜 {w.get('until', '') or '（終わりなし）'}")
            for m in c.get("manifests", []) or []:
                mark = "✓" if m.get("state") == "done" else "⚠"
                lines.append(f"  {mark} {m.get('mode', '')}  {m.get('started_at', '')} 〜 {m.get('finished_at', '')}"
                             f"  {m.get('file', '')}")
            for k, v in (c.get("pins") or {}).items():
                lines.append(f"  固定: {k} = {v}")
            for m in c.get("missing_required", []) or []:
                lines.append(f"  ✗ 必須が無い: {m}")
            for wn in c.get("warnings", []) or []:
                lines.append(f"  ⚠ {wn}")
        self.set_text(self.collect_text, "\n".join(lines))

    def on_file_open(self, _e=None) -> None:
        sel = self.files.selection()
        if sel and self.raw:
            self.open(self.raw.path / sel[0])

    def _fill_images(self) -> None:
        dirs = list(self.cfg.get("image_dirs", []) or [])
        self.images = S.find_images(self.root_dir, self.day, dirs)
        self.img_list.delete(0, "end")
        for p in self.images:
            self.img_list.insert("end", p.name)
        where = "out/日付/ の下" + ("・" + "・".join(dirs) if dirs else "")
        self.img_note.configure(
            text=f"{where} の PNG（ファイル名に日付が入っているもの）。"
                 + ("" if dirs else "erume が作った配信画像も見るなら config/gui.toml の image_dirs にそのフォルダを書く。")
                 + ("" if self.images else "\nこの日の画像はありません。"))
        if self.images:
            self.img_list.selection_set(0)
        self.show_image()

    def show_image(self) -> None:
        c = self.img_canvas
        c.delete("all")
        sel = self.img_list.curselection()
        if not sel or sel[0] >= len(self.images):
            self.photo = None
            return
        p = self.images[sel[0]]
        try:
            img = tk.PhotoImage(file=str(p))
        except tk.TclError as e:
            c.create_text(20, 20, anchor="nw", text=f"開けない: {p.name}\n{e}", fill=NG_FG)
            return
        cw = max(c.winfo_width(), 100)
        k = max(1, math.ceil(img.width() / max(1, cw - 10)))
        self.photo = img.subsample(k, k) if k > 1 else img
        c.create_image(4, 4, image=self.photo, anchor="nw")
        c.configure(scrollregion=(0, 0, self.photo.width() + 8, self.photo.height() + 8))

    def open_image(self) -> None:
        sel = self.img_list.curselection()
        if sel and sel[0] < len(self.images):
            self.open(self.images[sel[0]])

    def _fill_runlog(self, out: S.OutState) -> None:
        p = out.run_log
        try:
            mt = p.stat().st_mtime
        except OSError:
            mt = None
        key = (str(p), mt)
        if self.sig.get("runlog") == key:
            return
        self.sig["runlog"] = key
        self.runlog_note.configure(text=f"{p}（predict と judge が追記する。✓ 通った ⚠ 精度が下がる ✗ 止まった原因）")
        text = S.tail(p, 1500) if mt else "（まだ無い）"
        self.set_text(self.runlog, text, keep_end=True)

    # ---- 操作 ------------------------------------------------------------
    def options(self) -> S.Options:
        try:
            wait = max(0.0, float(self.wait_var.get() or 0))
        except ValueError:
            wait = 0.0
        return S.Options(dry_run=self.dry_var.get(), strict=self.strict_var.get(), wait_min=wait,
                         force=self.force_var.get(), allow_missing=self.allow_var.get())

    def run_job(self, kind: str) -> None:
        if self.runner.running:
            messagebox.showinfo("仲良し君", "いま別の処理が動いています。終わってから押してください。", parent=self.tk)
            return
        self.set_day_from_entry()
        if kind in S.BUTTON_TRIGGER_KINDS and not self.ctl["trigger"].get("on_button", True):
            messagebox.showinfo("仲良し君", "「メイン画面のボタン」のトリガーが切になっています（「設定」→「トリガー」）。",
                                parent=self.tk)
            return
        title = S.JOB_TITLES.get(kind.split("_")[0] if kind.startswith("image_") else kind, kind)
        confirm = {
            "setup": "セットアップを流します（フォルダ・休場日カレンダー・抽出ロイド君の場所・毎日の自動実行の登録し直し・"
                     "動作確認）。\nライブラリの入れ直しが要るときは、この画面を閉じて setup.bat をダブルクリックしてください。\n\n続けますか？",
            "unschedule": "毎日の自動実行（予想・答え合わせ・較正）の登録を消します。\n\n続けますか？",
            "calendar_refresh": "今年と来年の休場日を作り直します（手で足した臨時休場は消えます）。\n\n続けますか？",
            "force_predict": f"{self.day.isoformat()} の予想（{self.strategy}）を強制的に出します。\n"
                             "足りないデータは代わりのもので済ませ、信頼度の基準でも止めずに _DONE を置きます"
                             + ("（erume にもすぐ伝えます）" if self.ctl["force"].get("notify") else "") + "。\n\n続けますか？",
            "inputs_fetch": f"{self.day.isoformat()} の予想に使うファイルを、抽出ロイド君から持ってきます。\n"
                            "指定したファイルがまだ無いときは、抽出ロイド君に取らせてから持ってきます（長いと2時間ほどかかります。"
                            "予想日の 8:30 を過ぎたら取らせません）。\n\n続けますか？",
            "url_extract": "取得できなかった分を抽出ロイド君にまとめて取り直させ、集め直します（数十分かかることがあります）。"
                           "\n\n続けますか？",
        }.get(kind)
        if confirm and not messagebox.askyesno("仲良し君", confirm, parent=self.tk):
            return
        if kind in ("predict", "morning", "judge", "evening") and not S.is_business_day(self.cal, self.day):
            if not messagebox.askyesno("仲良し君", f"{S.fmt_date(self.day)} は休場日です（終了コード3で何もしません）。\n"
                                                 "それでも流しますか？", parent=self.tk):
                return
        try:
            steps = S.build_job(kind, self.day, self.strategy, self.options(), root=self.root_dir, cal=self.cal)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("仲良し君", str(e), parent=self.tk)
            return
        self._start_job(kind, title, steps)

    def _start_job(self, kind: str, title: str, steps: list[S.Step]) -> None:
        self.job_title = f"{title}（{self.day.isoformat()}）"
        self.job_kinds = {kind}
        self.job_step = 0
        self.monitor.job_start(self.job_title, trigger="button", kind=kind, date=self.day.isoformat(),
                               strategy=self.strategy, steps=[st.label for st in steps])
        self.job_started = datetime.now()
        self.append_log("")
        self.append_log(f"===== {S.jst_now():%Y-%m-%d %H:%M:%S}　{self.job_title} =====", "head")
        self.job_total = len(steps)
        self.live.job_start(self.job_title, [st.label for st in steps])
        self.dock.show(self.tab_log)
        for b in self.buttons:
            b.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.progress.start(12)
        self.runner.start(self.job_title, steps)

    def stop_job(self) -> None:
        if self.runner.running:
            self.append_log("■ 中止しました（いま流れているコマンドを止め、残りは流しません）", "warn")
            self.live.add("■ 中止を押しました（いま流れている処理を止め、残りは流しません）", "warn")
            self.runner.stop()

    def stop_analysis(self) -> None:
        """分析の中断: この画面の処理と、自動読み込みが流している分析・予想を止める（out/monitor/stop.request）。"""
        self.stop_job()
        C.request_stop(self.root_dir, by="gui")
        self.monitor.event("stop_request", by="gui")
        self.append_log("■ 分析の中断を頼みました（自動読み込みが流している分析・予想も1秒以内に止まります）", "warn")
        self.status.configure(text="分析の中断を頼みました")

    def cleanup(self) -> None:
        """いらないデータの削除: 先に一覧を（別スレッドで）作り、確かめてから消す。"""
        if self.runner.running:
            messagebox.showinfo("仲良し君", "いま別の処理が動いています。終わってから押してください。", parent=self.tk)
            return
        self.status.configure(text="消すものを数えています …")

        def work():
            try:
                from stoppred.cleanup import plan_cleanup
                plan = plan_cleanup(self.root_dir)
                self.runner.q.put(("cleanup_plan", plan, None))
            except Exception as e:  # noqa: BLE001
                self.runner.q.put(("cleanup_plan", None, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _confirm_cleanup(self, plan: Any, err: str | None) -> None:
        if err or plan is None:
            messagebox.showerror("仲良し君", f"消すものを数えられませんでした:\n{err}", parent=self.tk)
            return
        lines = plan.lines(self.root_dir, limit=25)
        if not plan.items:
            self.status.configure(text="消すものはありません")
            messagebox.showinfo("仲良し君", "消すものはありません。", parent=self.tk)
            return
        if messagebox.askyesno("仲良し君", "\n".join(lines) + "\n\n消しますか？（元に戻せません）", parent=self.tk):
            self.run_job("cleanup")
        else:
            self.status.configure(text="削除をやめました")

    def _poll_queue(self) -> None:
        try:
            for _ in range(500):
                msg = self.runner.q.get_nowait()
                kind = msg[0]
                if kind == "line":
                    self.append_log(msg[1])
                    self.live.add_output(msg[1])
                elif kind == "step":
                    st: S.Step = msg[1]
                    self.append_log(f"▶ {st.label}: {S.shown_command(st)}", "head")
                    self.monitor.step(self.job_step, st.label)
                    self.job_step += 1
                    self.live.step(self.job_step, getattr(self, "job_total", self.job_step), st.label)
                elif kind == "step_done":
                    st, code = msg[1], msg[2]
                    self.monitor.step_done(st.label, code)
                    self._step_done(st, code)
                elif kind == "job_done":
                    self.monitor.job_done(msg[1], msg[2], cancelled=msg[3])
                    self._job_done(msg[1], msg[2], msg[3])
                elif kind == "calendar":
                    if msg[1] is not None:
                        self.status.configure(text=f"カレンダー: {msg[1]}")
                        self.open(msg[1])
                    else:
                        messagebox.showerror("仲良し君", msg[2], parent=self.tk)
                elif kind == "cleanup_plan":
                    self._confirm_cleanup(msg[1], msg[2])
                elif kind == "schedule":
                    self.sched_lines = msg[1]
                    self.sig.pop("auto", None)
                    self._fill_auto()
                elif kind == "readiness":
                    if msg[1] == self.day:
                        if msg[2] is None:                 # 数えられなかった（同じ中身のうちは数え直さない）
                            self._show_readiness(None, msg[3])
                        else:
                            self.ready_pending = None
                            self.sig["ready"] = msg[2]
                            self._show_readiness(msg[2])
        except queue.Empty:
            pass
        self.tk.after(100, self._poll_queue)

    def _step_done(self, st: S.Step, code: int) -> None:
        cmd = st.args[0]
        self.live.step_done(st.label, code, S.exit_text(code) if cmd in ("predict", "judge") and code > 0 else "")
        if code == -1:
            self.append_log(f"■ {st.label}: 中止", "warn")
        elif cmd in ("predict", "judge"):
            mark = "✓" if code == 0 else ("⚠" if code in (3, 4) else "✗")
            self.append_log(f"{mark} {st.label}: 終了コード {code}（{S.exit_text(code)}）")
        else:
            self.append_log(("✓" if code == 0 else "✗") + f" {st.label}: 終了コード {code}")
        self.refresh(force=True)

    def _job_done(self, title: str, codes: list[tuple[str, int]], cancelled: bool) -> None:
        self.progress.stop()
        for b in self.buttons:
            b.state(["!disabled"])
        self.stop_btn.state(["disabled"])
        self._sync_button_trigger()
        worst = max((c for _, c in codes), default=0)
        if cancelled:
            self.status.configure(text=f"中止: {title}")
        else:
            self.status.configure(text=f"終わった: {title}（最大の終了コード {worst}）　{S.jst_now():%H:%M:%S}")
        self.append_log(f"===== 終わり: {title} =====", "head")
        took = (datetime.now() - self.job_started).total_seconds() if self.job_started else None
        self.live.job_done(title, worst, cancelled, took)
        if any(k in self.job_kinds for k in ("setup", "unschedule")):
            self.check_schedule()
        if "export" in self.job_kinds:
            target, self.export_open = getattr(self, "export_open", None), None
            if not cancelled and worst == 0 and target is not None and target.exists():
                self.status.configure(text=f"予想データを書き出しました: {target}")
                self.open(target)
        self.strats = S.strategies(self.root_dir)
        self.cfg = S.gui_config(self.root_dir)
        self._bulk_kinds_reload()
        self.refresh(force=True)
        if not cancelled and worst in (0, 4) and self.job_kinds & {"predict", "morning", "judge", "evening"} \
                and not self.dry_var.get() and self.view[0]:
            self.dock.show(self.tab_preview)
        if not cancelled and worst == 0 and any(k.startswith("image") for k in self.job_kinds):
            self.sig.pop("images", None)
            self._fill_images()
            self.dock.show(self.tab_images)                # 書いた画像を「画像」タブで見せる

    # ---- 予想データのダウンロード ------------------------------------------
    def export_dialog(self) -> None:
        """項目を選ぶ小さな窓。押したときだけ作る（ファイルの有無を見るだけで、入力は読まない）。"""
        if self.runner.running:
            messagebox.showinfo("仲良し君", "いま別の処理が動いています。終わってから押してください。", parent=self.tk)
            return
        from stoppred import export as ex
        self.set_day_from_entry()
        day, strategy = self.day, self.strategy
        cfg = ex.load_settings(self.root_dir)
        avail = ex.available(day, strategy=strategy, root=self.root_dir)

        win = tk.Toplevel(self.tk)
        win.title(f"予想データのダウンロード（{day.isoformat()}・{strategy}）")
        win.transient(self.tk)
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=f"{S.fmt_date(day)} の予想（{strategy}）で使ったデータを書き出します。",
                  font=self.fonts["bold"]).pack(anchor="w")
        ttk.Label(frm, text="項目別: 印を付けた項目だけ ／ 一括: 全部の項目（無いものはとばす）",
                  foreground=DIM_FG).pack(anchor="w", pady=(0, 6))

        lf = ttk.Labelframe(frm, text="項目", padding=(8, 4))
        lf.pack(fill="both", expand=True)
        chosen = set(cfg["items"])
        vars_: dict[str, tk.BooleanVar] = {}
        for i, (it, ok, why) in enumerate(avail):
            v = tk.BooleanVar(value=it.key in chosen)
            vars_[it.key] = v
            text = it.label + ("" if ok else f"（{why}）")
            cb = ttk.Checkbutton(lf, text=text, variable=v)
            if not ok:
                cb.state(["disabled"])
                v.set(False)
            cb.grid(row=i % 9, column=i // 9, sticky="w", padx=(0, 16))
            Tooltip(cb, it.desc)
        sel = ttk.Frame(frm)
        sel.pack(anchor="w", pady=(4, 0))

        def set_all(val: bool) -> None:
            for (it, ok, _), v in zip(avail, vars_.values()):
                v.set(val and ok)
        ttk.Button(sel, text="全部に印", command=lambda: set_all(True)).pack(side="left")
        ttk.Button(sel, text="印を全部外す", command=lambda: set_all(False)).pack(side="left", padx=(6, 0))

        ff = ttk.Labelframe(frm, text="形式", padding=(8, 4))
        ff.pack(fill="x", pady=(8, 0))
        xl = tk.BooleanVar(value="xlsx" in cfg["formats"])
        cs = tk.BooleanVar(value="csv" in cfg["formats"])
        ttk.Checkbutton(ff, text="Excel（.xlsx。1項目1シート）", variable=xl).pack(side="left")
        ttk.Checkbutton(ff, text="CSV（UTF-8 BOM つき。1項目1ファイル）", variable=cs).pack(side="left", padx=(12, 0))
        opn = tk.BooleanVar(value=bool(cfg.get("open_after", True)))
        ttk.Checkbutton(frm, text="書き出したらフォルダを開く", variable=opn).pack(anchor="w", pady=(6, 0))
        dest = str(cfg.get("dest") or "")
        ttk.Label(frm, text="書き出し先: " + str(S.export_dir(self.root_dir, day, strategy, dest)),
                  foreground=DIM_FG).pack(anchor="w")

        def go(all_items: bool) -> None:
            fmts = [f for f, v in (("xlsx", xl), ("csv", cs)) if v.get()]
            if not fmts:
                messagebox.showinfo("仲良し君", "Excel か CSV のどちらか（両方でもよい）に印を付けてください。", parent=win)
                return
            items = [k for k, v in vars_.items() if v.get()]
            if not all_items and not items:
                messagebox.showinfo("仲良し君", "書き出す項目に印を付けてください（全部なら「一括ダウンロード」）。",
                                    parent=win)
                return
            try:
                ex.save_settings(self.root_dir, formats=fmts, items=items or cfg["items"], open_after=opn.get())
            except OSError:
                pass                                   # 設定が残せなくても書き出しはする
            if self.runner.running:
                messagebox.showinfo("仲良し君", "いま別の処理が動いています。終わってから押してください。", parent=win)
                return
            win.destroy()
            out = S.export_dir(self.root_dir, day, strategy, dest)
            self.export_open = out if opn.get() else None
            step = S.export_step(day, strategy, None if all_items else items, fmts, dest)
            self._start_job("export", S.JOB_TITLES["export"], [step])

        bb = ttk.Frame(frm)
        bb.pack(fill="x", pady=(10, 0))
        ttk.Button(bb, text="閉じる", command=win.destroy).pack(side="right")
        ttk.Button(bb, text="一括ダウンロード（全部）", command=lambda: go(True)).pack(side="right", padx=(0, 6))
        ttk.Button(bb, text="選んだ項目をダウンロード", style="Op.TButton",
                   command=lambda: go(False)).pack(side="right", padx=(0, 6))

    # ---- 開く ------------------------------------------------------------
    def open(self, p: Path, mkdir: bool = False) -> None:
        if mkdir:
            p.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            messagebox.showinfo("仲良し君", f"まだありません:\n{p}", parent=self.tk)
            return
        try:
            open_path(p)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("仲良し君", f"開けませんでした:\n{p}\n{e}", parent=self.tk)

    def open_out(self) -> None:
        p = self.root_dir / "out" / self.day.isoformat() / self.strategy
        self.open(p if p.exists() else self.root_dir / "out", mkdir=not p.exists())

    def open_raw(self) -> None:
        p = self.root_dir / "data" / "raw" / self.day.isoformat()
        self.open(p if p.exists() else self.root_dir / "data" / "raw", mkdir=not p.exists())

    def open_xlsx(self) -> None:
        out = self.out
        if not out:
            return
        for name in ("judge.xlsx", "predict.xlsx"):
            p = out.file(name)
            if p.exists():
                self.open(p)
                self.status.configure(text=f"{name} を開きました。見終わったら Excel を閉じてください"
                                           "（開いたままだと次の予想・答え合わせが書けません）")
                return
        messagebox.showinfo("仲良し君", "この日の予想の Excel はまだありません。", parent=self.tk)

    def open_settings(self, tab: str | None = None) -> None:
        """「設定」ウィンドウ（stoppred/gui/settings.py）。保存すると次に開いたときも同じ状態になる。"""
        from stoppred.gui.settings import open_settings
        w = getattr(self, "settings_win", None)
        try:
            if w is not None and w.win.winfo_exists():
                w.win.lift()
                if tab:
                    w.select(tab)
                return
        except tk.TclError:
            pass
        self.settings_win = open_settings(self.tk, self.root_dir, fonts=self.fonts,
                                          on_saved=self._settings_saved,
                                          run_collect=lambda: self.run_job("collect"),
                                          run_fetch=lambda: self.run_job("inputs_fetch"), tab=tab)

    def _settings_saved(self) -> None:
        before = self._target()
        self.ctl = S.control_config(self.root_dir)
        if self.day == before and self._target() != before:
            self.set_day(self._target())             # 予想する日の決め方を変えたら、表示中の日も合わせる
        self.split_var.set(self.split_names.get(self.ctl["image"].get("split", "both"), self.split_names["both"]))
        self.monitor.enabled = bool(self.ctl["monitor"].get("enabled", True))
        self._option_buttons()
        self._bulk_kinds_reload()
        self._erume_reload()
        self._links_reload()
        if self.runner.running:
            for b in self.opt_buttons:
                b.state(["disabled"])
        self._sync_button_trigger()
        self.draw_preview()
        self.refresh(force=True)

    def open_scout(self) -> None:
        self.set_day_from_entry()
        self.open(self.root_dir / "out" / self.day.isoformat() / "scout" / "scout.csv")

    def open_ai_settings(self) -> None:
        from stoppred.gui.ai_settings import AISettings
        AISettings(self.tk, self.root_dir)

    def show_exit_codes(self) -> None:
        self.codes_g.set("終了コード")
        self.codes_q.set("")
        self.dock.show(self.tab_codes)

    def _icon(self) -> None:
        """タイトルバー・タスクバーの絵（デスクトップのショートカットと同じ「仲」）。無くても動く。"""
        here = Path(__file__).resolve().parent
        try:
            if sys.platform.startswith("win") and (here / "nakayoshi.ico").exists():
                self.tk.iconbitmap(default=str(here / "nakayoshi.ico"))
            elif (here / "nakayoshi.png").exists():
                self._icon_img = tk.PhotoImage(file=str(here / "nakayoshi.png"))
                self.tk.iconphoto(True, self._icon_img)
        except tk.TclError:
            pass

    def make_shortcut(self) -> None:
        """デスクトップに「仲良し君.lnk」（.venv の pythonw.exe -m stoppred gui）を作る。Windows だけ。setup も同じものを作る。"""
        from stoppred.tools.setup_env import make_desktop_shortcut
        try:
            ok, msg = make_desktop_shortcut(self.root_dir, lambda cmd, input_text=None: S.run_hidden(cmd, input_text, 60))
        except Exception as e:  # noqa: BLE001
            ok, msg = False, str(e)
        if ok:
            messagebox.showinfo("仲良し君", f"デスクトップにショートカットを作りました。\n{msg}", parent=self.tk)
        else:
            messagebox.showerror("仲良し君", f"デスクトップにショートカットを作れませんでした。\n{msg}\n"
                                 "（理由は logs/launcher.log にも残っています）", parent=self.tk)

    # ---- 抽出ロイド君・erume とのつながり（stoppred/links.py） ----------------------
    def _links_tick(self) -> None:
        """[links] interval_sec ごとに別スレッドで1回調べる。オフ・最小化中は調べない。"""
        self.links_after = None
        if not self.links_cfg["enabled"]:
            return
        try:
            iconic = self.tk.state() == "iconic"
        except tk.TclError:
            return
        if not iconic:
            self.links_now()
        self.links_after = self.tk.after(int(self.links_cfg["interval_sec"]) * 1000, self._links_tick)

    def links_now(self, detail: bool = False) -> None:
        self.links_detail = self.links_detail or detail
        if self.links_busy:
            return
        self.links_busy = True
        cfg = dict(self.links_cfg)

        def work():
            try:
                res, err = L.check(self.root_dir, cfg), ""
            except Exception as e:  # noqa: BLE001
                res, err = {}, f"{type(e).__name__}: {e}"
            self.links_q.put((res, err))                  # 画面の部品は別スレッドから触らない。時計の1秒ごとの _links_poll が
            #                                              受け取る（ここから self.tk.after を呼ぶとまれに落ちた。KI-18）
        threading.Thread(target=work, daemon=True).start()

    def _links_poll(self) -> None:
        try:
            res, err = self.links_q.get_nowait()
        except queue.Empty:
            return
        self._links_done(res, err)

    def _links_done(self, res: dict[str, L.LinkState], err: str) -> None:
        self.links_busy = False
        detail, self.links_detail = self.links_detail, False
        if err:
            for lb in self.links_labels.values():
                lb.configure(text="つながりを確かめられない", fg=LINK_FG["missing"])
            if detail:
                messagebox.showerror("仲良し君", f"つながりを確かめられませんでした:\n{err}", parent=self.tk)
            return
        prev = self.links_res
        self.links_res = res
        self._links_text()
        sig = L.summary(res)
        if sig != self.links_sig:                        # 変わったときだけ状況モニターに書く
            self.monitor.set("links", sig)
            for k, v in res.items():
                old = prev.get(k)
                if old is None or old.state != v.state:
                    self.monitor.event("link", peer=k, direction=v.direction, state=v.state, pids=v.pids)
            self.links_sig = sig
        if detail:
            text = "\n".join(line for v in res.values() for line in [*v.lines(), ""]).rstrip()
            messagebox.showinfo("仲良し君 — 抽出ロイド君・erume とのつながり",
                                text + f"\n\n{self.links_cfg['interval_sec']} 秒ごとに確かめています（表示 → つながりを上に出す で切り替え）。",
                                parent=self.tk)

    def _links_text(self) -> None:
        for key, lb in self.links_labels.items():
            v = self.links_res.get(key)
            arrow = "in ←" if L.DIRECTION[key] == "in" else "out →"
            if v is None:
                lb.configure(text=f"{arrow} {L.TITLE[key]} …", fg=LINK_FG["ready"])
                continue
            mark = {"session": "●", "ready": "○", "off": "－", "missing": "✗"}[v.state]
            word = {"session": "接続中", "ready": "未接続", "off": "使わない", "missing": "フォルダ無し"}[v.state]
            lb.configure(text=f"{arrow} {v.title} {mark} {word}", fg=LINK_FG[v.state])

    def _links_tip(self, key: str) -> str:
        v = self.links_res.get(key)
        if v is None:
            return f"{L.TITLE[key]}: {L.DIRECTION_TEXT[L.DIRECTION[key]]}。確かめている最中です。"
        return "\n".join(s.strip() for s in v.lines()) + "\n（押すと今すぐ確かめて詳しく出します）"

    def _links_toggled(self) -> None:
        on = bool(self.links_var.get())
        try:
            C.save_control(self.root_dir, {"links": {"enabled": on}})
        except OSError as e:
            messagebox.showerror("仲良し君", f"設定を保存できませんでした:\n{e}", parent=self.tk)
        self._links_reload()

    def _links_reload(self) -> None:
        self.links_cfg = L.links_config(self.root_dir)
        self.links_var.set(bool(self.links_cfg["enabled"]))
        if self.links_after:
            self.tk.after_cancel(self.links_after)
            self.links_after = None
        if self.links_cfg["enabled"]:
            self.links_box.pack(side="right", padx=(0, 18))
            self._links_tick()
        else:
            self.links_box.pack_forget()
            if self.links_sig is not None:
                self.monitor.set("links", None)
                self.links_sig = None
            self.links_res = {}
            self._links_text()

    def on_close(self) -> None:
        if self.runner.running:
            if not messagebox.askyesno("仲良し君", "処理が動いています。止めて閉じますか？", parent=self.tk):
                return
            self.runner.stop()
        self.zoom.flush()
        self._save_layout()
        if self.appmon is not None:
            self.appmon.close()
        self.tk.destroy()


def _windows_dpi() -> None:
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)        # 文字がぼやけないように
        except Exception:  # noqa: BLE001
            ctypes.windll.user32.SetProcessDPIAware()
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("nakayoshikun.gui")
    except Exception:  # noqa: BLE001
        pass


def run(root: str | Path | None = None, start_date: str | None = None) -> int:
    from stoppred.api import ROOT
    root_dir = Path(root).resolve() if root else ROOT
    # どこから開いても（main.bat・デスクトップの「仲良し君」・start_all.bat・main.sh）同じロックと記録 logs/run/gui.json を持つ。
    # 2つ目は開かず、開いている方を前に出す（KI-15）。stop_all.bat はこの記録で画面を見つけて閉じる。
    reg = None
    try:
        from stoppred.tools.launcher import register_self
        reg, other = register_self(root_dir, "gui")
    except Exception:  # noqa: BLE001  記録が書けなくても画面は開く（二重起動防止だけ効かない）
        other = None
    if reg is None and other is not None:
        return _already_open(root_dir, other)
    if reg is not None and not os.environ.get("NAKAYOSHI_TRIO"):
        # main.bat・デスクトップの「仲良し君」から開いたときも、抽出ロイド君・erume を一緒に起動する（[trio]）。
        # 別のプロセスで流すので画面は待たない。start_all.bat・一緒に起動から開いたときは、もう済んでいるので流さない
        try:
            from stoppred import trio
            trio.spawn_background(root_dir, "nakayoshi")
        except Exception:  # noqa: BLE001  一緒に起動できなくても画面は開く
            pass
    if platform.system() == "Windows":
        _windows_dpi()
    try:
        app = App(root_dir, start_date)
        app.tk.mainloop()
        return 0
    except Exception:  # noqa: BLE001  画面なし（pythonw）で開いたときも原因が残るように
        msg = traceback.format_exc()
        try:
            (root_dir / "out").mkdir(exist_ok=True)
            with open(root_dir / "out" / "gui_error.log", "a", encoding="utf-8") as f:
                f.write(f"===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{msg}\n")
        except OSError:
            pass
        try:
            messagebox.showerror("仲良し君", f"メイン画面を開けませんでした。\n\n{msg[-1500:]}")
        except Exception:  # noqa: BLE001
            print(msg, file=sys.stderr)
        return 1
    finally:
        if reg is not None:
            reg.release()


def _already_open(root_dir: Path, other) -> int:
    """メイン画面はもう開いている。開いている方に前へ出てもらい、3秒で応えなければ理由を出す。"""
    from stoppred import control as C
    C.request_raise(root_dir)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 3:
        if not C.raise_path(root_dir).exists():
            return 0                                     # 前に出た
        time.sleep(0.2)
    C.take_raise(root_dir)
    pid = getattr(other, "pid", 0) or "不明"
    msg = (f"メイン画面はもう開いています（PID {pid}）。2つ目は開きません。\n\n"
           "見当たらないときは、stop_all.bat をダブルクリックして閉じてから開き直してください。")
    try:
        messagebox.showinfo("仲良し君", msg)
    except Exception:  # noqa: BLE001
        print(msg, file=sys.stderr)
    return 0
