"""設定のタブ「使うファイル」: 予想に使うファイル名とシート名を、入力ごとに指定する（core/inputspec.py）。

上の一覧で入力を選び、下でファイル名（毎日変わる所は *）とシート名を決める。ファイルは抽出ロイド君にあるものの一覧から選べる。
「保存」で config/inputs.local.toml に書く。settings.py の SettingsWindow.TABS に make を足して使う。
"""
from __future__ import annotations

import os
import re
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from stoppred.core import inputspec as S

DIM = "#6B6B6B"
USUAL = "いつもの決まり"


class InputsTab:
    def __init__(self, sw: Any):
        self.sw = sw
        self.names: dict[str, str] = {}
        self.specs: dict[str, S.Spec] = {}
        self.cur = ""
        self.files: list[tuple[Path, float]] = []
        f = self.f = ttk.Frame(sw.nb, padding=10)
        sw.nb.add(f, text="使うファイル")
        ttk.Label(f, text="予想に使うファイル名とシート名を、入力ごとに指定できます。指定した名前のファイルは、抽出ロイド君のフォルダから"
                          "自動で持ってきます。指定の無い入力は今までどおりです。日付が違うファイルは、指定してあっても予想に使いません。",
                  foreground=DIM, wraplength=860).grid(row=0, column=0, columnspan=4, sticky="w")
        box = ttk.Frame(f)
        box.grid(row=1, column=0, columnspan=4, sticky="nsew", pady=(6, 6))
        self.tree = ttk.Treeview(box, columns=("file", "sheet"), height=8, selectmode="browse")
        for c, t, w in (("#0", "入力", 260), ("file", "使うファイル名", 400), ("sheet", "シート名", 180)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        sy = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sy.set)
        sy.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.select)

        self.title = ttk.Label(f, text="", font=sw.fonts.get("bold"))
        self.title.grid(row=2, column=0, columnspan=4, sticky="w")
        self.file_var, self.sheet_var, self.only_var = tk.StringVar(), tk.StringVar(), tk.BooleanVar()
        ttk.Label(f, text="ファイル名:").grid(row=3, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.file_var).grid(row=3, column=1, columnspan=2, sticky="ew", padx=4)
        ttk.Button(f, text="PC から選ぶ…", command=self.browse).grid(row=3, column=3, sticky="e")
        ttk.Label(f, text="毎日変わる日付や時刻は * にします（例 抽出roid君1号_jpxquote_*.xlsx）。2つ以上は ; で区切ります。",
                  foreground=DIM).grid(row=4, column=1, columnspan=3, sticky="w", padx=4)
        ttk.Label(f, text="シート名:").grid(row=5, column=0, sticky="w", pady=(4, 0))
        self.sheet_cb = ttk.Combobox(f, textvariable=self.sheet_var, width=44)
        self.sheet_cb.grid(row=5, column=1, sticky="w", padx=4, pady=(4, 0))
        ttk.Label(f, text="空なら、いつものシート", foreground=DIM).grid(row=5, column=2, columnspan=2, sticky="w")
        ttk.Checkbutton(f, text="このファイルだけを使う（無いとき、いつものファイルで代わりをしない）",
                        variable=self.only_var).grid(row=6, column=1, columnspan=2, sticky="w", padx=4)
        ttk.Button(f, text="この入力の指定をやめる", command=self.clear).grid(row=6, column=3, sticky="e")

        line = ttk.Frame(f)
        line.grid(row=7, column=0, columnspan=4, sticky="ew", pady=(10, 2))
        ttk.Label(line, text="抽出ロイド君にあるファイル（ダブルクリックで使う）  しぼる:").pack(side="left")
        self.find_var = tk.StringVar()
        e = ttk.Entry(line, textvariable=self.find_var, width=24)
        e.pack(side="left", padx=4)
        e.bind("<Return>", lambda _e: self.look())
        self.look_btn = ttk.Button(line, text="一覧を出す", command=self.look)
        self.look_btn.pack(side="left")
        lb = ttk.Frame(f)
        lb.grid(row=8, column=0, columnspan=4, sticky="nsew")
        if sw.run_fetch:
            ttk.Button(f, text="保存して、抽出ロイド君から持ってくる", command=self.fetch).grid(
                row=9, column=0, columnspan=4, sticky="e", pady=(6, 0))
        self.lb = tk.Listbox(lb, height=6, activestyle="dotbox")
        ly = ttk.Scrollbar(lb, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=ly.set)
        ly.pack(side="right", fill="y")
        self.lb.pack(side="left", fill="both", expand=True)
        self.lb.bind("<Double-Button-1>", self.pick)
        self.lb.bind("<Return>", self.pick)
        f.columnconfigure(2, weight=1)
        f.rowconfigure(1, weight=3)
        f.rowconfigure(8, weight=2)
        sw.loaders.append(self.load)
        sw.savers.append(self.save)

    # ---- 読み書き --------------------------------------------------------------
    def load(self) -> None:
        cfg = self.sw.root_dir / "config"
        try:
            self.names, self.specs = S.labels(self.sw.root_dir), S.load(cfg)
        except (OSError, ValueError) as e:            # 書き方のまちがい。空で上書きしないように、保存もしない
            self.names, self.specs = {}, {}
            self.title.configure(text=f"config/{S.LOCAL} を読めません: {e}")
        self.cur = ""
        self.tree.delete(*self.tree.get_children())
        for k in self.names:
            self.tree.insert("", "end", iid=k)
            self._row(k)
        if self.names:
            self.tree.selection_set(next(iter(self.names)))
            self.select()

    def _row(self, k: str) -> None:
        s = self.specs.get(k) or S.Spec()
        self.tree.item(k, text=("📌 " if s else "") + self.names[k],
                       values=("; ".join(s.files) + ("（これだけ）" if s.only else "") if s.files else USUAL, s.sheet))

    def _keep(self) -> None:
        """いま入力欄にあるものを、選んでいる入力の指定にする。"""
        if not self.cur:
            return
        files = [x for x in (S.clean_file(t) for t in re.split(r"[;；\n]", self.file_var.get())) if x]
        s = S.Spec(files, self.sheet_var.get().strip(), self.only_var.get() and bool(files))
        if s:
            self.specs[self.cur] = s
        else:
            self.specs.pop(self.cur, None)
        self._row(self.cur)

    def select(self, _e: Any = None) -> None:
        got = self.tree.selection()
        if not got or got[0] == self.cur:
            return
        self._keep()
        self.cur = got[0]
        s = self.specs.get(self.cur) or S.Spec()
        self.title.configure(text=f"{self.names[self.cur]} の指定")
        self.file_var.set("; ".join(s.files))
        self.sheet_var.set(s.sheet)
        self.only_var.set(s.only)
        self.sheet_cb.configure(values=[])

    def clear(self) -> None:
        self.file_var.set("")
        self.sheet_var.set("")
        self.only_var.set(False)
        self._keep()

    def save(self) -> bool:
        if not self.names:
            return True
        self._keep()
        cfg = self.sw.root_dir / "config"
        for k, s in self.specs.items():
            fixed = [x for x in s.files if S.dated(x)]
            if fixed and k in self.names and s != S.load(cfg).get(k):
                ans = messagebox.askyesnocancel(
                    "仲良し君", f"{self.names[k]}: {fixed[0]}\nは日付が入っているので、その日のファイルにしか当たりません。\n\n"
                    f"明日からも使えるように {S.to_pattern(fixed[0])} にしますか？\n（いいえ = このまま保存）", parent=self.sw.win)
                if ans is None:
                    return False
                if ans:
                    s.files = [S.to_pattern(x) if x in fixed else x for x in s.files]
                    self._row(k)
                    if k == self.cur:
                        self.file_var.set("; ".join(s.files))
        if self.specs or (cfg / S.LOCAL).exists():
            S.save(cfg, self.specs)
        return True

    def fetch(self) -> None:
        if self.sw.save():
            self.sw.run_fetch()

    # ---- 選ぶ ------------------------------------------------------------------
    def look(self) -> None:
        self.look_btn.state(["disabled"])
        text, q, root = self.find_var.get(), self.sw.q, self.sw.root_dir

        def work() -> None:
            try:
                q.put(("inputs_files", S.available(root, text), ""))
            except Exception as e:  # noqa: BLE001
                q.put(("inputs_files", [], f"{type(e).__name__}: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def show_files(self, files: list[tuple[Path, float]], err: str) -> None:
        self.look_btn.state(["!disabled"])
        self.files = files
        self.lb.delete(0, "end")
        for p, mt in files:
            self.lb.insert("end", f"{datetime.fromtimestamp(mt):%m/%d %H:%M}  {p.name}")
        if not files:
            self.lb.insert("end", err or "見つかりませんでした（「抽出ロイド君」タブの output フォルダを確かめてください）")

    def pick(self, _e: Any = None) -> None:
        i = self.lb.curselection()
        if i and i[0] < len(self.files):
            self.use(self.files[i[0]][0])

    def browse(self) -> None:
        dirs = S.places(self.sw.root_dir)
        p = filedialog.askopenfilename(parent=self.sw.win, title="使うファイルを選ぶ", initialdir=str(dirs[0]) if dirs else None,
                                       filetypes=[("表のファイル", "*.xlsx *.xlsm *.xls *.csv *.json *.ods"), ("すべて", "*")])
        if p:
            self.use(Path(p))

    def use(self, p: Path) -> None:
        """選んだファイルの名前（日付は *）を入れ、シートの一覧を裏で読む。"""
        if not self.cur:
            return
        self.file_var.set(S.to_pattern(p.name))
        self.sheet_var.set("")
        self._keep()
        if os.path.splitext(p.name)[1].lower() not in (".xlsx", ".xlsm", ".xls", ".ods"):
            self.sheet_cb.configure(values=[])
            return
        q, cur = self.sw.q, self.cur

        def work() -> None:
            from stoppred.core.io_utils import list_sheets
            try:
                got = list_sheets(p)
            except Exception:  # noqa: BLE001  開けないファイルでも、名前の指定はできる
                got = []
            q.put(("inputs_sheets", cur, got))
        threading.Thread(target=work, daemon=True).start()

    def show_sheets(self, cur: str, names: list[str]) -> None:
        if cur == self.cur:
            self.sheet_cb.configure(values=names)


def make(sw: Any) -> None:
    sw.inputs_tab = InputsTab(sw)
