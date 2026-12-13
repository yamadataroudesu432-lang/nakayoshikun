"""メイン画面の左下の「ここにファイルを落とす」受け口（ドラッグ＆ドロップ）。

落としたファイル・フォルダ・zip を入力フォルダ data/raw に入れる（置き場所の決まりは core/intake.py）。
そのあとは今までの流れ: zip はすぐ展開し、表示を数え直す。設定で「落としたら SQLite にもしまう」が入なら
`python -m stoppred store import --from 日 --to 日` をボタンと同じく別プロセスで流す（画面は固まらない）。

ドラッグ＆ドロップは tkinterdnd2（tkdnd を同梱した小さなライブラリ。setup.bat が無いときだけ入れる）を使う。
入っていない・読めないときは、受け口をクリックしてファイルを選ぶ形になる（動きは同じ）。
コピーと zip の展開は別スレッドで行い、画面は固まらない。常に動く処理は無い。
"""
from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox
import tkinter as tk
from typing import Any, Callable

IDLE_BG = "#F4F7FB"
HOT_BG = "#DCEBFF"
BORDER = "#8EA3C2"
HOT_BORDER = "#1A73E8"


def load_dnd(root: tk.Misc) -> tuple[Any, str]:
    """(tkinterdnd2 の DnDWrapper か None, 使えない理由)。"""
    try:
        from tkinterdnd2 import TkinterDnD
    except Exception:  # noqa: BLE001
        return None, "tkinterdnd2 が入っていない（setup.bat をもう一度ダブルクリックすると入る）"
    try:
        TkinterDnD._require(root)                       # tkdnd を今の Tk に読み込む（1回だけ・数ミリ秒）
    except Exception as e:  # noqa: BLE001
        return None, f"tkdnd を読み込めない（{e}）"
    return TkinterDnD.DnDWrapper, ""


class DropZone:
    def __init__(self, parent: tk.Misc, app: Any, *, fonts: dict[str, Any], scale: float = 1.0,
                 on_done: Callable[[Any], None] | None = None):
        self.app = app
        self.on_done = on_done
        self.busy = False
        self.frame = tk.Frame(parent, bg=IDLE_BG, highlightthickness=2, highlightbackground=BORDER,
                              highlightcolor=BORDER, cursor="hand2", padx=6, pady=6)
        self.title = tk.Label(self.frame, text="⇩ ここにファイルを落とす", bg=IDLE_BG, fg="#203864",
                              font=fonts["bold"])
        self.title.pack(fill="x")
        self.note = tk.Label(self.frame, text="", bg=IDLE_BG, fg="#6B6B6B", font=fonts["small"],
                             justify="left", wraplength=int(240 * scale))
        self.note.pack(fill="x")
        for w in (self.frame, self.title, self.note):
            w.bind("<Button-1>", lambda _e: self.choose())
        dnd, why = load_dnd(parent.winfo_toplevel())
        self.dnd_ok = dnd is not None
        if dnd is not None:
            try:
                from tkinterdnd2 import DND_FILES
                for w in (self.frame, self.title, self.note):
                    dnd.drop_target_register(w, DND_FILES)
                    dnd.dnd_bind(w, "<<DropEnter>>", self._enter)
                    dnd.dnd_bind(w, "<<DropPosition>>", self._enter)
                    dnd.dnd_bind(w, "<<DropLeave>>", self._leave)
                    dnd.dnd_bind(w, "<<Drop>>", self._drop)
            except Exception as e:  # noqa: BLE001
                self.dnd_ok, why = False, f"受け口を作れない（{e}）"
        self.why = why
        self.idle_text()

    def idle_text(self) -> None:
        day = self.app.day.isoformat()
        how = "zip・CSV・Excel・フォルダ" + ("" if self.dnd_ok else f"\n※ドラッグ＆ドロップは使えない: {self.why}")
        self.note.configure(text=f"{how} → data/raw/{day}/\n（日付名の zip・フォルダはその日へ。クリックでも選べる）")

    def _paint(self, hot: bool) -> None:
        bg = HOT_BG if hot else IDLE_BG
        for w in (self.frame, self.title, self.note):
            w.configure(bg=bg)
        self.frame.configure(highlightbackground=HOT_BORDER if hot else BORDER,
                             highlightcolor=HOT_BORDER if hot else BORDER)

    def _enter(self, e: Any) -> str:
        self._paint(True)
        return getattr(e, "action", "copy") or "copy"

    def _leave(self, _e: Any) -> None:
        self._paint(False)

    def _drop(self, e: Any) -> str:
        self._paint(False)
        try:
            paths = list(self.frame.tk.splitlist(e.data))
        except tk.TclError:
            paths = [e.data]
        self.frame.after_idle(lambda: self.take(paths))
        return "copy"

    def choose(self) -> None:
        if self.busy:
            return
        ps = filedialog.askopenfilenames(parent=self.frame.winfo_toplevel(), title="入力フォルダに入れるファイルを選ぶ",
                                         filetypes=[("入力ファイル", "*.zip *.csv *.tsv *.txt *.xlsx *.xls *.xlsm *.ods *.json"),
                                                    ("すべて", "*.*")])
        if ps:
            self.take(list(ps))

    # ---- 入れる ----------------------------------------------------------
    def take(self, paths: list[str]) -> None:
        from stoppred.core import intake
        if self.busy:
            messagebox.showinfo("仲良し君", "いま前のファイルを入れています。終わってから落としてください。",
                                parent=self.frame.winfo_toplevel())
            return
        root, day = self.app.root_dir, self.app.day
        try:
            pl = intake.plan(root, paths, day)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("仲良し君", f"入れる先を決められませんでした。\n{type(e).__name__}: {e}",
                                 parent=self.frame.winfo_toplevel())
            return
        if not pl.items:
            messagebox.showinfo("仲良し君", "入れるものがありませんでした。\n" + "\n".join(pl.skipped[:12]),
                                parent=self.frame.winfo_toplevel())
            return
        overwrite = False
        if pl.conflicts:
            names = "\n".join(f"・{i.src.name}（{i.dst.parent.name}）" for i in pl.conflicts[:12])
            more = f"\n…ほか {len(pl.conflicts) - 12} 本" if len(pl.conflicts) > 12 else ""
            ans = messagebox.askyesnocancel(
                "仲良し君", f"同じ名前で中身の違うファイルがもう入っています。\n{names}{more}\n\n"
                           "はい＝上書きする　いいえ＝それだけ入れない　キャンセル＝何もしない",
                parent=self.frame.winfo_toplevel())
            if ans is None:
                return
            overwrite = bool(ans)
        self.busy = True
        self.title.configure(text="… 入れています")
        self.app.append_log(f"■ ドラッグ＆ドロップで入れる（{len(pl.items)} 本・表示中の日 {day.isoformat()}）", "head")

        box: list[Any] = []

        def work() -> None:                              # Tk には触らない（結果は box に置き、画面側が拾う）
            try:
                box.append(intake.apply(pl, overwrite=overwrite))
            except Exception as e:  # noqa: BLE001
                box.append(intake.Result(errors=[f"{type(e).__name__}: {e}"]))

        def wait() -> None:                              # 入れている間だけ 0.1 秒ごとに見る
            if box:
                self._done(box[0])
            else:
                self.frame.after(100, wait)
        threading.Thread(target=work, daemon=True).start()
        self.frame.after(100, wait)

    def _done(self, res: Any) -> None:
        self.busy = False
        self.title.configure(text="⇩ ここにファイルを落とす")
        for ln in res.lines:
            self.app.append_log(ln, "ng" if ln.lstrip().startswith("✗") else None)
        for ln in res.errors:
            self.app.append_log(f"✗ {ln}", "ng")
        msg = f"✓ {len(res.copied)} 本を入れた" if res.copied else "新しく入れたものは無い"
        self.app.append_log(msg + (f"（✗ {len(res.errors)} 件）" if res.errors else ""), "ng" if res.errors else "ok")
        self.note.configure(text=msg + "\n" + "\n".join((res.errors or res.lines)[:3])[:300])
        self.frame.after(15000, self.idle_text)
        if res.errors:
            messagebox.showerror("仲良し君", "入れられなかったものがあります。\n\n" + "\n".join(res.errors[:10]),
                                 parent=self.frame.winfo_toplevel())
        if self.on_done:
            self.on_done(res)
