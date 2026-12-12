"""メイン画面の「設定」ウィンドウ（tkinter）。

タブ「抽出ロイド君」:
  - 抽出ロイド君のデータを使う／使わない
  - 足りないデータは抽出ロイド君に自動で取らせる（collect の [auto_extract]）
  - output フォルダの場所（PC の中から探す・ドライブ全体を深く探す・参照）
  - 出力を調べる（取得記録・データのフォルダ・予想に使う入力の揃い具合）
  - 保存（config/collect.local.toml。この PC だけの設定で、次に開いたときも同じ状態になる）

ほかの設定を足すときは SettingsWindow.TABS にタブを作る関数を足す（Notebook のタブ1枚ずつ）。
"""
from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from stoppred import extractor as X


class SettingsWindow:
    def __init__(self, parent: tk.Misc, root_dir: Path, *, fonts: dict[str, Any] | None = None,
                 on_saved: Callable[[], None] | None = None, run_collect: Callable[[], None] | None = None):
        self.root_dir = Path(root_dir)
        self.on_saved = on_saved
        self.run_collect = run_collect
        self.fonts = fonts or {}
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.cands: list[X.Candidate] = []

        self.win = tk.Toplevel(parent)
        self.win.title("仲良し君 設定")
        self.win.transient(parent)
        self.win.geometry("860x640")
        self.win.minsize(640, 480)
        bar = ttk.Frame(self.win)                        # 先に下へ置く（窓が小さくてもボタンが消えないように）
        bar.pack(side="bottom", fill="x", padx=8, pady=(0, 8))
        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.nb = nb
        for make in self.TABS:
            make(self)
        ttk.Button(bar, text="閉じる", command=self.close).pack(side="right")
        ttk.Button(bar, text="保存", command=self.save).pack(side="right", padx=4)
        if run_collect:
            ttk.Button(bar, text="保存して今すぐ取り込む（① 入力を集める）",
                       command=self.save_and_collect).pack(side="right", padx=4)
        self.status = ttk.Label(bar, text="", foreground="#6B6B6B")
        self.status.pack(side="left")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.load()
        self.win.after(100, self._poll)

    # ---- タブ: 抽出ロイド君 --------------------------------------------------
    def _tab_extractor(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="抽出ロイド君")
        self.use_var = tk.BooleanVar(value=True)
        self.auto_var = tk.BooleanVar(value=False)
        self.path_var = tk.StringVar()
        ttk.Checkbutton(f, text="抽出ロイド君のデータを使う（① 入力を集める・毎朝夕の自動実行で取り込む）",
                        variable=self.use_var, command=self._sync).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(f, text="外すと collect は何もしません（data/raw/<日付>/ に手でファイルを置く運用）。",
                  foreground="#6B6B6B").grid(row=1, column=0, columnspan=4, sticky="w", padx=(22, 0))
        self.auto_chk = ttk.Checkbutton(
            f, text="集めても足りないデータがあれば、抽出ロイド君に自動で取らせてから集め直す",
            variable=self.auto_var)
        self.auto_chk.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(f, text="抽出ロイド君のフォルダで「python cli.py run --mode <モード>」を流します。"
                          "予想用は朝 8:30 まで（それより後に取ると答えが混ざるため）。",
                  foreground="#6B6B6B", wraplength=780).grid(row=3, column=0, columnspan=4, sticky="w", padx=(22, 0))

        ttk.Label(f, text="output フォルダ:").grid(row=4, column=0, sticky="w", pady=(12, 0))
        e = ttk.Entry(f, textvariable=self.path_var)
        e.grid(row=4, column=1, columnspan=2, sticky="ew", pady=(12, 0), padx=4)
        ttk.Button(f, text="参照…", command=self.browse).grid(row=4, column=3, sticky="e", pady=(12, 0))

        btns = ttk.Frame(f)
        btns.grid(row=5, column=0, columnspan=4, sticky="w", pady=6)
        self.find_btn = ttk.Button(btns, text="PC の中から探す", command=lambda: self.find(deep=False))
        self.find_btn.pack(side="left")
        self.deep_btn = ttk.Button(btns, text="ドライブ全体を深く探す（最大1分）", command=lambda: self.find(deep=True))
        self.deep_btn.pack(side="left", padx=4)
        self.inspect_btn = ttk.Button(btns, text="出力を調べる", command=self.inspect)
        self.inspect_btn.pack(side="left", padx=4)

        ttk.Label(f, text="見つかった候補（ダブルクリックで使う）:").grid(row=6, column=0, columnspan=4, sticky="w")
        self.lb = tk.Listbox(f, height=4, activestyle="dotbox")
        self.lb.grid(row=7, column=0, columnspan=4, sticky="ew")
        self.lb.bind("<Double-Button-1>", self.pick)
        self.lb.bind("<Return>", self.pick)

        ttk.Label(f, text="調べた結果:").grid(row=8, column=0, columnspan=4, sticky="w", pady=(8, 0))
        box = ttk.Frame(f)
        box.grid(row=9, column=0, columnspan=4, sticky="nsew")
        self.out = tk.Text(box, height=10, wrap="none", font=self.fonts.get("mono"))
        sy = ttk.Scrollbar(box, orient="vertical", command=self.out.yview)
        self.out.configure(yscrollcommand=sy.set, state="disabled")
        self.out.pack(side="left", fill="both", expand=True)
        sy.pack(side="right", fill="y")
        f.columnconfigure(1, weight=1)
        f.rowconfigure(9, weight=1)

    TABS: list[Callable[["SettingsWindow"], None]] = [_tab_extractor]

    # ---- 読み書き ----------------------------------------------------------
    def load(self) -> None:
        st = X.load_settings(self.root_dir)
        self.use_var.set(st.use_extractor)
        self.auto_var.set(st.auto_extract)
        try:
            from stoppred.collect import extractor_out_dir, load_collect_config
            p = extractor_out_dir(load_collect_config(self.root_dir), self.root_dir)
            self.path_var.set(str(p))
        except Exception:  # noqa: BLE001
            self.path_var.set(st.extractor_out)
        self._sync()
        self.status.configure(text=f"設定ファイル: {self.root_dir / 'config' / X.LOCAL_CONFIG}")

    def _sync(self) -> None:
        self.auto_chk.state(["!disabled"] if self.use_var.get() else ["disabled"])

    def save(self) -> bool:
        raw = self.path_var.get().strip()
        out = X.normalize(Path(raw)) if raw else None
        if out is not None and self.use_var.get() and not out.is_dir():
            if not messagebox.askyesno("仲良し君", f"このフォルダはありません:\n{out}\n\nこのまま保存しますか？",
                                       parent=self.win):
                return False
        p = X.save_settings(self.root_dir, use_extractor=self.use_var.get(), auto_extract=self.auto_var.get(),
                            extractor_out=out if out is not None else None)
        if out is not None:
            self.path_var.set(str(out))
        self.status.configure(text=f"保存しました → {p}")
        if self.on_saved:
            self.on_saved()
        return True

    def save_and_collect(self) -> None:
        if not self.save():
            return
        if not self.use_var.get():
            messagebox.showinfo("仲良し君", "「抽出ロイド君のデータを使う」が外れているので、取り込みはしません。",
                                parent=self.win)
            return
        if self.run_collect:
            self.run_collect()

    def close(self) -> None:
        self.win.destroy()

    # ---- 探す・調べる（別スレッド） -------------------------------------------
    def browse(self) -> None:
        d = filedialog.askdirectory(parent=self.win, title="抽出ロイド君のフォルダか output フォルダを選ぶ",
                                    initialdir=self.path_var.get() or str(Path.home()))
        if d:
            self.path_var.set(str(X.normalize(Path(d))))
            self.inspect()

    def _set_busy(self, on: bool) -> None:
        self.busy = on
        for b in (self.find_btn, self.deep_btn, self.inspect_btn):
            b.state(["disabled"] if on else ["!disabled"])

    def _write(self, text: str, append: bool = False) -> None:
        self.out.configure(state="normal")
        if not append:
            self.out.delete("1.0", "end")
        self.out.insert("end", text + "\n")
        self.out.see("end")
        self.out.configure(state="disabled")

    def find(self, deep: bool) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self._write("抽出ロイド君を探しています" + ("（ドライブ全体。見つかるか1分で止めます）" if deep else "") + " …")

        def work():
            try:
                cands = X.search(self.root_dir, deep=deep, progress=lambda s: self.q.put(("line", s)))
                self.q.put(("found", cands, deep))
            except Exception as e:  # noqa: BLE001
                self.q.put(("line", f"✗ 探せなかった: {e}"))
                self.q.put(("found", [], deep))
        threading.Thread(target=work, daemon=True).start()

    def pick(self, _e=None) -> None:
        sel = self.lb.curselection()
        if sel and sel[0] < len(self.cands):
            self.path_var.set(str(self.cands[sel[0]].out_dir))
            self.inspect()

    def inspect(self) -> None:
        if self.busy:
            return
        raw = self.path_var.get().strip()
        if not raw:
            self._write("output フォルダが空です。「PC の中から探す」か「参照…」で選んでください。")
            return
        self._set_busy(True)
        self._write(f"{raw} を調べています …")

        def work():
            try:
                ins = X.inspect(Path(raw), root=self.root_dir)
                self.q.put(("inspected", ins.lines()))
            except Exception as e:  # noqa: BLE001
                self.q.put(("inspected", [f"✗ 調べられなかった: {e}"]))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "line":
                    self._write(msg[1], append=True)
                elif msg[0] == "found":
                    self._set_busy(False)
                    self.cands = msg[1]
                    self.lb.delete(0, "end")
                    for c in self.cands:
                        self.lb.insert("end", f"{c.line()}  [{c.how}]")
                    if self.cands:
                        self._write(f"{len(self.cands)} 件見つかりました。一番上（取得記録が一番新しいもの）を入れました。"
                                    "違うものを使うなら候補をダブルクリックし、最後に「保存」を押してください。",
                                    append=True)
                        self.lb.selection_set(0)
                        self.path_var.set(str(self.cands[0].out_dir))
                    else:
                        self._write("見つかりませんでした。" + ("" if msg[2] else "「ドライブ全体を深く探す」も試してください。")
                                    + "「参照…」で直接選ぶこともできます。", append=True)
                elif msg[0] == "inspected":
                    self._set_busy(False)
                    self._write("\n".join(msg[1]))
        except queue.Empty:
            pass
        try:
            self.win.after(150, self._poll)
        except tk.TclError:
            pass


def open_settings(parent: tk.Misc, root_dir: Path, **kw: Any) -> SettingsWindow:
    return SettingsWindow(parent, root_dir, **kw)


__all__ = ["SettingsWindow", "open_settings"]
