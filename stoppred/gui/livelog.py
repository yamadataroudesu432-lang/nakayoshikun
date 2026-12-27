"""「実行中ログ」の画面: いま何をしているかを、時刻つきの日本語で流す（メイン画面の右の縦のボタンで切り替える）。

下の欄の「実行ログ」タブとの違い:
  実行ログ（タブ）   … ボタンで流したコマンドの出力をそのまま（コマンドの行・Python のエラーの全文も）。out/gui.log
  実行中ログ（画面） … 人が読む日本語だけ。始めた・手順・結果・終わった、と画面の操作（日付の切り替え・設定の保存・
                       ファイルの受け取り など）を時刻つきで。コマンドの行は出さず、Python のエラーは1行の日本語にまとめる。
                       logs/実行中ログ.log にも残す（1 MB で回して3世代まで）

軽さ: 部品は起動のときに1つ作るだけ。行は最大 LIMIT 行（超えたら古い方から消す）。ファイルへの追記は1行ずつで、
大きさは覚えておいた数で比べる（毎回 stat しない）。画面を見ていない間も行はためる（切り替えたらすぐ見える）。
"""
from __future__ import annotations

import os
import re
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from typing import Any, Callable

from stoppred import __version__

LIMIT = 3000
LOG_NAME = "実行中ログ.log"
LOG_MAX = 1024 * 1024
LOG_KEEP = 3
NAVY = "#1F3A5F"
TAG_FG = {"ng": "#B3261E", "warn": "#8A5A00", "ok": "#1E6B34", "head": NAVY, "time": "#7A808A", "dim": "#7A808A"}
_ERR = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Interrupt)):\s*(.*)$")
_SECRET = re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[=:：＝]\s*\S+")
_SECRET_BEARER = re.compile(r"(?i)\b(bearer)\s+\S+")
_SECRET_URL = re.compile(r"(?i)((?:discord(?:app)?\.com/api/webhooks|hooks\.slack\.com/services)/)\S+")   # URL 自体が鍵


def mask_secrets(s: str) -> str:
    """ログに出す前に、鍵・トークン・Webhook の URL を伏せる。"""
    s = _SECRET.sub(lambda x: f"{x.group(1)}=＊＊＊", s)
    s = _SECRET_BEARER.sub(lambda x: f"{x.group(1)} ＊＊＊", s)
    return _SECRET_URL.sub(lambda x: f"{x.group(1)}＊＊＊", s)


def tag_of(line: str) -> str:
    s = line.lstrip()
    if s.startswith(("✗", "[x]")) or "エラー" in s[:12]:
        return "ng"
    if s.startswith("⚠"):
        return "warn"
    if s.startswith(("✓", "[ok]")):
        return "ok"
    if s.startswith(("▶", "■", "●")):
        return "head"
    if s.startswith(("－", "・")):
        return "dim"
    return ""


class Translator:
    """コマンドの出力1行 → 実行中ログに出す日本語（出さないなら None）。Python のエラーの全文は1行にまとめる。"""

    def __init__(self) -> None:
        self.in_tb = False

    def __call__(self, line: str) -> str | None:
        s = line.rstrip()
        if not s.strip():
            return None
        if s.startswith("Traceback"):
            self.in_tb = True
            return None
        if self.in_tb:
            m = _ERR.match(s.strip())
            if m:
                self.in_tb = False
                return f"✗ エラーで止まりました: {m.group(2) or m.group(1)}（全文は下の欄の「実行ログ」タブ）"
            return None
        if s.lstrip().startswith(("python ", "py ", "$ ", "> ")):
            return None
        m = _ERR.match(s.strip())
        if m:
            return f"✗ エラー: {m.group(2) or m.group(1)}"
        return mask_secrets(s)


class LiveLog:
    """右の縦のボタン（メイン画面 ⇔ 実行中ログ）と、実行中ログの画面。"""

    def __init__(self, master: tk.Tk, *, body: tk.Misc, root_dir: Path, fonts: dict[str, Any], scale: float = 1.0,
                 tip: Callable[[tk.Misc, str], Any] | None = None, show_button: bool = True):
        self.master = master
        self.body = body
        self.root_dir = Path(root_dir)
        self.fonts = fonts
        self.showing = False
        self.on_switch: Callable[[], Any] | None = None   # メイン画面⇔実行中ログを切り替えたあとに呼ぶ（スクロールの計り直し）
        self.running = False
        self.unread = 0
        self.tr = Translator()
        self.log_path = self.root_dir / "logs" / LOG_NAME
        try:
            self.log_size = self.log_path.stat().st_size
        except OSError:
            self.log_size = 0
        self.body_pack = dict(fill="both", expand=True, padx=8, pady=(0, 4))

        # 右の縦のボタン
        self.side = tk.Frame(master, bg="#E9ECF1", padx=3, pady=6)
        mk = dict(relief="flat", bd=0, cursor="hand2", font=fonts.get("bold"), justify="center",
                  padx=4, pady=10, width=4, wraplength=1)
        self.btn_main = tk.Button(self.side, text="メイン画面", command=lambda: self.show(False), **mk)
        self.btn_live = tk.Button(self.side, text="実行中ログ", command=lambda: self.show(True), **mk)
        self.btn_main.pack(fill="x", pady=(0, 6))
        self.btn_live.pack(fill="x")
        if tip:
            tip(self.btn_main, "live.main")
            tip(self.btn_live, "live.button")
        self._paint()
        if show_button:
            self.side.pack(side="right", fill="y", before=body)

        # 画面
        self.page = ttk.Frame(master, padding=(8, 0, 4, 4))
        top = ttk.Frame(self.page)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="実行中ログ", font=fonts.get("big")).pack(side="left")
        self.state_lbl = ttk.Label(top, text="待機中", foreground="#7A808A")
        self.state_lbl.pack(side="left", padx=12)
        ttk.Button(top, text="メイン画面に戻る", command=lambda: self.show(False)).pack(side="right")
        ttk.Button(top, text="ログのファイルを開く", command=self.open_file).pack(side="right", padx=6)
        ttk.Button(top, text="表示を消す", command=self.clear).pack(side="right")
        self.follow = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="いちばん下を追いかける", variable=self.follow).pack(side="right", padx=8)
        fr = ttk.Frame(self.page)
        fr.pack(fill="both", expand=True)
        self.text = tk.Text(fr, wrap="char", font=fonts.get("mono") or fonts.get("normal"), state="disabled",
                            bg="white", relief="flat", padx=8, pady=6, undo=False)
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for k, v in TAG_FG.items():
            self.text.tag_configure(k, foreground=v)
        self.text.tag_configure("head", foreground=NAVY, font=fonts.get("bold"))
        self.add(f"● 仲良し君のメイン画面を開きました（版 {__version__}・{Path(__file__).resolve().parents[2]}）")

    # ---- 切り替え ----------------------------------------------------------
    def set_button_visible(self, on: bool) -> None:
        if on:
            self.side.pack(side="right", fill="y", before=self.page if self.showing else self.body)
        else:
            self.show(False)
            self.side.pack_forget()

    def show(self, live: bool) -> None:
        if live == self.showing:
            return
        self.showing = live
        if live:
            self.body.pack_forget()
            self.page.pack(**self.body_pack)
            self.unread = 0
            if self.follow.get():
                self.text.see("end")
        else:
            self.page.pack_forget()
            self.body.pack(**self.body_pack)
        self._paint()
        if self.on_switch:
            self.on_switch()

    def toggle(self) -> None:
        self.show(not self.showing)

    def _paint(self) -> None:
        on, off = (NAVY, "white"), ("#E9ECF1", "#1F1F1F")
        bm, bl = (off, on) if self.showing else (on, off)
        self.btn_main.configure(bg=bm[0], fg=bm[1], activebackground=bm[0], activeforeground=bm[1])
        live = "実行中ログ" + ("\n●" if self.running else "") + (f"\n{self.unread}" if self.unread and not self.showing else "")
        self.btn_live.configure(text=live, bg=bl[0], fg=bl[1], activebackground=bl[0], activeforeground=bl[1])

    # ---- 行を足す ----------------------------------------------------------
    def add(self, line: str, tag: str | None = None) -> None:
        now = datetime.now()
        t = self.text
        at_end = self.follow.get() or t.yview()[1] > 0.999
        t.configure(state="normal")
        t.insert("end", f"{now:%H:%M:%S}  ", "time")
        t.insert("end", line + "\n", tag if tag is not None else tag_of(line))
        n = int(t.index("end-1c").split(".")[0])
        if n > LIMIT + 200:
            t.delete("1.0", f"{n - LIMIT}.0")
        t.configure(state="disabled")
        if at_end and self.showing:
            t.see("end")
        if not self.showing:
            before = self.unread
            self.unread += 1
            if before == 0 or self.unread % 20 == 0:
                self._paint()
        self._write(f"{now:%Y-%m-%d %H:%M:%S}  {line}")

    def add_output(self, line: str) -> None:
        """コマンドの出力1行（日本語に直して、要らない行は出さない）。"""
        s = self.tr(line)
        if s is not None:
            self.add(s.replace("\t", "    "))

    def job_start(self, title: str, steps: list[str]) -> None:
        self.running = True
        self.tr = Translator()
        self.add(f"▶ 「{title}」を始めました（手順 {len(steps)} つ: {'→'.join(steps)}）", "head")
        self.state_lbl.configure(text=f"実行中: {title}")
        self._paint()

    def step(self, i: int, total: int, label: str) -> None:
        self.add(f"▶ 手順 {i}/{total}: {label} をしています …", "head")

    def step_done(self, label: str, code: int, meaning: str = "") -> None:
        if code == 0:
            self.add(f"✓ {label} が終わりました")
        elif code == -1:
            self.add(f"■ {label} を中止しました", "warn")
        else:
            self.add(f"{'⚠' if code in (3, 4) else '✗'} {label} が終わりました（終了コード {code}"
                     + (f"：{meaning}" if meaning else "") + "）")

    def job_done(self, title: str, worst: int, cancelled: bool, seconds: float | None = None) -> None:
        self.running = False
        took = f"・{seconds:.0f} 秒" if seconds is not None else ""
        if cancelled:
            self.add(f"■ 「{title}」を中止しました{took}", "warn")
        elif worst == 0:
            self.add(f"● 「{title}」がすべて終わりました（問題なし{took}）", "ok")
        else:
            self.add(f"● 「{title}」が終わりました（いちばん大きい終了コード {worst}{took}。上の ✗・⚠ を見てください）",
                     "warn" if worst in (3, 4) else "ng")
        self.state_lbl.configure(text="待機中")
        self._paint()

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def open_file(self) -> None:
        from stoppred.gui.app import open_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            self.log_path.write_text("", encoding="utf-8")
        open_path(self.log_path)

    # ---- ファイル（logs/実行中ログ.log、1 MB で回して3世代） ---------------------
    def _write(self, line: str) -> None:
        data = (line + "\n").encode("utf-8")
        try:
            if self.log_size + len(data) > LOG_MAX:
                self._rotate()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "ab") as f:
                f.write(data)
            self.log_size += len(data)
        except OSError:
            pass

    def _rotate(self) -> None:
        p = self.log_path
        for i in range(LOG_KEEP - 1, 0, -1):
            a, b = p.with_name(f"{p.name}.{i}"), p.with_name(f"{p.name}.{i + 1}")
            if a.exists():
                os.replace(a, b)
        if p.exists():
            os.replace(p, p.with_name(f"{p.name}.1"))
        self.log_size = 0


__all__ = ["LiveLog", "Translator", "tag_of"]
