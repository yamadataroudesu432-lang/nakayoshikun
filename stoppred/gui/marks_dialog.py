"""「的中記号の設定」ウィンドウ（tkinter）。オリジナルの記号と、その記号を付ける式を決める（core/marks.py）。

  - 記号は何でもよい（◎〇△☆× ●◆◇□■！⁉ φ γ β など。下のボタンで入れられる）
  - 式の欄の下に「関数」と「項目」の一覧があり、選ぶと式のカーソルの位置に入る
  - 「式を試す」で、直近の答え合わせ（judge.json）に当ててみて、何件その記号になるかを出す
  - 上から順に確かめ、最初に当てはまった記号を出す（↑↓で順番を変える）
  - 保存すると config/marks.local.toml に残り、次の答え合わせから効く。
    「保存して過去の答え合わせにも当て直す」なら、これまでの judge.json・records.csv の的中も付け直す
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import messagebox, ttk

from stoppred.core import marks as MK

PALETTE = "◎ 〇 △ ☆ × ● ◆ ◇ □ ■ ！ ⁉ φ γ β ★ ▲ ▼".split()
FUNC_HELP = (("AND(", "AND(条件1, 条件2, …) すべて当てはまる"), ("OR(", "OR(条件1, 条件2, …) どれかが当てはまる"),
             ("NOT(", "NOT(条件) 当てはまらない"), ("IF(", "IF(条件, 真のとき, 偽のとき)"),
             ("ABS(", "ABS(数) 絶対値"), ("MIN(", "MIN(数, 数, …) いちばん小さい"),
             ("MAX(", "MAX(数, 数, …) いちばん大きい"), ("ROUND(", "ROUND(数, 桁) 四捨五入"))
EXAMPLES = ("AND(ABS(騰落率) < 1, NOT(ストップ到達))", "=利益率>=10", "AND(S高, 高値率>=15, 終値ストップ=FALSE)",
            "既定記号=\"×\" AND 利益率 > -2")


def recent_rows(root: Path, strategy: str = "stop_next_day", days: int = 20) -> list[dict[str, Any]]:
    """直近の judge.json の行（式を試す材料）。"""
    out_dir = Path(root) / "out"
    files = sorted(out_dir.glob(f"*/{strategy}/judge.json"), reverse=True)[:days]
    rows: list[dict[str, Any]] = []
    for p in files:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key, direction in (("stop_high", "up"), ("stop_low", "down")):
            rows += [{"direction": direction, **r} for r in d.get(key, []) or []]
    return rows


def try_formula(formula: str, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """(当てはまった件数, 結果のある件数)。式がだめなら MarkFormulaError。"""
    code = MK.compile_formula(formula)
    have = [r for r in rows if str(r.get("mark") or "") not in ("", "－")]
    return sum(MK.evaluate(code, MK.row_values(r)) for r in have), len(have)


class MarksDialog:
    def __init__(self, parent: tk.Misc, root_dir: Path, *, fonts: dict[str, Any] | None = None,
                 on_saved: Callable[[], None] | None = None, strategy: str = "stop_next_day"):
        self.root_dir = Path(root_dir)
        self.on_saved = on_saved
        self.strategy = strategy
        self.fonts = fonts or {}
        self.rules: list[MK.Rule] = MK.load_rules(self.root_dir)
        self.dirty = False

        w = self.win = tk.Toplevel(parent)
        w.title("的中記号の設定")
        w.transient(parent)
        w.geometry("900x660")
        w.minsize(700, 520)
        bar = ttk.Frame(w)
        bar.pack(side="bottom", fill="x", padx=8, pady=(0, 8))
        ttk.Button(bar, text="閉じる", command=self.close).pack(side="right")
        ttk.Button(bar, text="保存", command=self.save).pack(side="right", padx=4)
        ttk.Button(bar, text="保存して過去の答え合わせにも当て直す", command=self.save_and_reapply).pack(side="right")
        self.status = ttk.Label(bar, text="", foreground="#6B6B6B")
        self.status.pack(side="left")

        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="決まった記号: " + " ／ ".join(f"{s} {t}" for s, t in MK.BUILTIN),
                  foreground="#6B6B6B", wraplength=860).pack(fill="x")
        ttk.Label(f, text="オリジナルの記号は上から順に式を確かめ、最初に当てはまった記号を「的中」に出します"
                          "（どれにも当てはまらなければ決まった記号）。次の答え合わせから効きます。",
                  wraplength=860).pack(fill="x", pady=(2, 6))

        lst = ttk.Frame(f)
        lst.pack(fill="both", expand=True)
        cols = (("on", "有効", 46), ("symbol", "記号", 56), ("name", "名前", 160), ("formula", "式", 520))
        self.tv = ttk.Treeview(lst, columns=[c for c, _, _ in cols], show="headings", height=7, selectmode="browse")
        for c, t, wd in cols:
            self.tv.heading(c, text=t)
            self.tv.column(c, width=wd, anchor="center" if c in ("on", "symbol") else "w", stretch=c == "formula")
        self.tv.pack(side="left", fill="both", expand=True)
        side = ttk.Frame(lst)
        side.pack(side="left", fill="y", padx=(6, 0))
        for text, cmd in (("↑ 上へ", lambda: self.move(-1)), ("↓ 下へ", lambda: self.move(1)),
                          ("削除", self.delete)):
            ttk.Button(side, text=text, command=cmd).pack(fill="x", pady=2)
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self.pick())

        ed = ttk.Labelframe(f, text="記号と式", padding=8)
        ed.pack(fill="x", pady=(8, 0))
        self.sym_var, self.name_var, self.formula_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.on_var = tk.BooleanVar(value=True)
        ttk.Label(ed, text="記号").grid(row=0, column=0, sticky="w")
        ttk.Entry(ed, textvariable=self.sym_var, width=6, font=self.fonts.get("big")).grid(row=0, column=1, sticky="w")
        pal = ttk.Frame(ed)
        pal.grid(row=0, column=2, columnspan=3, sticky="w", padx=(8, 0))
        for s in PALETTE:
            ttk.Button(pal, text=s, width=3, command=lambda s=s: self.sym_var.set(s)).pack(side="left")
        ttk.Label(ed, text="名前").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(ed, textvariable=self.name_var, width=30).grid(row=1, column=1, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Checkbutton(ed, text="使う", variable=self.on_var).grid(row=1, column=3, sticky="w", pady=(6, 0))
        ttk.Label(ed, text="式").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.formula_entry = ttk.Entry(ed, textvariable=self.formula_var, font=self.fonts.get("mono"))
        self.formula_entry.grid(row=2, column=1, columnspan=4, sticky="ew", pady=(6, 0))

        ins = ttk.Frame(ed)
        ins.grid(row=3, column=1, columnspan=4, sticky="ew", pady=(6, 0))
        ttk.Label(ins, text="関数を入れる").pack(side="left")
        self.func_cb = ttk.Combobox(ins, values=[h for _, h in FUNC_HELP], state="readonly", width=34)
        self.func_cb.pack(side="left", padx=(4, 12))
        self.func_cb.bind("<<ComboboxSelected>>", lambda _e: self._insert_func())
        ttk.Label(ins, text="項目を入れる").pack(side="left")
        self.var_cb = ttk.Combobox(ins, values=[f"{n}　… {t}" for n, t in MK.VARIABLES], state="readonly", width=40)
        self.var_cb.pack(side="left", padx=4)
        self.var_cb.bind("<<ComboboxSelected>>", lambda _e: self._insert_var())
        ttk.Label(ed, text="例: " + "　／　".join(EXAMPLES) + "\n= は等しい・<> は等しくない・文字は \"◎\" のように \" で囲む。"
                                                       "％の項目は 5 なら +5%。",
                  foreground="#6B6B6B", wraplength=780).grid(row=4, column=1, columnspan=4, sticky="w", pady=(6, 0))
        btns = ttk.Frame(ed)
        btns.grid(row=5, column=1, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Button(btns, text="式を試す（直近の答え合わせに当てる）", command=self.test).pack(side="left")
        ttk.Button(btns, text="追加", command=self.add).pack(side="left", padx=(12, 4))
        ttk.Button(btns, text="選んだ行を書き換え", command=self.update).pack(side="left")
        ttk.Button(btns, text="新しく入力", command=self.clear).pack(side="left", padx=4)
        self.test_lbl = ttk.Label(ed, text="", wraplength=780)
        self.test_lbl.grid(row=6, column=1, columnspan=4, sticky="w", pady=(6, 0))
        ed.columnconfigure(4, weight=1)

        w.protocol("WM_DELETE_WINDOW", self.close)
        self.fill()

    # ---- 一覧 --------------------------------------------------------------
    def fill(self, select: int | None = None) -> None:
        self.tv.delete(*self.tv.get_children())
        for i, r in enumerate(self.rules):
            self.tv.insert("", "end", iid=str(i), values=("✓" if r.enabled else "", r.symbol, r.name, r.formula))
        if select is not None and 0 <= select < len(self.rules):
            self.tv.selection_set(str(select))
            self.tv.see(str(select))

    def selected(self) -> int | None:
        s = self.tv.selection()
        return int(s[0]) if s else None

    def pick(self) -> None:
        i = self.selected()
        if i is None:
            return
        r = self.rules[i]
        self.sym_var.set(r.symbol)
        self.name_var.set(r.name)
        self.formula_var.set(r.formula)
        self.on_var.set(r.enabled)

    def _form(self) -> MK.Rule | None:
        sym = self.sym_var.get().strip()
        if not sym:
            messagebox.showwarning("的中記号の設定", "記号を入れてください。", parent=self.win)
            return None
        try:
            MK.compile_formula(self.formula_var.get())
        except MK.MarkFormulaError as e:
            messagebox.showwarning("的中記号の設定", str(e), parent=self.win)
            return None
        return MK.Rule(sym, self.formula_var.get().strip(), self.name_var.get().strip(), bool(self.on_var.get()))

    def add(self) -> None:
        r = self._form()
        if r:
            self.rules.append(r)
            self._changed(len(self.rules) - 1)

    def update(self) -> None:
        i = self.selected()
        if i is None:
            return self.add()
        r = self._form()
        if r:
            self.rules[i] = r
            self._changed(i)

    def delete(self) -> None:
        i = self.selected()
        if i is not None:
            del self.rules[i]
            self._changed(min(i, len(self.rules) - 1))

    def move(self, d: int) -> None:
        i = self.selected()
        if i is None or not 0 <= i + d < len(self.rules):
            return
        self.rules[i], self.rules[i + d] = self.rules[i + d], self.rules[i]
        self._changed(i + d)

    def clear(self) -> None:
        self.tv.selection_remove(*self.tv.selection())
        for v in (self.sym_var, self.name_var, self.formula_var):
            v.set("")
        self.on_var.set(True)

    def _changed(self, select: int | None) -> None:
        self.dirty = True
        self.fill(select)
        self.status.configure(text="変更あり（保存すると次の答え合わせから効きます）")

    # ---- 式 ----------------------------------------------------------------
    def _insert(self, text: str) -> None:
        e = self.formula_entry
        e.insert("insert", text)
        e.focus_set()

    def _insert_func(self) -> None:
        i = self.func_cb.current()
        if i >= 0:
            self._insert(FUNC_HELP[i][0])
            self.formula_entry.insert("insert", ")")
            self.formula_entry.icursor(self.formula_entry.index("insert") - 1)
        self.func_cb.set("")

    def _insert_var(self) -> None:
        i = self.var_cb.current()
        if i >= 0:
            self._insert(MK.VARIABLES[i][0])
        self.var_cb.set("")

    def test(self) -> None:
        rows = recent_rows(self.root_dir, self.strategy)
        try:
            hit, n = try_formula(self.formula_var.get(), rows)
        except MK.MarkFormulaError as e:
            self.test_lbl.configure(text=f"✗ {e}", foreground="#C5221F")
            return
        if not n:
            self.test_lbl.configure(text="✓ 式は読めました（試す答え合わせの記録がまだありません）", foreground="#137333")
        else:
            self.test_lbl.configure(text=f"✓ 直近の答え合わせ {n} 件のうち {hit} 件（{hit / n:.0%}）がこの記号になります",
                                    foreground="#137333")

    # ---- 保存 ----------------------------------------------------------------
    def save(self) -> bool:
        try:
            p = MK.save_rules(self.root_dir, self.rules)
        except (MK.MarkFormulaError, OSError) as e:
            messagebox.showerror("的中記号の設定", f"保存できませんでした:\n{e}", parent=self.win)
            return False
        self.dirty = False
        self.status.configure(text=f"保存しました: {p}")
        if self.on_saved:
            self.on_saved()
        return True

    def save_and_reapply(self) -> None:
        """保存して、これまでの judge.json と records.csv の「的中」も今の設定で付け直す（決まった記号は変えない）。"""
        if not self.save():
            return
        from stoppred.evaluate.judge import reapply_custom_marks
        try:
            n = reapply_custom_marks(self.root_dir, self.strategy)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("的中記号の設定", f"当て直せませんでした:\n{e}", parent=self.win)
            return
        self.status.configure(text=f"保存して、過去の答え合わせ {n} 銘柄に当て直しました（{self.strategy}）")
        if self.on_saved:
            self.on_saved()

    def close(self) -> None:
        if self.dirty:
            a = messagebox.askyesnocancel("的中記号の設定", "変更を保存しますか？", parent=self.win)
            if a is None or (a and not self.save()):
                return
        self.win.destroy()
