"""画面の表示倍率（メイン画面の「−」「100%」「＋」、Ctrl+＋ / Ctrl+− / Ctrl+0）。

軽さのための決まり:
  - 文字は名前つきフォント（tkinter.font.Font）にしておき、倍率を変えたときだけ大きさを書き換える。
    同じフォントを使う部品は Tk が自分で描き直すので、部品を作り直さない。
  - 表の列の幅とラベルの折り返し幅は、倍率を変えたとき（と、新しい窓が開いたとき）に一度だけ掛け直す。
    部品ごとに「いま何倍になっているか」を覚えておき、同じ倍率なら何もしない。
  - 100% のまま一度も変えていなければ、窓が開いても中を見に行かない。
  - 倍率は config/gui.local.toml の zoom（%）に残す。続けて押したときは最後の一回だけ書く。
"""
from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

MIN, MAX, STEP, DEFAULT = 50, 200, 10, 100

# 画面の文字（名前 → (大きさ pt, 太字か)）。この大きさが 100% のとき
BASE_FONTS: dict[str, tuple[int, bool]] = {
    "base": (10, False), "small": (9, False), "bold": (10, True), "card": (13, True),
    "title": (16, True), "sub": (10, False), "big": (11, True), "mono": (10, False),
}
TK_NAMED = ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont")
TK_FIXED = "TkFixedFont"


def clamp(pct: Any) -> int:
    """50〜200 の 10 刻みに丸める（設定ファイルに変な値があっても 100 に戻す）。"""
    try:
        v = int(round(float(pct) / STEP) * STEP)
    except (TypeError, ValueError):
        return DEFAULT
    return max(MIN, min(MAX, v))


def col_factor(pct: float) -> float:
    """表の列の幅・左の一覧の幅に掛ける倍率。大きくするときはそのまま、小さくするときは半分だけ縮める。"""
    z = pct / 100
    return z if z >= 1 else (1 + z) / 2


def size_at(pt: int, pct: int) -> int:
    """pct% のときの文字の大きさ（pt）。小さくしても 6pt より下にはしない。"""
    return max(6, int(round(pt * pct / 100)))


class Zoom:
    """倍率を持ち、変わったときだけ文字・表の幅・折り返しを掛け直す。"""

    def __init__(self, root: tk.Tk, fonts: dict[str, Any], *, pct: int = DEFAULT,
                 on_change: Callable[[int], None] | None = None,
                 save: Callable[[int], None] | None = None) -> None:
        self.root = root
        self.fonts = fonts                       # 名前 → tkinter.font.Font（App._fonts が作る）
        self.pct = DEFAULT
        self.on_change = on_change
        self.save = save
        self.applied: dict[str, float] = {}      # 部品のパス → 掛けてある倍率（表の幅・折り返し）
        self.base: dict[str, dict[str, float]] = {}   # 部品のパス → 100% のときの幅（行ったり来たりでずれない）
        self.touched = False                     # 一度でも 100% 以外にしたか
        self.sized: set[str] = set()             # 大きさを合わせ終えた窓
        self._save_after: str | None = None
        # 新しく開いた窓（設定・一覧・説明の吹き出し）にも今の倍率を掛ける。100% のままなら何もしない
        root.bind_class("Toplevel", "<Map>", self._mapped, add="+")
        if clamp(pct) != DEFAULT:
            self.set(pct, save=False)

    # ---- 操作 --------------------------------------------------------------
    def step(self, d: int) -> int:
        return self.set(self.pct + d * STEP)

    def reset(self) -> int:
        return self.set(DEFAULT)

    def set(self, pct: Any, *, save: bool = True) -> int:
        new = clamp(pct)
        if new == self.pct:
            return new
        self.pct = new
        self.touched = True
        for name, f in self.fonts.items():
            pt, _bold = BASE_FONTS.get(name, (10, False))
            f.configure(size=size_at(pt, new))
        for name in TK_NAMED + (TK_FIXED,):
            try:
                tk_font(self.root, name).configure(size=size_at(10, new))
            except tk.TclError:
                pass
        self.walk(self.root)
        if self.on_change:
            self.on_change(new)
        if save and self.save:
            if self._save_after:
                self.root.after_cancel(self._save_after)
            self._save_after = self.root.after(600, self._flush)
        return new

    def _flush(self) -> None:
        self._save_after = None
        if self.save:
            try:
                self.save(self.pct)
            except OSError:
                pass

    def flush(self) -> None:
        """閉じるときに、まだ書いていない倍率を書く。"""
        if self._save_after:
            try:
                self.root.after_cancel(self._save_after)
            except tk.TclError:
                pass
            self._flush()

    # ---- 掛け直し ----------------------------------------------------------
    def _mapped(self, e: tk.Event) -> None:
        if not self.touched:
            return
        try:
            if e.widget.wm_overrideredirect():      # 説明の吹き出しは作るときに倍率を掛けている
                return
        except (tk.TclError, AttributeError):
            pass
        try:
            self.walk(e.widget)
            self._fit_new(e.widget)
        except tk.TclError:
            pass

    def _fit_new(self, top: tk.Misc) -> None:
        """初めて開いた窓（設定・一覧など）の大きさを、今の倍率に合わせる（画面からはみ出さない）。"""
        key = str(top)
        if key in self.sized:
            return
        self.sized.add(key)
        if self.pct == DEFAULT:
            return
        top.update_idletasks()
        w, h = top.winfo_width(), top.winfo_height()
        if w < 50 or h < 50:
            return
        z = self.pct / 100
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        nw, nh = min(int(w * z), sw - 40), min(int(h * z), sh - 80)
        x, y = max(0, min(top.winfo_x(), sw - nw - 10)), max(0, min(top.winfo_y(), sh - nh - 60))
        top.geometry(f"{nw}x{nh}+{x}+{y}")

    def walk(self, top: tk.Misc) -> int:
        """top の中の表の列の幅・ラベルの折り返し幅を、今の倍率に合わせる。掛け直した部品の数を返す。"""
        z = self.pct / 100
        zc = col_factor(self.pct)                # 表の列は小さくするとき控えめに縮める（文字が切れないように）
        n = 0
        stack = [top]
        while stack:
            w = stack.pop()
            try:
                stack.extend(w.winfo_children())
                cls = w.winfo_class()
            except tk.TclError:
                continue
            if cls not in ("Treeview", "Label", "TLabel"):
                continue
            key = str(w)
            old = self.applied.get(key, 1.0)
            if old == z:
                continue
            base = self.base.setdefault(key, {})
            try:
                if cls == "Treeview":
                    cols = list(w.cget("columns"))
                    if "tree" in str(w.cget("show")):
                        cols.insert(0, "#0")
                    for c in cols:
                        for opt, lo in (("width", 16), ("minwidth", 1)):
                            k = f"{c}\0{opt}"
                            w.column(c, **{opt: max(lo, _rescale(base, k, int(w.column(c, opt)),
                                                                 col_factor(old * 100), zc))})
                else:
                    raw = str(w.cget("wraplength")).strip()
                    wl = int(w.winfo_fpixels(raw)) if raw else 0
                    if wl > 0:
                        w.configure(wraplength=max(40, _rescale(base, "wl", wl, old, z)))
            except (tk.TclError, ValueError):
                continue
            self.applied[key] = z
            n += 1
        if len(self.applied) > 3000:             # 消えた部品の分を捨てる
            self.applied = {k: v for k, v in self.applied.items() if _exists(self.root, k)}
            self.base = {k: v for k, v in self.base.items() if k in self.applied}
        return n


def _rescale(base: dict[str, float], k: str, cur: int, old: float, z: float) -> int:
    """cur（old 倍のときの幅）を z 倍の幅にする。手で列の幅を変えていなければ、覚えた 100% の幅から計る。"""
    b = base.get(k)
    if b is None or round(b * old) != cur:
        b = cur / old
    base[k] = b
    return int(round(b * z))


def tk_font(root: tk.Misc, name: str):
    from tkinter import font as tkfont
    return tkfont.nametofont(name, root=root)


def _exists(root: tk.Misc, path: str) -> bool:
    try:
        return bool(int(root.tk.call("winfo", "exists", path)))
    except tk.TclError:
        return False
