"""メイン画面の右の縦スクロールバー。

窓が低い・表示倍率を上げたときに、画面の下（操作ボタン・下の欄のタブ）が見切れないようにする。

しくみ（軽さ優先）:
- 中身を Canvas の上の 1 枚の枠（content）に置き、窓の高さが足りないときだけ枠を「必要な高さ」に伸ばして
  右のスクロールバーを出す。足りていれば枠＝窓の高さで、今までどおり伸び縮みする（スクロールバーは隠す）。
- 計り直すのは 窓の大きさが変わった・倍率を変えた・表示を切り替えた ときだけ（after_idle で 1 回にまとめる）。
  一定間隔で見張る処理は無い。
- ホイールは、表・文字欄・画像などそれ自身がスクロールする部品の上では今までどおりそちらを動かし、
  それ以外の場所の上でだけこの画面を動かす（スクロールバーが出ているときだけ）。
- tkinter はこの画面のスレッド（メイン）からしか触らない（KI-18）。
"""
from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

# それ自身がホイールでスクロールする部品（この上ではメイン画面を動かさない）
OWN_SCROLL = frozenset({"Treeview", "Text", "Listbox", "Canvas", "TCombobox", "TSpinbox", "Spinbox", "Scrollbar",
                        "TScrollbar", "Scale", "TScale"})


class VScroll:
    def __init__(self, master: tk.Misc, *, need: Callable[[], int] | None = None, enabled: bool = True,
                 on_scroll: Callable[[], object] | None = None):
        self.master = master
        self.on_scroll = on_scroll                       # 動かしたときに呼ぶ（説明の吹き出しを消すなど）
        self.need = need or (lambda: 0)
        self.enabled = enabled
        self.outer = ttk.Frame(master)
        bg = ttk.Style(master).lookup("TFrame", "background") or None
        self.canvas = tk.Canvas(self.outer, highlightthickness=0, bd=0, yscrollincrement=20,
                                **({"bg": bg} if bg else {}))
        self.bar = ttk.Scrollbar(self.outer, orient="vertical", command=self._yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.content = ttk.Frame(self.canvas)
        self.win = self.canvas.create_window(0, 0, window=self.content, anchor="nw")
        self.shown = False
        self._pending: str | None = None
        self._last: tuple[int, int, int] | None = None
        self._flips = 0                                  # 続けて出し入れした回数（落ち着いたら 0 に戻す）
        self._held: tuple[int, int, int] | None = None   # 出したままに決めたときの (外枠の幅, 高さ, 要る高さ)
        self.canvas.bind("<Configure>", lambda _e: self.refresh())
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            master.bind_all(seq, self._wheel, add="+")

    # ---- 高さ合わせ ------------------------------------------------------
    def refresh(self) -> None:
        """次の空き時間に 1 回だけ計り直す（続けて呼ばれてもまとめる）。"""
        if self._pending is None:
            try:
                self._pending = self.master.after_idle(self._fit)
            except tk.TclError:
                pass

    def _fit(self) -> None:
        self._pending = None
        try:
            self.content.update_idletasks()              # 部品の大きさの計算を先に終わらせる（途中の値で決めない）
            w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
            if w <= 1 or h <= 1:
                return
            need = int(self.need()) if self.enabled else 0
            full = max(h, need)
            if self._last != (w, h, full):
                self._last = (w, h, full)
                self.canvas.itemconfigure(self.win, width=w, height=full)
                self.canvas.configure(scrollregion=(0, 0, w, full))
            over = full > h + 1
            if self.shown and not over:
                # 「出すと収まり、隠すとはみ出す」大きさでは、出し入れが終わらず画面が固まる。2 往復目は出したままにする。
                now = (self.outer.winfo_width(), self.outer.winfo_height(), need)
                if self._flips >= 2:
                    self._held = now
                over = self._held == now                 # 窓の大きさか要る高さが変われば、また計って決める
            if over == self.shown:
                self._flips = 0
            else:                                        # 出す・隠すと幅が変わり、折り返しで高さも変わるのでもう 1 回だけ計る
                self._flips += 1
                self._held = None
                if over:
                    self.bar.pack(side="right", fill="y", before=self.canvas)
                else:
                    self.bar.pack_forget()
                self.shown = over
                self.refresh()
            if not over:
                self.canvas.yview_moveto(0)
        except tk.TclError:                              # 閉じる途中
            pass

    def set_enabled(self, on: bool) -> None:
        self.enabled = bool(on)
        self.refresh()

    def _yview(self, *args: str) -> None:
        self.canvas.yview(*args)
        if self.on_scroll:
            self.on_scroll()

    # ---- ホイール --------------------------------------------------------
    def _wheel(self, e: tk.Event) -> str | None:
        if not self.shown:
            return None
        w = e.widget
        try:
            if isinstance(w, str):                       # 部品でないもの（メニューなど）
                return None
            if w.winfo_toplevel() is not self.master:   # 切り離したタブの窓・ほかの窓
                return None
            if w.winfo_class() in OWN_SCROLL:
                return None
            if not str(w).startswith(str(self.content)):
                return None
        except (tk.TclError, KeyError, AttributeError):
            return None
        if e.num == 4:
            step = -3
        elif e.num == 5:
            step = 3
        else:
            d = e.delta / 120 * 3 if sys.platform.startswith("win") else e.delta   # mac は 1 刻み
            step = -int(d) or (-1 if e.delta > 0 else 1)
        self._yview("scroll", str(step), "units")
        return None
