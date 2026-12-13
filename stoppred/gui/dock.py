"""メイン画面の下の欄（タブ: 提供スペース・実行ログ・run.log …）を、ブラウザのタブのように扱う。

  - 上の操作ボタンとの間の仕切り（分割バー）を上下にドラッグして、下の欄の高さを自由に変える。
    仕切りをダブルクリック（またはタブの右クリック →「下の欄を広げる」）で、下の欄を上いっぱいまで広げる／元に戻す。
  - タブをつかんで左右に動かすと並びが変わる。タブの外（下の中身や画面の外）へ引き出すと、
    そのタブが別の窓になる（タブのダブルクリック・右クリックでも同じ）。窓の大きさ・縦横比は自由。
    窓を閉じる（×）と、メイン画面のタブに戻る。
  - 仕切りの位置・タブの並び・切り離した窓の位置と大きさ・メイン画面の大きさは config/gui.local.toml に残し、
    次に開いたときに戻す（gui.toml の remember_layout = false なら残さない）。
軽さ: 常に動く処理は無い（マウス操作・窓の大きさが変わったときだけ動く。保存は 0.8 秒まとめてから1回）。
Tk の `wm manage` で、タブの中身（tk.Frame）をそのまま別の窓にする（作り直さないので重くならない）。
"""
from __future__ import annotations

import re
import sys
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

GEOM = re.compile(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$")
MIN_PANE = 40                      # 仕切りを端まで寄せても、つかめるように残す高さ
DETACH_PX = 40                     # タブをこれだけ下（または横の外）へ引き出したら切り離す


def screen_box(w: tk.Misc) -> tuple[int, int, int, int]:
    """画面全体（モニターが複数ならその全部）の左・上・幅・高さ。"""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            m = ctypes.windll.user32.GetSystemMetrics
            box = (m(76), m(77), m(78), m(79))                # SM_XVIRTUALSCREEN … SM_CYVIRTUALSCREEN
            if box[2] > 0 and box[3] > 0:
                return box
        except Exception:  # noqa: BLE001
            pass
    return 0, 0, w.winfo_screenwidth(), w.winfo_screenheight()


def fit_geometry(w: tk.Misc, geom: str, min_w: int = 240, min_h: int = 160) -> str | None:
    """保存してあった位置・大きさが今の画面に収まるように直す（モニターを外したときに窓が見えなくならないように）。"""
    m = GEOM.match(str(geom or "").strip())
    if not m:
        return None
    gw, gh = max(min_w, int(m.group(1))), max(min_h, int(m.group(2)))
    x, y = int(m.group(3).replace("+-", "-").lstrip("+")), int(m.group(4).replace("+-", "-").lstrip("+"))
    sx, sy, sw, sh = screen_box(w)
    gw, gh = min(gw, sw), min(gh, sh)
    if x + gw < sx + 80 or x > sx + sw - 80:
        x = sx + max(0, (sw - gw) // 2)
    if y < sy or y > sy + sh - 60:
        y = sy + max(0, (sh - gh) // 3)
    x = max(sx, min(x, sx + sw - gw)) if gw < sw else sx     # はみ出す分だけ内側へ寄せる
    y = max(sy, min(y, sy + sh - gh - 40)) if gh < sh else sy
    return f"{gw}x{gh}+{x}+{y}"


class TabDock:
    def __init__(self, root: tk.Tk, nb: ttk.Notebook, vpane: ttk.Panedwindow, *, save: Callable[..., Any],
                 detach: bool = True, remember: bool = True, title: str = "仲良し君"):
        self.root, self.nb, self.vp = root, nb, vpane
        self._save_cb = save
        self.can_detach = detach
        self.remember = remember
        self.title = title
        self.text: dict[str, str] = {}          # フレームのパス → タブの文字
        self.key: dict[str, str] = {}           # フレームのパス → 決まった名前（state.HELP のキー。保存に使う）
        self.frames: dict[str, tk.Frame] = {}   # 決まった名前 → フレーム
        self.out: dict[str, tk.Frame] = {}      # 切り離している（決まった名前 → フレーム）
        self.order: list[str] = []              # 最初の並び（戻すときの場所の目安）
        self.drag: dict[str, Any] | None = None
        self.prev_sash: int | None = None
        self._after: str | None = None
        self.menu = tk.Menu(root, tearoff=False)
        self.vp.bind("<ButtonRelease-1>", lambda _e: self.save_soon(), add="+")
        self.vp.bind("<Double-Button-1>", self._sash_double, add="+")
        nb.bind("<Button-3>", self._context, add="+")
        if sys.platform == "darwin":
            nb.bind("<Button-2>", self._context, add="+")
        nb.bind("<ButtonPress-1>", self._press, add="+")          # 切り離しが切のときは何もしない（下で見る）
        nb.bind("<B1-Motion>", self._motion, add="+")
        nb.bind("<ButtonRelease-1>", self._release, add="+")
        nb.bind("<Double-Button-1>", self._double, add="+")

    # ---- 登録 ------------------------------------------------------------
    def add(self, frame: tk.Frame, text: str, key: str) -> None:
        self.nb.add(frame, text=text)
        p = str(frame)
        self.text[p], self.key[p], self.frames[key] = text, key, frame
        self.order.append(key)

    def key_at(self, x: int, y: int) -> str | None:
        """タブの見出しの上なら、そのタブの決まった名前。"""
        f = self._frame_at(x, y)
        return self.key.get(str(f)) if f is not None else None

    def _frame_at(self, x: int, y: int) -> tk.Frame | None:
        if self.nb.identify(x, y) == "":
            return None
        try:
            i = self.nb.index(f"@{x},{y}")
        except tk.TclError:
            return None
        tabs = self.nb.tabs()
        if not isinstance(i, int) or i >= len(tabs):
            return None
        return self.frames.get(self.key.get(tabs[i], ""))

    # ---- 見せる・切り離す・戻す --------------------------------------------
    def is_out(self, frame: tk.Misc) -> bool:
        return self.key.get(str(frame), "") in self.out

    def show(self, frame: tk.Misc) -> None:
        """そのタブを前に出す（切り離していれば、その窓を前に出す）。"""
        if self.is_out(frame):
            try:
                self.root.tk.call("wm", "deiconify", str(frame))
                self.root.tk.call("raise", str(frame))
            except tk.TclError:
                pass
            return
        try:
            self.nb.select(frame)
        except tk.TclError:
            pass

    def detach(self, frame: tk.Frame, geom: str | None = None, at: tuple[int, int] | None = None) -> bool:
        p = str(frame)
        k = self.key.get(p)
        if not k or k in self.out:
            return False
        w = max(int(self.nb.winfo_width() * 0.8), 640)
        h = max(self.nb.winfo_height() - 30, 420)
        try:
            self.nb.forget(frame)
            self.root.wm_manage(frame)
        except tk.TclError as e:
            self._redock(frame)
            from tkinter import messagebox
            messagebox.showerror(self.title, f"このタブは別の窓にできませんでした。\n{e}", parent=self.root)
            return False
        self.out[k] = frame
        tk_ = self.root.tk
        tk_.call("wm", "title", p, f"{self.text[p]} — {self.title}（閉じるとメイン画面に戻る）")
        tk_.call("wm", "protocol", p, "WM_DELETE_WINDOW", self.root.register(lambda fr=frame: self.dock(fr)))
        g = fit_geometry(self.root, geom) if geom else None
        if not g:
            x, y = at if at else (self.nb.winfo_rootx() + 40, self.nb.winfo_rooty() + 40)
            g = fit_geometry(self.root, f"{w}x{h}+{x - 60}+{y - 15}")
        if g:
            tk_.call("wm", "geometry", p, g)
        try:
            icon = self.root.tk.call("wm", "iconphoto", str(self.root))
            if icon:
                tk_.call("wm", "iconphoto", p, icon)
        except tk.TclError:
            pass
        frame.bind("<Configure>", lambda _e: self.save_soon(), add="+")
        self.save_soon()
        return True

    def _redock(self, frame: tk.Frame) -> None:
        p = str(frame)
        k = self.key[p]
        tabs = list(self.nb.tabs())
        if p in tabs:
            return
        # 最初の並びで、前にあるタブの次に戻す
        pos = len(tabs)
        before = self.order[:self.order.index(k)] if k in self.order else []
        for i, t in enumerate(tabs):
            if self.key.get(t) in before:
                pos = i + 1
        if pos >= len(tabs):
            self.nb.add(frame, text=self.text[p])
        else:
            self.nb.insert(pos, frame, text=self.text[p])

    def dock(self, frame: tk.Frame, select: bool = True) -> None:
        k = self.key.get(str(frame))
        if not k or k not in self.out:
            return
        try:
            self.root.wm_forget(frame)
        except tk.TclError:
            pass
        self.out.pop(k, None)
        self._redock(frame)
        if select:
            self.nb.select(frame)
        self.save_soon()

    def dock_all(self) -> None:
        for f in list(self.out.values()):
            self.dock(f, select=False)

    # ---- 下の欄の高さ -------------------------------------------------------
    def sash(self) -> int | None:
        try:
            return int(self.vp.sashpos(0))
        except (tk.TclError, ValueError):
            return None

    def set_sash(self, y: int) -> None:
        h = self.vp.winfo_height()
        if h > 2 * MIN_PANE:
            y = max(MIN_PANE, min(int(y), h - MIN_PANE))
        try:
            self.vp.sashpos(0, y)
        except tk.TclError:
            pass

    def ensure_visible(self, min_h: int = 160) -> None:
        """下の欄が仕切りで潰れて中身が見えないとき（高さが min_h 未満）、見える高さまで広げる。"""
        try:
            self.root.update_idletasks()
            h = self.vp.winfo_height()
            cur = self.sash()
        except tk.TclError:
            return
        if cur is None or h <= 2 * MIN_PANE:
            return
        if h - cur < min(min_h, h // 2):
            self.set_sash(max(MIN_PANE, h - max(min_h, int(h * 0.55))))
            self.save_soon()

    def toggle_wide(self) -> None:
        """下の欄を上いっぱいまで広げる ↔ 元の高さに戻す。"""
        cur = self.sash()
        if cur is None:
            return
        if cur <= MIN_PANE + 4 and self.prev_sash:
            self.set_sash(self.prev_sash)
            self.prev_sash = None
        else:
            self.prev_sash = cur
            self.set_sash(0)
        self.save_soon()

    def _sash_double(self, e: Any) -> None:
        if self.vp.identify(e.x, e.y):                 # 仕切りの上のときだけ
            self.toggle_wide()

    # ---- マウス -----------------------------------------------------------
    def _press(self, e: Any) -> None:
        f = self._frame_at(e.x, e.y) if self.can_detach else None
        self.drag = {"frame": f, "y0": e.y_root, "moved": False} if f is not None else None

    def _outside(self, e: Any) -> bool:
        x0, y0 = self.nb.winfo_rootx(), self.nb.winfo_rooty()
        if not (x0 - DETACH_PX <= e.x_root <= x0 + self.nb.winfo_width() + DETACH_PX):
            return True
        return e.y_root < y0 - DETACH_PX or e.y_root > self.drag["y0"] + DETACH_PX

    def _motion(self, e: Any) -> None:
        if not self.drag:
            return
        f = self.drag["frame"]
        if self._outside(e):
            self.nb.configure(cursor="fleur")
            return
        self.nb.configure(cursor="")
        target = self._frame_at(e.x, e.y)               # 別のタブの上に来たら、そこへ並べ替える
        if target is not None and target is not f:
            try:
                self.nb.insert(self.nb.index(target), f)
                self.drag["moved"] = True
            except tk.TclError:
                pass

    def _release(self, e: Any) -> None:
        d, self.drag = self.drag, None
        self.nb.configure(cursor="")
        if not d:
            return
        if self._outside_with(d, e):
            self.detach(d["frame"], at=(e.x_root, e.y_root))
        elif d["moved"]:
            self.order = self._order_now()
            self.save_soon()

    def _outside_with(self, d: dict, e: Any) -> bool:
        self.drag = d
        try:
            return self._outside(e)
        finally:
            self.drag = None

    def _double(self, e: Any) -> None:
        f = self._frame_at(e.x, e.y) if self.can_detach else None
        if f is not None:
            self.root.after_idle(lambda: self.detach(f, at=(e.x_root, e.y_root)))

    def _context(self, e: Any) -> None:
        f = self._frame_at(e.x, e.y)
        m = self.menu
        m.delete(0, "end")
        if f is not None and self.can_detach:
            m.add_command(label=f"「{self.text[str(f)]}」を別の窓に切り離す（大きさ自由）",
                          command=lambda: self.detach(f, at=(e.x_root, e.y_root)))
        if self.out:
            m.add_command(label=f"切り離した窓を全部メイン画面に戻す（{len(self.out)}枚）", command=self.dock_all)
        if m.index("end") is not None:
            m.add_separator()
        wide = (self.sash() or 999) <= MIN_PANE + 4
        m.add_command(label="下の欄の高さを元に戻す" if wide else "下の欄を上いっぱいまで広げる",
                      command=self.toggle_wide)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    # ---- 残す・戻す ---------------------------------------------------------
    def state(self) -> dict[str, Any]:
        out = []
        for k, f in self.out.items():
            try:
                out.append(f"{k}|{self.root.tk.call('wm', 'geometry', str(f))}")
            except tk.TclError:
                pass
        return {"monitor_sash": self.sash() or 0,
                "tab_order": self._order_now(),
                "detached_tabs": out}

    def _order_now(self) -> list[str]:
        """今のタブの並び。切り離しているタブは、元の並びで前にあったタブの次に入れる（戻したときの場所）。"""
        cur = [self.key[t] for t in self.nb.tabs() if t in self.key]
        for k in self.order:
            if k in self.out and k not in cur:
                before = self.order[:self.order.index(k)]
                pos = max((i + 1 for i, x in enumerate(cur) if x in before), default=0)
                cur.insert(pos, k)
        return cur + [k for k in self.order if k not in cur]

    def save_soon(self) -> None:
        if not self.remember:
            return
        if self._after:
            self.root.after_cancel(self._after)
        self._after = self.root.after(800, self.save_now)

    def save_now(self) -> None:
        self._after = None
        if self.remember:
            try:
                self._save_cb(**self.state())
            except OSError:
                pass

    def restore(self, cfg: dict[str, Any]) -> None:
        """保存してあった並び・切り離し・仕切りの位置を戻す（窓が出てから呼ぶ）。"""
        if not self.remember:
            return
        order = [k for k in (cfg.get("tab_order") or []) if k in self.frames]
        if order:
            for i, k in enumerate(order):
                f = self.frames[k]
                if str(f) in self.nb.tabs():
                    try:
                        self.nb.insert(min(i, len(self.nb.tabs()) - 1), f)
                    except tk.TclError:
                        pass
            self.order = order + [k for k in self.order if k not in order]
        if self.can_detach:
            for item in cfg.get("detached_tabs") or []:
                k, _, g = str(item).partition("|")
                if k in self.frames and len(self.out) < len(self.frames) - 1:     # 1枚はメイン画面に残す
                    self.detach(self.frames[k], geom=g)
        y = cfg.get("monitor_sash")
        if isinstance(y, int) and y > 0:
            self.set_sash(y)
        if self.nb.tabs():
            self.nb.select(self.nb.tabs()[0])
