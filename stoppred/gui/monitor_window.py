"""3アプリの見守りモニター（画面）: 抽出ロイド君・仲良し君・erume を、ロボットのアニメで見守る窓。

  ・アプリごとに1本の道。ロボットは進み具合（％）の位置まで歩き、終わりが近いと走り、再試行・警告・進まないときは
    あわて（汗をかいて小刻みにゆれる）、エラーは赤い吹き出しで知らせる。止まっているときは座って眠る。終わると跳ねる。
  ・道の上に「45%  54/120  あと約3分」、下にいまの手順・銘柄。右の欄に各アプリの今の設定（オン／オフ・時刻）。
  ・下の段: デモ（模擬データ）・いつも手前・なめらかさ（こま数）・調べる間隔・メイン画面と一緒に開く。変えると
    config/control.local.toml の [appmonitor] に残る。
  ・ロボットは図形だけで描くこのアプリのオリジナル（画像ファイルを使わない）。

軽さ（「一番重くならない設計」）:
  - 図形は窓を開いたときに1回だけ作り、こまごとに座標と色を変えるだけ（作り直さない）。既定 8 こま／秒。
  - 様子を読むのは別スレッドで poll_sec（既定 2 秒）ごと。読むのは変わったファイルだけ（stoppred/appwatch.py）。
  - 窓が最小化・隠れている間はアニメも読み込みも止め、1 秒に1回「見えるようになったか」を見るだけ。
  - 別スレッドから tkinter に触らない（queue に置いて画面側で拾う）。
"""
from __future__ import annotations

import math
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any, Callable

from stoppred import appwatch as A

LANE_H = 165
CANVAS_W = 800
X0, X1 = 190, CANVAS_W - 70
BUB_W = 250                     # 吹き出しの文字の折り返し幅
BODY = {"extractor": "#E8833A", "nakayoshi": "#3A9D5D", "erume": "#8A5CC8"}
DARK = {"extractor": "#9C4F15", "nakayoshi": "#1F6638", "erume": "#563185"}
LANE_BG = {"extractor": "#FFF6EE", "nakayoshi": "#F1FAF3", "erume": "#F6F1FC"}
CHIP = {"off": "#8C8C8C", "idle": "#4F7CAC", "work": "#C98A00", "run": "#D9601A", "panic": "#C2185B",
        "error": "#B3261E", "done": "#2E7D32"}
NAVY = "#1F3A5F"


def _lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


class Robot:
    """1台のロボット（図形の集まり）。pose() で座標と色だけを変える。"""

    def __init__(self, cv: tk.Canvas, key: str, ground: float) -> None:
        self.cv, self.key, self.gy = cv, key, ground
        c, d = BODY[key], DARK[key]
        mk = cv.create_line
        self.leg_l = mk(0, 0, 0, 0, width=5, capstyle="round", fill=d)
        self.leg_r = mk(0, 0, 0, 0, width=5, capstyle="round", fill=d)
        self.arm_b = mk(0, 0, 0, 0, width=4, capstyle="round", fill=d)
        self.body = cv.create_rectangle(0, 0, 0, 0, fill=c, outline=d, width=2)
        self.belly = cv.create_oval(0, 0, 0, 0, fill="#FFE082", outline=d)
        self.arm_f = mk(0, 0, 0, 0, width=4, capstyle="round", fill=d)
        self.ant = mk(0, 0, 0, 0, width=2, fill=d)
        self.ant_ball = cv.create_oval(0, 0, 0, 0, fill="#FF5252", outline=d)
        self.head = cv.create_oval(0, 0, 0, 0, fill="#F5F7FA", outline=d, width=2)
        self.visor = cv.create_oval(0, 0, 0, 0, fill=NAVY, outline="")
        self.eye_l = cv.create_oval(0, 0, 0, 0, fill="#6FF3FF", outline="")
        self.eye_r = cv.create_oval(0, 0, 0, 0, fill="#6FF3FF", outline="")
        self.drop1 = cv.create_oval(0, 0, 0, 0, fill="#64B5F6", outline="", state="hidden")
        self.drop2 = cv.create_oval(0, 0, 0, 0, fill="#64B5F6", outline="", state="hidden")
        self.dust1 = cv.create_oval(0, 0, 0, 0, fill="#D7CCC8", outline="", state="hidden")
        self.dust2 = cv.create_oval(0, 0, 0, 0, fill="#D7CCC8", outline="", state="hidden")
        self.mark = cv.create_text(0, 0, text="", font=("TkDefaultFont", 12, "bold"), fill="#B3261E")

    def pose(self, x: float, state: str, ph: float) -> None:
        """x = 足もとの横位置、ph = 0〜1 を繰り返す歩きの位相。"""
        cv, gy = self.cv, self.gy
        co = cv.coords
        sw = math.sin(ph * 2 * math.pi)
        lean = 0.0
        dy = 0.0
        legs = (0.0, 0.0)
        arm_f = arm_b = (8.0, 14.0)               # 肩から手までの (横, 縦)
        eye_h = 3.5
        eye_fill = "#6FF3FF"
        belly = "#FFE082"
        mark = ""
        drops = dust = False
        sit = 0.0
        if state == "work":
            dy = -abs(sw) * 2
            legs = (sw * 8, -sw * 8)
            arm_f, arm_b = (sw * 9, 13), (-sw * 9, 13)
        elif state == "run":
            lean = 5
            dy = -abs(sw) * 4
            legs = (sw * 13, -sw * 13)
            arm_f, arm_b = (6 + sw * 10, 8), (-6 - sw * 10, 8)
            dust = True
            belly = "#FFB74D"
        elif state == "panic":
            x += math.sin(ph * 6 * math.pi) * 3
            dy = -abs(math.sin(ph * 4 * math.pi)) * 3
            legs = (math.sin(ph * 4 * math.pi) * 6, -math.sin(ph * 4 * math.pi) * 6)
            arm_f = (8 + math.sin(ph * 8 * math.pi) * 5, -16)
            arm_b = (-8 - math.sin(ph * 8 * math.pi) * 5, -16)
            eye_h = 5.5
            drops = True
            mark = "!?"
            belly = "#FF8A65"
        elif state == "error":
            dy = 3
            arm_f, arm_b = (3, 16), (-3, 16)
            eye_h = 1.2
            eye_fill = "#FF5252"
            belly = "#E53935"
            mark = "!"
        elif state == "done":
            dy = -abs(math.sin(ph * 2 * math.pi)) * 12
            arm_f, arm_b = (10, -18), (-10, -18)
            belly = "#81C784"
            mark = "♪"
        elif state == "off":
            sit = 12
            arm_f, arm_b = (6, 10), (-6, 10)
            eye_h = 0.8
            eye_fill = "#90A4AE"
            belly = "#B0BEC5"
            mark = "Zz" if int(ph * 2) % 2 == 0 else "z"
        else:                                   # idle: 立って息をする（ときどきまばたき）
            dy = math.sin(ph * 2 * math.pi) * 1.2
            if ph % 1.0 > 0.93:
                eye_h = 0.8
        hip = gy - 22 + sit + dy
        if sit:
            co(self.leg_l, x - 7, hip, x + 6, gy - 2)
            co(self.leg_r, x + 7, hip, x + 18, gy - 2)
        else:
            co(self.leg_l, x - 7, hip, x - 7 + legs[0], gy)
            co(self.leg_r, x + 7, hip, x + 7 + legs[1], gy)
        top = gy - 50 + sit + dy
        co(self.body, x - 16 + lean * 0.4, top, x + 16 + lean * 0.4, hip + 2)
        co(self.belly, x - 6 + lean * 0.4, top + 9, x + 6 + lean * 0.4, top + 21)
        cv.itemconfigure(self.belly, fill=belly)
        sx = x + lean * 0.4
        co(self.arm_f, sx + 14, top + 8, sx + 14 + arm_f[0], top + 8 + arm_f[1])
        co(self.arm_b, sx - 14, top + 8, sx - 14 + arm_b[0], top + 8 + arm_b[1])
        hx, hy = x + lean, top - 2                      # 頭の下
        co(self.head, hx - 19, hy - 30, hx + 19, hy)
        co(self.visor, hx - 13, hy - 22, hx + 15, hy - 8)
        ex = hx + 2
        co(self.eye_l, ex - 8, hy - 15 - eye_h, ex - 3, hy - 15 + eye_h)
        co(self.eye_r, ex + 4, hy - 15 - eye_h, ex + 9, hy - 15 + eye_h)
        cv.itemconfigure(self.eye_l, fill=eye_fill)
        cv.itemconfigure(self.eye_r, fill=eye_fill)
        tip = (hx + lean * 0.6 + (sw * 2 if state in ("work", "run") else 0), hy - 42)
        co(self.ant, hx, hy - 30, *tip)
        co(self.ant_ball, tip[0] - 3.5, tip[1] - 3.5, tip[0] + 3.5, tip[1] + 3.5)
        blink = (int(ph * 4) % 2 == 0)
        cv.itemconfigure(self.ant_ball, fill=("#FF5252" if state in ("error", "panic") and blink else
                                              "#FFD54F" if state in ("work", "run") and blink else
                                              "#B0BEC5" if state == "off" else "#FF8A80"))
        for it, on in ((self.drop1, drops), (self.drop2, drops)):
            cv.itemconfigure(it, state="normal" if on else "hidden")
        if drops:
            k = (ph * 2) % 1.0
            co(self.drop1, hx - 26, hy - 26 + k * 10, hx - 21, hy - 19 + k * 10)
            co(self.drop2, hx + 22, hy - 30 + k * 8, hx + 27, hy - 23 + k * 8)
        for i, it in enumerate((self.dust1, self.dust2)):
            cv.itemconfigure(it, state="normal" if dust else "hidden")
            if dust:
                k = (ph + i * 0.5) % 1.0
                r = 3 + k * 5
                bx = x - 24 - k * 22
                co(it, bx - r, gy - 4 - r - k * 4, bx + r, gy - 4 + r - k * 4)
        cv.itemconfigure(self.mark, text=mark, fill="#B3261E" if state in ("error", "panic") else
                         "#2E7D32" if state == "done" else "#78909C")
        co(self.mark, hx - 22, hy - 40 - (abs(sw) * 4 if state == "done" else 0))


class Lane:
    """アプリ1つ分の道・ロボット・文字・吹き出し。"""

    def __init__(self, cv: tk.Canvas, key: str, top: float, fam: str) -> None:
        self.cv, self.key, self.top = cv, key, top
        self.gy = top + 120
        cv.create_rectangle(0, top, CANVAS_W, top + LANE_H, fill=LANE_BG[key], outline="#E0E0E0")
        cv.create_text(12, top + 20, text=A.TITLE[key], anchor="w", font=(fam, 14, "bold"), fill=DARK[key])
        cv.create_text(12, top + 43, text=A.ROLE[key], anchor="w", font=(fam, 9), fill="#5F6B7A")
        self.chip = cv.create_rectangle(0, 0, 0, 0, fill=CHIP["off"], outline="")
        self.chip_t = cv.create_text(0, 0, text="", font=(fam, 10, "bold"), fill="white", anchor="w")
        self.prog_t = cv.create_text(CANVAS_W - 12, top + 14, text="", anchor="e", font=(fam, 11, "bold"), fill=NAVY)
        # 道・スタート・ゴール
        cv.create_line(X0 - 30, self.gy, X1 + 40, self.gy, fill="#9E9E9E", width=3)
        for i in range(11):
            xx = X0 + (X1 - X0) * i / 10
            cv.create_line(xx, self.gy + 1, xx, self.gy + 5, fill="#BDBDBD")
        cv.create_text(X0, self.gy + 13, text="スタート", font=(fam, 8), fill="#9E9E9E")
        cv.create_line(X1 + 4, self.gy, X1 + 4, self.gy - 46, fill="#616161", width=2)
        self.flag = cv.create_polygon(X1 + 5, self.gy - 46, X1 + 27, self.gy - 40, X1 + 5, self.gy - 34,
                                      fill="#BDBDBD", outline="")
        cv.create_text(X1 + 4, self.gy + 13, text="ゴール", font=(fam, 8), fill="#9E9E9E")
        # 進み具合の棒
        self.bar_bg = cv.create_rectangle(X0, self.gy + 22, X1, self.gy + 28, fill="#E6E9EF", outline="")
        self.bar = cv.create_rectangle(X0, self.gy + 22, X0, self.gy + 28, fill=BODY[key], outline="")
        self.step_t = cv.create_text(X0, self.gy + 37, text="", anchor="w", font=(fam, 9), fill="#5F6B7A")
        self.robot = Robot(cv, key, self.gy)
        # 吹き出し（ロボットの頭の横。文字を先に置いて大きさを測り、まわりの形を合わせる。しっぽは本体より下に描く）
        self.tail = cv.create_polygon(0, 0, 0, 0, 0, 0, fill="white", outline="#90A4AE", width=1.5)
        self.bub = cv.create_polygon(0, 0, 0, 0, 0, 0, fill="white", outline="#90A4AE", width=1.5, smooth=True)
        self.bub_t = cv.create_text(0, 0, text="", font=(fam, 10), fill=NAVY, width=BUB_W, anchor="w")
        self.x = float(X0)
        self.st = A.AppState(key)
        self.text_sig: tuple = ()

    def set_state(self, st: A.AppState) -> None:
        self.st = st
        cv = self.cv
        label = st.label
        sig = (st.state, A.progress_text(st), st.step, st.message, st.error, tuple(st.detail))
        if sig == self.text_sig:
            return
        self.text_sig = sig
        cv.itemconfigure(self.chip_t, text=label)
        cv.coords(self.chip_t, 12 + 8, self.top + 70)
        bb = cv.bbox(self.chip_t) or (20, self.top + 62, 80, self.top + 78)
        cv.coords(self.chip, bb[0] - 7, bb[1] - 3, bb[2] + 7, bb[3] + 3)
        cv.itemconfigure(self.chip, fill=CHIP.get(st.state, CHIP["off"]))
        cv.itemconfigure(self.prog_t, text=A.progress_text(st))
        cv.itemconfigure(self.step_t, text=" ／ ".join(x for x in ([st.step] if st.step else []) + st.detail[:2]))
        pct = st.pct if st.pct is not None else (100.0 if st.state == "done" else 0.0)
        cv.coords(self.bar, X0, self.gy + 22, X0 + (X1 - X0) * max(0.0, min(100.0, pct)) / 100.0, self.gy + 28)
        cv.itemconfigure(self.bar, fill=CHIP["error"] if st.state == "error" else BODY[self.key])
        cv.itemconfigure(self.flag, fill="#43A047" if st.state == "done" else "#BDBDBD")
        text = ("⚠" + st.error) if st.error else st.message
        cv.itemconfigure(self.bub_t, text=text)
        for it in (self.bub, self.tail):
            cv.itemconfigure(it, fill="#FFEBEE" if st.error else "#FFF8E1" if st.state == "panic" else "white",
                             outline="#E53935" if st.error else "#F9A825" if st.state == "panic" else "#90A4AE",
                             state="normal" if text else "hidden")
        cv.itemconfigure(self.bub_t, fill="#B3261E" if st.error else NAVY, state="normal" if text else "hidden")

    def target_x(self, ph_slow: float) -> float:
        st = self.st
        if st.state == "done":
            return float(X1 - 20)
        if st.state == "off":
            return float(X0 - 34)
        if st.pct is not None:
            return X0 + (X1 - X0) * max(0.0, min(100.0, st.pct)) / 100.0
        if st.state in ("work", "run", "panic"):        # 進み具合が分からない: 行ったり来たり
            return X0 + (X1 - X0) * (0.5 - 0.5 * math.cos(ph_slow * 2 * math.pi))
        return self.x

    def frame(self, ph: float, ph_slow: float) -> None:
        tx = self.target_x(ph_slow)
        self.x = _lerp(self.x, tx, 0.18 if self.st.state != "run" else 0.3)
        st = self.st.state
        if st in ("idle",) and abs(tx - self.x) > 1.5:  # 目当ての場所へ歩いて戻る
            st = "work"
        self.robot.pose(self.x, st, ph)
        # 吹き出しをロボットの頭の横に（右に入らなければ左に）
        if self.cv.itemcget(self.bub_t, "state") != "hidden":
            bb = self.cv.bbox(self.bub_t)
            w = (bb[2] - bb[0]) if bb else 100
            h = (bb[3] - bb[1]) if bb else 16
            ym = self.gy - 66
            right = self.x + 34 + w + 16 <= CANVAS_W - 4
            bx = self.x + 36 if right else max(8.0, self.x - 36 - w)
            self.cv.coords(self.bub_t, bx, ym)
            l, r, t, b = bx - 9, bx + w + 9, ym - h / 2 - 6, ym + h / 2 + 6
            self.cv.coords(self.bub, *_rounded(l, t, r, b, 9))
            if right:
                self.cv.coords(self.tail, l + 3, ym - 5, l - 12, ym + 6, l + 3, ym + 5)
            else:
                self.cv.coords(self.tail, r - 3, ym - 5, r + 12, ym + 6, r - 3, ym + 5)


def _rounded(l: float, t: float, r: float, b: float, rad: float) -> list[float]:
    """角の丸い四角（smooth=True の多角形で描く点）。"""
    return [l + rad, t, l + rad, t, r - rad, t, r - rad, t, r, t, r, t + rad, r, t + rad, r, b - rad, r, b - rad, r, b,
            r - rad, b, r - rad, b, l + rad, b, l + rad, b, l, b, l, b - rad, l, b - rad, l, t + rad, l, t + rad, l, t]


class AppMonitor:
    """見守りモニターの窓。parent が Tk（単独で開く）なら、その窓をそのまま使う。"""

    def __init__(self, parent: tk.Misc, root: Path, *, demo: bool | None = None, toplevel: bool = True,
                 on_close: Callable[[], None] | None = None) -> None:
        self.root = Path(root)
        self.cfg = A.load_config(self.root)
        if demo is not None:
            self.cfg["demo"] = bool(demo)
        self.on_close_cb = on_close
        self.w = tk.Toplevel(parent) if toplevel else parent
        self.w.title("3アプリの見守りモニター（抽出ロイド君・仲良し君・erume）")
        self.w.minsize(860, 540)
        try:
            self.w.geometry("1200x550")
        except tk.TclError:
            pass
        fam = tkfont.nametofont("TkDefaultFont").actual("family")
        self.fam = fam
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.kick = threading.Event()
        self.visible = True
        self.t0 = time.monotonic()
        self.after_id: str | None = None
        self.demo_after: str | None = None
        self.watcher = A.Watcher(self.root, self.cfg)
        self.settings_sig: Any = None
        self.last_at = ""

        body = ttk.Frame(self.w)
        body.pack(fill="both", expand=True)
        self.cv = tk.Canvas(body, width=CANVAS_W, height=LANE_H * 3, bg="white", highlightthickness=0)
        self.cv.pack(side="left", anchor="n", padx=(6, 0), pady=6)
        self.lanes = {k: Lane(self.cv, k, i * LANE_H, fam) for i, k in enumerate(A.APPS)}
        side = ttk.Frame(body, padding=(8, 6))
        side.pack(side="left", fill="both", expand=True)
        ttk.Label(side, text="今の設定（オン／オフ・時刻）", font=(fam, 11, "bold")).pack(anchor="w")
        self.set_txt = tk.Text(side, width=40, height=24, wrap="word", relief="flat", bg="#FAFBFC",
                               font=(fam, 9), padx=6, pady=4)
        sb = ttk.Scrollbar(side, orient="vertical", command=self.set_txt.yview)
        self.set_txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", pady=(4, 0))
        self.set_txt.pack(side="left", fill="both", expand=True, pady=(4, 0))
        self.set_txt.tag_configure("h", font=(fam, 10, "bold"), foreground=NAVY, spacing1=6)
        self.set_txt.tag_configure("k", foreground="#5F6B7A")
        self.set_txt.tag_configure("on", foreground="#1E6B34")
        self.set_txt.tag_configure("off", foreground="#8C8C8C")
        self.set_txt.configure(state="disabled")

        bar = ttk.Frame(self.w, padding=(8, 2, 8, 6))
        bar.pack(fill="x")
        self.demo_var = tk.BooleanVar(value=self.cfg["demo"])
        ttk.Checkbutton(bar, text="デモ（模擬データで動かす）", variable=self.demo_var,
                        command=self._demo_toggled).pack(side="left")
        self.top_var = tk.BooleanVar(value=self.cfg["topmost"])
        ttk.Checkbutton(bar, text="いつも手前", variable=self.top_var, command=self._top_toggled).pack(side="left", padx=8)
        ttk.Label(bar, text="なめらかさ").pack(side="left")
        self.fps_var = tk.IntVar(value=self.cfg["fps"])
        ttk.Spinbox(bar, from_=4, to=15, width=3, textvariable=self.fps_var,
                    command=self._num_changed).pack(side="left", padx=(2, 0))
        ttk.Label(bar, text="こま／秒").pack(side="left", padx=(2, 8))
        ttk.Label(bar, text="調べる間隔").pack(side="left")
        self.poll_var = tk.IntVar(value=self.cfg["poll_sec"])
        ttk.Spinbox(bar, from_=1, to=30, width=3, textvariable=self.poll_var,
                    command=self._num_changed).pack(side="left", padx=(2, 0))
        ttk.Label(bar, text="秒").pack(side="left", padx=(2, 8))
        self.start_var = tk.BooleanVar(value=self.cfg["open_on_start"])
        ttk.Checkbutton(bar, text="メイン画面と一緒に開く", variable=self.start_var,
                        command=self._start_toggled).pack(side="left")
        ttk.Button(bar, text="今すぐ調べる", command=self.refresh).pack(side="right")
        self.status = ttk.Label(bar, text="", foreground="#5F6B7A")
        self.status.pack(side="right", padx=8)

        self.w.protocol("WM_DELETE_WINDOW", self.close)
        self.w.attributes("-topmost", bool(self.cfg["topmost"]))
        self.thread = threading.Thread(target=self._worker, name="appmonitor", daemon=True)
        self.thread.start()
        self._tick()
        self._pump()
        if self.cfg["demo"]:
            self._demo_tick()

    # ------------------------------------------------------------ 読む（別スレッド）
    def _worker(self) -> None:
        while not self.stop.is_set():
            if self.visible and not self.cfg["demo"]:
                try:
                    self.q.put(self.watcher.poll())
                except Exception:  # noqa: BLE001
                    pass
            self.kick.wait(self.cfg["poll_sec"])
            self.kick.clear()

    def refresh(self) -> None:
        self.watcher.forget_peers()
        self.settings_sig = None
        self.kick.set()

    def _pump(self) -> None:
        """別スレッドの結果を画面に（画面のスレッドで）。"""
        if self.stop.is_set():
            return
        latest = None
        try:
            while True:
                latest = self.q.get_nowait()
        except queue.Empty:
            pass
        if latest is not None and not self.cfg["demo"]:
            self.apply(latest)
        self.w.after(250, self._pump)

    def _demo_tick(self) -> None:
        self.demo_after = None
        if self.stop.is_set() or not self.cfg["demo"]:
            return
        if self.visible:
            self.apply(A.demo_states(time.monotonic() - self.t0))
        self.demo_after = self.w.after(500, self._demo_tick)

    def apply(self, res: dict[str, A.AppState]) -> None:
        for k, st in res.items():
            if k in self.lanes:
                self.lanes[k].set_state(st)
        sig = tuple((k, tuple(v.settings)) for k, v in res.items())
        if sig != self.settings_sig:
            self.settings_sig = sig
            self._show_settings(res)
        self.last_at = time.strftime("%H:%M:%S")
        self.status.configure(text=("デモ（模擬データ）" if self.cfg["demo"] else "最後に調べた時刻 ") +
                              ("" if self.cfg["demo"] else self.last_at))

    def _show_settings(self, res: dict[str, A.AppState]) -> None:
        t = self.set_txt
        t.configure(state="normal")
        t.delete("1.0", "end")
        for k in A.APPS:
            st = res.get(k)
            t.insert("end", f"■ {A.TITLE[k]}\n", "h")
            for name, val in (st.settings if st else []):
                tag = "on" if str(val).startswith("オン") else "off" if str(val).startswith("オフ") else ""
                t.insert("end", f"  {name}: ", "k")
                t.insert("end", f"{val}\n", tag)
            if st and st.where:
                t.insert("end", f"  見ている場所: {st.where}\n", "k")
        t.configure(state="disabled")

    # ------------------------------------------------------------ アニメ
    def _tick(self) -> None:
        self.after_id = None
        if self.stop.is_set():
            return
        try:
            vis = bool(self.w.winfo_viewable()) and self.w.state() != "iconic"
        except tk.TclError:
            return
        if vis != self.visible:
            self.visible = vis
            if vis:
                self.kick.set()                       # 見えるようになったらすぐ読み直す
        if not vis:
            self.after_id = self.w.after(1000, self._tick)
            return
        now = time.monotonic() - self.t0
        ph = (now * 1.6) % 1.0
        ph_slow = (now / 14.0) % 1.0
        for i, ln in enumerate(self.lanes.values()):
            k = 2.0 if ln.st.state == "run" else 1.0
            ln.frame((ph * k + i * 0.31) % 1.0, ph_slow)
        self.after_id = self.w.after(max(66, 1000 // int(self.cfg["fps"])), self._tick)

    # ------------------------------------------------------------ 設定
    def _save(self, **kw: Any) -> None:
        try:
            A.save_config(self.root, **kw)
        except OSError as e:
            self.status.configure(text=f"設定を保存できませんでした: {e}")

    def _demo_toggled(self) -> None:
        self.cfg["demo"] = bool(self.demo_var.get())
        self._save(demo=self.cfg["demo"])
        if self.cfg["demo"]:
            self.t0 = time.monotonic()
            if self.demo_after is None:
                self._demo_tick()
        else:
            self.refresh()

    def _top_toggled(self) -> None:
        self.cfg["topmost"] = bool(self.top_var.get())
        self.w.attributes("-topmost", self.cfg["topmost"])
        self._save(topmost=self.cfg["topmost"])

    def _start_toggled(self) -> None:
        self.cfg["open_on_start"] = bool(self.start_var.get())
        self._save(open_on_start=self.cfg["open_on_start"])

    def _num_changed(self) -> None:
        try:
            fps = max(4, min(15, int(self.fps_var.get())))
            poll = max(1, min(30, int(self.poll_var.get())))
        except (tk.TclError, ValueError):
            return
        self.cfg["fps"], self.cfg["poll_sec"] = fps, poll
        self._save(fps=fps, poll_sec=poll)

    # ------------------------------------------------------------ 閉じる
    def alive(self) -> bool:
        try:
            return not self.stop.is_set() and bool(self.w.winfo_exists())
        except tk.TclError:
            return False

    def show(self) -> None:
        try:
            self.w.deiconify()
            self.w.lift()
        except tk.TclError:
            pass

    def close(self) -> None:
        self.stop.set()
        self.kick.set()
        for a in (self.after_id, self.demo_after):
            if a:
                try:
                    self.w.after_cancel(a)
                except tk.TclError:
                    pass
        if self.on_close_cb:
            self.on_close_cb()
        try:
            self.w.destroy()
        except tk.TclError:
            pass


def run_standalone(root: Path, *, demo: bool = False) -> int:
    """python -m stoppred appmonitor（monitor.bat）。この窓だけを開く。2つ目は開かない（logs/run/appmonitor.lock）。"""
    from stoppred.watch import SingleInstance
    lk = SingleInstance(Path(root) / "logs" / "run" / "appmonitor.lock")
    if not lk.acquire():
        msg = "見守りモニターはもう開いています（2つ目は開きません）。タスクバーの窓を見てください。"
        print(msg, flush=True)
        if sys.stdout is None:
            _tell(msg)                                   # pythonw（黒い画面なし）で開いたときも分かるように
        return 0
    try:
        tkroot = tk.Tk()
    except tk.TclError as e:
        print(f"✗ 画面を開けません（{e}）。デスクトップの画面がある PC で開いてください。", flush=True)
        return 1
    try:
        AppMonitor(tkroot, Path(root), demo=demo or None, toplevel=False)
        tkroot.mainloop()
    finally:
        try:
            lk.fh.close()
        except (OSError, AttributeError):
            pass
    return 0


def _tell(msg: str) -> None:
    try:
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        r.after(8000, r.destroy)                         # 押さなくても 8 秒で消える（テスト・自動実行で止まらない）
        messagebox.showinfo("見守りモニター", msg, parent=r)
        r.destroy()
    except Exception:  # noqa: BLE001
        pass


__all__ = ["AppMonitor", "Lane", "Robot", "run_standalone"]
