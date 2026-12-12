"""ローカルAIの設定ウィンドウ（ツール → ローカルAIの設定…）。

使いたい人だけがオンにする。保存先は config/ai.local.toml（config/ai.toml の上に重ねて読む）。
接続テスト・モデル一覧の取得は別スレッドで流し、画面を止めない。
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

from stoppred.ai import AIError, LocalAI, load_ai_config, save_ai_local
from stoppred.ai.config import DEFAULT_ENDPOINTS, PROVIDERS

INTRO = ("ローカルAIは使いたい人だけの機能です（既定はオフ。オフのあいだは AI に一切つながりません）。\n"
         "オンにすると「新しい銘柄を探す」の上位の候補に、PC の中で動く AI が短い解説を付けます。\n"
         "予想（predict）・答え合わせ（judge）は今までどおり AI を使いません。\n"
         "使うには、先に Ollama（https://ollama.com）か LM Studio を入れて、日本語に強い小さめのモデル"
         "（4B〜8B くらい）を1つ入れておきます。")


class AISettings:
    def __init__(self, parent: tk.Misc, root: Path):
        self.root = Path(root)
        self.q: queue.Queue = queue.Queue()
        a = load_ai_config(self.root)["ai"]
        self.w = tk.Toplevel(parent)
        self.w.title("ローカルAIの設定")
        self.w.transient(parent)
        self.w.resizable(False, False)
        f = ttk.Frame(self.w, padding=12)
        f.pack(fill="both", expand=True)

        ttk.Label(f, text=INTRO, wraplength=600, justify="left").grid(row=0, column=0, columnspan=3, sticky="w")
        self.enabled = tk.BooleanVar(value=bool(a["enabled"]))
        ttk.Checkbutton(f, text="ローカルAIを使う", variable=self.enabled).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(10, 6))

        self.labels = {v: k for k, v in PROVIDERS.items()}
        self.provider = tk.StringVar(value=PROVIDERS[a["provider"]])
        self.endpoint = tk.StringVar(value=str(a.get("endpoint") or ""))
        self.model = tk.StringVar(value=str(a.get("model") or ""))
        self.timeout = tk.StringVar(value=str(a.get("timeout_sec", 120)))
        self.items = tk.StringVar(value=str(a.get("max_items", 10)))
        self.threads = tk.StringVar(value=str(a.get("num_thread", 0)))
        self.unload = tk.BooleanVar(value=str(a.get("keep_alive", "0")) in ("0", ""))

        def row(r: int, text: str, widget: tk.Misc, note: str = "") -> None:
            ttk.Label(f, text=text).grid(row=r, column=0, sticky="w", pady=2)
            widget.grid(row=r, column=1, sticky="ew", pady=2)
            if note:
                ttk.Label(f, text=note, foreground="#666").grid(row=r, column=2, sticky="w", padx=(6, 0))

        cb = ttk.Combobox(f, textvariable=self.provider, values=list(PROVIDERS.values()), state="readonly", width=34)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._hint())
        row(2, "接続先", cb)
        row(3, "URL", ttk.Entry(f, textvariable=self.endpoint, width=36))
        self.hint = ttk.Label(f, foreground="#666")
        self.hint.grid(row=4, column=1, columnspan=2, sticky="w")
        self.model_cb = ttk.Combobox(f, textvariable=self.model, width=34)
        row(5, "モデル", self.model_cb)
        ttk.Button(f, text="一覧を取得", command=self.fetch_models).grid(row=5, column=2, sticky="w", padx=(6, 0))
        row(6, "待つ上限（秒）", ttk.Spinbox(f, from_=10, to=900, increment=10, textvariable=self.timeout, width=8),
            "超えたら解説なしで結果を出す")
        row(7, "解説する件数", ttk.Spinbox(f, from_=1, to=30, textvariable=self.items, width=8),
            "上昇・下落それぞれ。少ないほど軽い")
        row(8, "CPU スレッド上限", ttk.Spinbox(f, from_=0, to=64, textvariable=self.threads, width=8),
            "0 = おまかせ（Ollama のみ）")
        ttk.Checkbutton(f, text="解説が終わったらモデルをすぐメモリから降ろす（軽い。Ollama のみ）",
                        variable=self.unload).grid(row=9, column=0, columnspan=3, sticky="w", pady=(4, 0))

        self.result = ttk.Label(f, text="", wraplength=520, justify="left")
        self.result.grid(row=10, column=0, columnspan=3, sticky="w", pady=(8, 4))
        bar = ttk.Frame(f)
        bar.grid(row=11, column=0, columnspan=3, sticky="e", pady=(6, 0))
        ttk.Button(bar, text="接続テスト", command=self.test).pack(side="left", padx=4)
        ttk.Button(bar, text="保存", command=self.save).pack(side="left", padx=4)
        ttk.Button(bar, text="閉じる", command=self.w.destroy).pack(side="left", padx=4)
        f.columnconfigure(1, weight=1)
        self._hint()
        self.w.after(100, self._poll)

    # ---- 値 ------------------------------------------------------------------
    def _provider(self) -> str:
        return self.labels.get(self.provider.get(), "ollama")

    def _hint(self) -> None:
        self.hint.configure(text=f"空なら {DEFAULT_ENDPOINTS[self._provider()]}")

    @staticmethod
    def _int(v: str, default: int) -> int:
        try:
            return max(0, int(float(v)))
        except ValueError:
            return default

    def values(self) -> dict[str, Any]:
        return {"enabled": self.enabled.get(), "provider": self._provider(), "endpoint": self.endpoint.get().strip(),
                "model": self.model.get().strip(), "timeout_sec": max(10, self._int(self.timeout.get(), 120)),
                "max_items": max(1, self._int(self.items.get(), 10)), "num_thread": self._int(self.threads.get(), 0),
                "keep_alive": "0" if self.unload.get() else "5m"}

    # ---- 操作（重い処理は別スレッド） -------------------------------------------
    def _bg(self, kind: str, fn: Callable[[], Any]) -> None:
        def work() -> None:
            try:
                self.q.put((kind, True, fn()))
            except AIError as e:
                self.q.put((kind, False, str(e)))
            except Exception as e:  # noqa: BLE001
                self.q.put((kind, False, f"{type(e).__name__}: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def fetch_models(self) -> None:
        self.result.configure(text="モデルの一覧を取りにいっています…")
        ai = LocalAI(self.values())                   # 画面の値は今このスレッドで読む（tk は別スレッドから触れない）
        self._bg("models", ai.models)

    def test(self) -> None:
        self.result.configure(text="接続を確かめています…")
        ai = LocalAI(self.values())
        self._bg("check", ai.check)

    def save(self) -> None:
        try:
            p = save_ai_local(self.root, self.values())
        except OSError as e:
            messagebox.showerror("ローカルAIの設定", f"保存できませんでした: {e}", parent=self.w)
            return
        self.result.configure(text=f"保存しました（{p.name}）。ローカルAIは" + ("オン" if self.enabled.get() else "オフ")
                              + "です。")

    def _poll(self) -> None:
        try:
            while True:
                kind, ok, val = self.q.get_nowait()
                if not ok:
                    self.result.configure(text=f"✗ {val}")
                elif kind == "models":
                    self.model_cb.configure(values=val)
                    if val and not self.model.get():
                        self.model.set(val[0])
                    self.result.configure(text=f"✓ モデル {len(val)} 個: " + ", ".join(val[:8]) if val
                                          else "⚠ モデルが入っていません（例: ollama pull <モデル名>）")
                else:
                    self.result.configure(text="\n".join(val))
        except queue.Empty:
            pass
        if self.w.winfo_exists():
            self.w.after(150, self._poll)
