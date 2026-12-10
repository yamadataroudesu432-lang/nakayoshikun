"""メイン画面そのもの（tkinter）。中身を集めるのは state.py、ここは並べて描くだけ。

  上:   日付（◀ ▶ 今日）・パターン
  左:   日付の一覧（入力 _READY・予想 _DONE・答え合わせ _JUDGED の印）
  右上: 状態のカード4枚（入力データ・予想・答え合わせ・自動実行）
  右中: 操作ボタン（朝・夜・保守）。押すと `python -m stoppred …` を別プロセスで流す
  右下: タブ（提供スペースの見本・予想の一覧・実行ログ・run.log・入力ファイル・画像・自動実行の記録）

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
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from stoppred.gui import state as S

NAVY = "#203864"
RED = "#FF0000"
BLUE = "#0000FF"
GRID = "#8C8C8C"
OK_FG = "#137333"
WARN_FG = "#B06000"
NG_FG = "#C5221F"
DIM_FG = "#6B6B6B"
MARK_FG = {"◎": "#C00000", "☆": "#C07000", "〇": "#00873C", "×": "#7F7F7F", "－": "#7F7F7F"}
UP_BG = "#FDEDED"
DOWN_BG = "#EAF0FB"

UI_FONTS = ["Yu Gothic UI", "Meiryo UI", "Meiryo", "Hiragino Sans", "Hiragino Kaku Gothic ProN",
            "Noto Sans CJK JP", "Noto Sans JP", "IPAPGothic", "IPAGothic", "TakaoPGothic"]
MONO_FONTS = ["BIZ UDGothic", "MS Gothic", "Osaka", "Noto Sans Mono CJK JP", "IPAGothic", "Menlo",
              "Consolas", "DejaVu Sans Mono"]

PREVIEW_PREDICT = [("日付", 1.55, "c"), ("予想", 1.0, "c"), ("コード", 1.5, "c"), ("銘柄名", 3.85, "w"),
                   ("前日終値", 2.05, "e")]
PREVIEW_JUDGE = [("日付", 1.8, "c"), ("予想", 1.17, "c"), ("コード", 1.72, "c"), ("銘柄名", 4.43, "w"),
                 ("前日終値", 2.38, "e"), ("的中", 1.18, "c"), ("騰落率", 1.67, "e"), ("備考", 3.6, "w")]
FOOTNOTE = ["＊〇は予想が的中した場合を指します。◎は大引けの時点でストップ高、ストップ安になっていた銘柄に適用されます"
            "（場中に制限が解除されていても◎）。",
            "☆は場中に一時的にストップ高、ストップ安になり、制限が解除されたまま引けた銘柄です。"]

LIST_COLS = [("direction", "方向", 46, "center"), ("rank", "順位", 40, "e"), ("code", "コード", 56, "center"),
             ("name", "銘柄名", 170, "w"), ("base", "基準値段", 76, "e"), ("stop", "ストップ値段", 86, "e"),
             ("pts", "PTS値段", 76, "e"), ("pts_value", "PTS代金", 88, "e"), ("r", "r", 56, "e"),
             ("conditions", "条件", 56, "center"), ("confidence", "確度", 40, "center"),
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
        self.proc = None
        self.q.put(("job_done", title, codes, self.cancelled))


# ---------------------------------------------------------------------------
# 画面
# ---------------------------------------------------------------------------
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
        self.frame.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(120, e.width - 24)))

    def set(self, main: str, color: str, detail: str) -> None:
        self.main.configure(text=main, fg=color)
        self.detail.configure(text=detail)


class App:
    def __init__(self, root_dir: Path, start_date: str | None = None):
        self.root_dir = root_dir
        self.tk = tk.Tk()
        self.tk.title(f"仲良し君 メイン画面 — {root_dir}")
        self.scale = max(1.0, self.tk.winfo_fpixels("1i") / 96.0)
        sw, sh = self.tk.winfo_screenwidth(), self.tk.winfo_screenheight()
        w, h = min(int(1360 * self.scale), sw - 40), min(int(860 * self.scale), sh - 80)
        self.tk.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.tk.minsize(min(int(980 * self.scale), sw - 40), min(int(560 * self.scale), sh - 80))
        self._fonts()
        self._style()

        self.cal = S.load_calendar(root_dir)
        self.strats = S.strategies(root_dir)
        self.cfg = S.gui_config(root_dir)
        self.day = self._parse(start_date) or S.default_target(self.cal)
        self.runner = Runner(root_dir)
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

        self._menu()
        self._header()
        self._toolbar()
        self._statusbar()                                # 先に下へ置く（窓が小さくても消えないように）
        body = ttk.Panedwindow(self.tk, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self._left(body)
        self._right(body)

        self.tk.protocol("WM_DELETE_WINDOW", self.on_close)
        self.tk.after(50, lambda: self.refresh(force=True))
        self.tk.after(300, self.check_schedule)
        self.tk.after(100, self._poll_queue)
        self.tk.after(4000, self._tick)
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
        self.fonts = {
            "base": (ui, 10), "small": (ui, 9), "bold": (ui, 10, "bold"), "card": (ui, 13, "bold"),
            "title": (ui, 16, "bold"), "sub": (ui, 10), "big": (ui, 11, "bold"), "mono": (mono, 10),
        }

    def _style(self) -> None:
        st = ttk.Style(self.tk)
        if sys.platform.startswith("linux") and "clam" in st.theme_names():
            st.theme_use("clam")
        lh = tkfont.Font(self.tk, font=self.fonts["base"]).metrics("linespace")
        st.configure("Treeview", rowheight=lh + 8)
        st.configure("Treeview.Heading", font=self.fonts["bold"])
        st.configure("Big.TButton", font=self.fonts["big"], padding=(10, 6))
        st.configure("Op.TButton", padding=(8, 4))
        st.configure("Stop.TButton", foreground=NG_FG, font=self.fonts["bold"])
        st.configure("Note.TLabel", foreground=DIM_FG, font=self.fonts["small"])
        st.configure("TNotebook.Tab", padding=(12, 4))

    # ---- 部品 ------------------------------------------------------------
    def _menu(self) -> None:
        m = tk.Menu(self.tk)
        f = tk.Menu(m, tearoff=False)
        f.add_command(label="仲良し君のフォルダを開く", command=lambda: self.open(self.root_dir))
        f.add_command(label="out フォルダを開く", command=lambda: self.open(self.root_dir / "out", mkdir=True))
        f.add_command(label="data/raw フォルダを開く",
                      command=lambda: self.open(self.root_dir / "data" / "raw", mkdir=True))
        f.add_command(label="config フォルダを開く（設定）", command=lambda: self.open(self.root_dir / "config"))
        f.add_separator()
        f.add_command(label="閉じる", command=self.on_close)
        m.add_cascade(label="ファイル", menu=f)
        t = tk.Menu(m, tearoff=False)
        t.add_command(label="セットアップ（自動実行の登録し直しなど）", command=lambda: self.run_job("setup"))
        t.add_command(label="自動実行を消す", command=lambda: self.run_job("unschedule"))
        t.add_command(label="自動実行の登録状況を確認", command=self.check_schedule)
        t.add_separator()
        t.add_command(label="休場日カレンダー更新（足りない年を足す）", command=lambda: self.run_job("calendar"))
        t.add_command(label="休場日カレンダーを作り直す", command=lambda: self.run_job("calendar_refresh"))
        t.add_command(label="休場日カレンダーの確認（書き込まない）", command=lambda: self.run_job("calendar_check"))
        t.add_separator()
        t.add_command(label="入力の検査（check-layout）", command=lambda: self.run_job("check_layout"))
        t.add_command(label="バックテスト（直近20営業日）", command=lambda: self.run_job("backtest"))
        t.add_command(label="較正（到達率表の更新案）", command=lambda: self.run_job("calibrate"))
        if sys.platform.startswith("win"):
            t.add_separator()
            t.add_command(label="デスクトップにメイン画面のショートカットを作る", command=self.make_shortcut)
        m.add_cascade(label="ツール", menu=t)
        h = tk.Menu(m, tearoff=False)
        h.add_command(label="取扱説明書（ブラウザ）", command=lambda: self.open(self.root_dir / "docs" / "manual" / "index.html"))
        h.add_command(label="README", command=lambda: self.open(self.root_dir / "README.md"))
        h.add_command(label="終了コードの意味", command=self.show_exit_codes)
        m.add_cascade(label="ヘルプ", menu=h)
        self.tk.configure(menu=m)

    def _header(self) -> None:
        hd = tk.Frame(self.tk, bg=NAVY, padx=14, pady=8)
        hd.pack(fill="x")
        tk.Label(hd, text="仲良し君", bg=NAVY, fg="white", font=self.fonts["title"]).pack(side="left")
        tk.Label(hd, text="　翌営業日のストップ高・ストップ安予想　メイン画面", bg=NAVY, fg="#DDE3EE",
                 font=self.fonts["sub"]).pack(side="left", pady=(4, 0))
        self.clock = tk.Label(hd, text="", bg=NAVY, fg="white", font=self.fonts["sub"])
        self.clock.pack(side="right")

    def _toolbar(self) -> None:
        tb = ttk.Frame(self.tk, padding=(10, 8, 10, 6))
        tb.pack(fill="x")
        ttk.Label(tb, text="日付", font=self.fonts["bold"]).pack(side="left")
        ttk.Button(tb, text="◀", width=3, command=lambda: self.move(-1)).pack(side="left", padx=(6, 0))
        self.date_var = tk.StringVar(value=self.day.isoformat())
        e = ttk.Entry(tb, textvariable=self.date_var, width=11, font=self.fonts["big"], justify="center")
        e.pack(side="left", padx=2)
        e.bind("<Return>", lambda _e: self.set_day_from_entry())
        e.bind("<FocusOut>", lambda _e: self.set_day_from_entry())
        ttk.Button(tb, text="▶", width=3, command=lambda: self.move(1)).pack(side="left")
        ttk.Button(tb, text="今日", command=self.go_today).pack(side="left", padx=(6, 0))
        self.day_note = ttk.Label(tb, text="", font=self.fonts["bold"])
        self.day_note.pack(side="left", padx=10)
        ttk.Button(tb, text="表示を更新", command=lambda: self.refresh(force=True)).pack(side="right")
        names = [s.name for s in self.strats]
        self.strategy_var = tk.StringVar(value=names[0])
        cb = ttk.Combobox(tb, textvariable=self.strategy_var, values=names, state="readonly", width=16)
        cb.pack(side="right", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh(force=True))
        ttk.Label(tb, text="予想パターン").pack(side="right")

    def _left(self, body: ttk.Panedwindow) -> None:
        lf = ttk.Labelframe(body, text="日付の一覧", padding=4)
        body.add(lf, weight=0)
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
        tv.bind("<<TreeviewSelect>>", self.on_tree_select)
        self.tree = tv

    def _right(self, body: ttk.Panedwindow) -> None:
        rf = ttk.Frame(body)
        body.add(rf, weight=1)
        cards = ttk.Frame(rf)
        cards.pack(fill="x", pady=(0, 6))
        self.card_raw = Card(cards, "入力データ（data/raw/日付/）", self.fonts)
        self.card_pred = Card(cards, "予想（out/日付/パターン/）", self.fonts)
        self.card_judge = Card(cards, "答え合わせ", self.fonts)
        self.card_auto = Card(cards, "毎日の自動実行", self.fonts)
        for i, c in enumerate((self.card_raw, self.card_pred, self.card_judge, self.card_auto)):
            c.frame.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            cards.columnconfigure(i, weight=1, uniform="card")
        self._ops(rf)
        self._tabs(rf)

    def _ops(self, parent: ttk.Frame) -> None:
        self.ops_frame = ttk.Labelframe(parent, text="操作", padding=(8, 4))
        lf = self.ops_frame
        lf.pack(fill="x", pady=(0, 6))
        self.buttons: list[ttk.Button] = []

        def btn(row: int, col: int, text: str, kind: str, style: str = "Op.TButton") -> None:
            b = ttk.Button(lf, text=text, style=style, command=lambda: self.run_job(kind))
            b.grid(row=row, column=col, sticky="ew", padx=3, pady=3)
            self.buttons.append(b)

        ttk.Label(lf, text="朝", font=self.fonts["bold"]).grid(row=0, column=0, sticky="w", padx=(0, 4))
        btn(0, 1, "① 入力を集める", "collect")
        btn(0, 2, "② 予想する", "predict")
        btn(0, 3, "朝の処理をまとめて（①→②）", "morning", "Big.TButton")
        ttk.Label(lf, text="夜", font=self.fonts["bold"]).grid(row=1, column=0, sticky="w", padx=(0, 4))
        btn(1, 1, "③ 答え合わせの入力を集める", "collect_judge")
        btn(1, 2, "④ 答え合わせ", "judge")
        btn(1, 3, "夜の処理をまとめて（③→④）", "evening", "Big.TButton")
        ttk.Label(lf, text="保守", font=self.fonts["bold"]).grid(row=2, column=0, sticky="w", padx=(0, 4))
        mf = ttk.Frame(lf)
        mf.grid(row=2, column=1, columnspan=3, sticky="ew")
        for text, kind in (("較正（更新案）", "calibrate"), ("休場日カレンダー更新", "calendar"),
                           ("入力の検査", "check_layout"), ("セットアップ", "setup")):
            b = ttk.Button(mf, text=text, style="Op.TButton", command=lambda k=kind: self.run_job(k))
            b.pack(side="left", padx=3, pady=3, fill="x", expand=True)
            self.buttons.append(b)

        opt = ttk.Frame(lf)
        opt.grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.dry_var = tk.BooleanVar(value=False)
        self.strict_var = tk.BooleanVar(value=False)
        self.force_var = tk.BooleanVar(value=False)
        self.wait_var = tk.StringVar(value="0")
        ttk.Checkbutton(opt, text="試し実行（ファイルを書かない）", variable=self.dry_var).pack(side="left")
        ttk.Checkbutton(opt, text="警告も停止扱い", variable=self.strict_var).pack(side="left", padx=(10, 0))
        ttk.Checkbutton(opt, text="手で置いたフォルダも集め直す", variable=self.force_var).pack(side="left", padx=(10, 0))
        ttk.Label(opt, text="取得が終わっていなければ最大").pack(side="left", padx=(12, 2))
        ttk.Spinbox(opt, from_=0, to=240, increment=10, textvariable=self.wait_var, width=5).pack(side="left")
        ttk.Label(opt, text="分待つ").pack(side="left", padx=(2, 0))

        side = ttk.Frame(lf)
        side.grid(row=0, column=4, rowspan=4, sticky="nsew", padx=(14, 0))
        self.stop_btn = ttk.Button(side, text="■ 中止", style="Stop.TButton", command=self.stop_job, state="disabled")
        self.stop_btn.pack(fill="x", pady=(3, 8))
        ttk.Button(side, text="出力フォルダを開く", command=self.open_out).pack(fill="x", pady=2)
        ttk.Button(side, text="入力フォルダを開く", command=self.open_raw).pack(fill="x", pady=2)
        ttk.Button(side, text="Excel で開く", command=self.open_xlsx).pack(fill="x", pady=2)
        for c in (1, 2, 3):
            lf.columnconfigure(c, weight=1, uniform="op")

    def _tabs(self, parent: ttk.Frame) -> None:
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True)
        self.nb = nb

        # 提供スペースの見本
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="提供スペース")
        self.preview_note = ttk.Label(f, text="", style="Note.TLabel")
        self.preview_note.pack(fill="x")
        cf = ttk.Frame(f)
        cf.pack(fill="both", expand=True)
        self.preview = tk.Canvas(cf, bg="#F4F5F7", highlightthickness=0)
        ys = ttk.Scrollbar(cf, orient="vertical", command=self.preview.yview)
        self.preview.configure(yscrollcommand=ys.set)
        self.preview.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.preview.bind("<Configure>", lambda _e: self.draw_preview())
        self._wheel(self.preview)
        self.tab_preview = f

        # 予想の一覧
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="予想の一覧")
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
        self.list = tv

        # 実行ログ
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="実行ログ")
        self.log = self._text(f)
        self.tab_log = f

        # run.log
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="run.log")
        self.runlog_note = ttk.Label(f, text="", style="Note.TLabel")
        self.runlog_note.pack(fill="x")
        self.runlog = self._text(f)

        # 入力ファイル
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="入力ファイル")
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
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="画像")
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
        f = ttk.Frame(nb, padding=4)
        nb.add(f, text="自動実行の記録")
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        ttk.Button(bar, text="登録状況を確認", command=self.check_schedule).pack(side="left")
        ttk.Button(bar, text="daily.log を開く",
                   command=lambda: self.open(self.root_dir / "out" / "daily.log")).pack(side="left", padx=4)
        ttk.Button(bar, text="setup.log を開く",
                   command=lambda: self.open(self.root_dir / "out" / "setup.log")).pack(side="left")
        self.auto_text = self._text(f)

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

    def set_day(self, d: date) -> None:
        self.day = d
        self.date_var.set(d.isoformat())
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
        self.set_day(S.default_target(self.cal))

    @property
    def strategy(self) -> str:
        return self.strategy_var.get() or "stop_next_day"

    def _horizon(self) -> int:
        return next((s.horizon_days for s in self.strats if s.name == self.strategy), 1)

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
        self.tk.after(1000, self._clock)

    def refresh(self, force: bool = False) -> None:
        root, d, st = self.root_dir, self.day, self.strategy
        if force:
            self.cal = S.load_calendar(root)
            self.sig = {}
        note = S.calendar_note(self.cal, d)
        self.day_note.configure(text=f"{S.fmt_date(d)}" + (f"　{note}" if note else ""),
                                foreground=WARN_FG if note else "")
        self.ops_frame.configure(text=f"操作（{S.fmt_date(d)}・{st}）")

        rows = S.list_dates(root, st, extra=(d, S.default_target(self.cal)))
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
            self.view = S.view_rows(out)
            self._cards(raw, out)
            self.draw_preview()
            self._fill_list()
            self._fill_files(raw)
            self._fill_images()
        self._fill_runlog(out)
        self._fill_auto()

    def _fill_tree(self, rows: list[S.DateRow]) -> None:
        self._tree_lock = True
        try:
            tv = self.tree
            tv.delete(*tv.get_children())
            today = S.default_target(self.cal)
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
            self.card_raw.set("－ まだ無い", DIM_FG, "朝の「① 入力を集める」で抽出ロイド君の取得から作る。"
                                                  "手で置くときは最後に _READY を置く")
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
                self.card_raw.set("✓ _READY あり", OK_FG, "\n".join(lines))
            else:
                self.card_raw.set("⚠ _READY が無い", WARN_FG, "\n".join(lines + ["predict は終了コード1で止まる"]))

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
            if code:
                lines.insert(0, f"終了コード {code}: {S.exit_text(code)}")
                self.card_pred.set("⚠ 予想あり（_DONE）", WARN_FG, "\n".join(lines))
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
                               f"自動実行は平日 {S.schedule_times(self.root_dir)['predict']}。今すぐなら「② 予想する」")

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
                                                      "今すぐなら「夜の処理をまとめて」")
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
                msg += "\n\n「朝の処理をまとめて」か「② 予想する」で作れます"
            c.create_text(cw / 2, 80, text=msg, font=self.fonts["big"], fill=DIM_FG, justify="center",
                          width=cw - 40)
            c.configure(scrollregion=(0, 0, cw, 200))
            self.preview_note.configure(text="")
            return
        src = (out.judge if judged else out.predict) if out else {}
        made = S.iso_time((src or {}).get("generated_at"))
        self.preview_note.configure(
            text=f"{'的中記録' if judged else '予想'}の提供スペースと同じ並びの見本（{self.strategy}・作成 {made}）。"
                 "配信する画像そのものは erume が作ります。")

        cols = PREVIEW_JUDGE if judged else PREVIEW_PREDICT
        W = max(cw - 2 * pad, 560)
        total = sum(w for _, w, _ in cols)
        xs = [pad]
        for _, w, _ in cols:
            xs.append(xs[-1] + W * w / total)
        # 文字の大きさ（画素）は幅に合わせる。高 DPI の画面でも同じ見え方になるよう、論理の幅で決めて倍率を掛ける
        fs = int(max(11, min(22, W / self.scale / (78 if judged else 52))) * self.scale)
        f_cell = tkfont.Font(c, family=self.ui_family, size=-fs)
        f_head = tkfont.Font(c, family=self.ui_family, size=-int(fs * 1.25), weight="bold")
        f_block = tkfont.Font(c, family=self.ui_family, size=-int(fs * 1.5), weight="bold")
        f_note = tkfont.Font(c, family=self.ui_family, size=-max(int(10 * self.scale), int(fs * 0.72)))
        self._preview_fonts = (f_cell, f_head, f_block, f_note)        # 描き終わるまで消さない
        row_h = int(fs * 1.85)
        head_h = int(row_h * 1.3)
        y = pad
        day_txt = self.day.strftime("%Y/%m/%d")
        for direction, title, color in (("up", "上昇", RED), ("down", "下落", BLUE)):
            g = sorted((r for r in rows if r["direction"] == direction), key=lambda r: int(r.get("rank") or 0))
            if not g:
                continue
            for i, (name, _, _) in enumerate(cols):
                c.create_rectangle(xs[i], y, xs[i + 1], y + head_h, fill=NAVY, outline=GRID)
                c.create_text((xs[i] + xs[i + 1]) / 2, y + head_h / 2, text=name, fill="white", font=f_head)
            y += head_h
            top = y
            for r in g:
                vals = self._preview_values(r, judged)
                for i, (_, _, anchor) in enumerate(cols):
                    if i < 2:
                        continue
                    x0, x1 = xs[i], xs[i + 1]
                    c.create_rectangle(x0, y, x1, y + row_h, fill="white", outline=GRID)
                    text, fg = vals[i]
                    text = self._fit(f_cell, text, x1 - x0 - 12)
                    if anchor == "c":
                        c.create_text((x0 + x1) / 2, y + row_h / 2, text=text, font=f_cell, fill=fg)
                    elif anchor == "e":
                        c.create_text(x1 - 6, y + row_h / 2, text=text, font=f_cell, fill=fg, anchor="e")
                    else:
                        c.create_text(x0 + 6, y + row_h / 2, text=text, font=f_cell, fill=fg, anchor="w")
                y += row_h
            c.create_rectangle(xs[0], top, xs[1], y, fill="white", outline=GRID)
            c.create_text((xs[0] + xs[1]) / 2, (top + y) / 2, text=day_txt, font=f_cell)
            c.create_rectangle(xs[1], top, xs[2], y, fill=color, outline=GRID)
            c.create_text((xs[1] + xs[2]) / 2, (top + y) / 2, text=title, font=f_block, fill="white")
        if judged:
            lines = [self._fit(f_note, s, W - 16) for s in FOOTNOTE]
            lh = f_note.metrics("linespace")
            h = lh * len(lines) + 12
            c.create_rectangle(xs[0], y, xs[-1], y + h, fill="white", outline=GRID)
            for i, s in enumerate(lines):
                c.create_text(xs[0] + 8, y + 6 + lh * i, text=s, font=f_note, anchor="nw")
            y += h
        c.configure(scrollregion=(0, 0, cw, y + pad))

    def _preview_values(self, r: dict[str, Any], judged: bool) -> list[tuple[str, str]]:
        prev = r.get("prev_close") if judged and r.get("prev_close") is not None else r.get("base")
        name_fg = DIM_FG if r.get("reference") else "black"
        vals = [("", "black"), ("", "black"), (str(r.get("code", "")), "black"), (S.display_name(r), name_fg),
                (S.fmt_price(prev), "black")]
        if judged:
            mark = str(r.get("mark") or "")
            ret = r.get("return")
            try:
                fret = float(ret)
            except (TypeError, ValueError):
                fret = 0.0
            vals += [(mark, MARK_FG.get(mark, "black")),
                     (S.fmt_pct(ret), "#C00000" if fret > 0 else ("#0070C0" if fret < 0 else "black")),
                     (S.remark(r), "black")]
        return vals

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
            lines.append("  collect.json が無い（手で置いたフォルダか、まだ「① 入力を集める」を流していない）")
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
                         force=self.force_var.get())

    def run_job(self, kind: str) -> None:
        if self.runner.running:
            messagebox.showinfo("仲良し君", "いま別の処理が動いています。終わってから押してください。", parent=self.tk)
            return
        self.set_day_from_entry()
        title = S.JOB_TITLES.get(kind, kind)
        confirm = {
            "setup": "セットアップを流します（フォルダ・休場日カレンダー・抽出ロイド君の場所・毎日の自動実行の登録し直し・"
                     "動作確認）。\nライブラリの入れ直しが要るときは、この画面を閉じて setup.bat をダブルクリックしてください。\n\n続けますか？",
            "unschedule": "毎日の自動実行（予想・答え合わせ・較正）の登録を消します。\n\n続けますか？",
            "calendar_refresh": "今年と来年の休場日を作り直します（手で足した臨時休場は消えます）。\n\n続けますか？",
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
        self.job_title = f"{title}（{self.day.isoformat()}）"
        self.job_kinds = {kind}
        self.job_started = datetime.now()
        self.append_log("")
        self.append_log(f"===== {S.jst_now():%Y-%m-%d %H:%M:%S}　{self.job_title} =====", "head")
        self.nb.select(self.tab_log)
        for b in self.buttons:
            b.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.progress.start(12)
        self.runner.start(self.job_title, steps)

    def stop_job(self) -> None:
        if self.runner.running:
            self.append_log("■ 中止しました（いま流れているコマンドを止め、残りは流しません）", "warn")
            self.runner.stop()

    def _poll_queue(self) -> None:
        try:
            for _ in range(500):
                msg = self.runner.q.get_nowait()
                kind = msg[0]
                if kind == "line":
                    self.append_log(msg[1])
                elif kind == "step":
                    st: S.Step = msg[1]
                    self.append_log(f"▶ {st.label}: {S.shown_command(st)}", "head")
                elif kind == "step_done":
                    st, code = msg[1], msg[2]
                    self._step_done(st, code)
                elif kind == "job_done":
                    self._job_done(msg[1], msg[2], msg[3])
                elif kind == "schedule":
                    self.sched_lines = msg[1]
                    self.sig.pop("auto", None)
                    self._fill_auto()
        except queue.Empty:
            pass
        self.tk.after(100, self._poll_queue)

    def _step_done(self, st: S.Step, code: int) -> None:
        cmd = st.args[0]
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
        worst = max((c for _, c in codes), default=0)
        if cancelled:
            self.status.configure(text=f"中止: {title}")
        else:
            self.status.configure(text=f"終わった: {title}（最大の終了コード {worst}）　{S.jst_now():%H:%M:%S}")
        self.append_log(f"===== 終わり: {title} =====", "head")
        if any(k in self.job_kinds for k in ("setup", "unschedule")):
            self.check_schedule()
        self.strats = S.strategies(self.root_dir)
        self.cfg = S.gui_config(self.root_dir)
        self.refresh(force=True)
        if not cancelled and worst in (0, 4) and self.job_kinds & {"predict", "morning", "judge", "evening"} \
                and not self.dry_var.get() and self.view[0]:
            self.nb.select(self.tab_preview)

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

    def show_exit_codes(self) -> None:
        text = "\n".join(f"{k}: {v}" + (f"\n    → {S.EXIT_TODO[k]}" if k in S.EXIT_TODO else "")
                         for k, v in S.EXIT_TEXT.items())
        messagebox.showinfo("終了コードの意味", text, parent=self.tk)

    def make_shortcut(self) -> None:
        """デスクトップに「仲良し君.lnk」（.venv の pythonw.exe -m stoppred gui）を作る。Windows だけ。"""
        import base64
        pyw = self.root_dir / ".venv" / "Scripts" / "pythonw.exe"
        target = pyw if pyw.exists() else Path(sys.executable)
        q = lambda s: "'" + str(s).replace("'", "''") + "'"   # noqa: E731
        ps = ("$d=[Environment]::GetFolderPath('Desktop');"
              "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d '仲良し君.lnk'));"
              f"$s.TargetPath={q(target)};$s.Arguments='-m stoppred gui';$s.WorkingDirectory={q(self.root_dir)};"
              "$s.Description='仲良し君 メイン画面';$s.Save();Write-Output (Join-Path $d '仲良し君.lnk')")
        enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        try:
            p = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc], capture_output=True,
                               timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ok = p.returncode == 0
            msg = (p.stdout or p.stderr or b"").decode("utf-8", errors="replace").strip() or \
                (p.stdout or p.stderr or b"").decode("cp932", errors="replace").strip()
        except Exception as e:  # noqa: BLE001
            ok, msg = False, str(e)
        if ok:
            messagebox.showinfo("仲良し君", f"デスクトップにショートカットを作りました。\n{msg}", parent=self.tk)
        else:
            messagebox.showerror("仲良し君", f"作れませんでした。\n{msg}", parent=self.tk)

    def on_close(self) -> None:
        if self.runner.running:
            if not messagebox.askyesno("仲良し君", "処理が動いています。止めて閉じますか？", parent=self.tk):
                return
            self.runner.stop()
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
