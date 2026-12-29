"""メイン画面の「設定」ウィンドウ（tkinter）。

タブ「抽出ロイド君」:
  - 抽出ロイド君のデータを使う／使わない
  - 足りないデータは抽出ロイド君に自動で取らせる（collect の [auto_extract]）
  - output フォルダの場所（PC の中から探す・ドライブ全体を深く探す・参照）
  - 受け取り方（ファイルだけ／肥しから・使えなければファイル／肥しだけ。stoppred/koyashi.py）・肥しにつながるか調べる
  - 出力を調べる（取得記録・データのフォルダ・予想に使う入力の揃い具合）
  - 保存（config/collect.local.toml。この PC だけの設定で、次に開いたときも同じ状態になる）

タブ「使うファイル」（config/inputs.local.toml。stoppred/gui/inputs_tab.py）:
  - 予想に使うファイル名とシート名を入力ごとに指定する・抽出ロイド君にあるファイルから選ぶ・持ってくる

タブ「トリガー」「オプション機能」「銘柄数」「画像の列」「画像の文字と色」「ファクトチェック」（config/control.local.toml に保存。stoppred/control.py）:
  - 予想のトリガー: ファイルが入った時・メイン画面のボタン・時間設定の時間（時刻はいくつでも）
  - オプション機能: メイン画面に出すボタン・強制予想の配信・抽出ボタンのモード・削除の決まり
  - 銘柄数: 予想する銘柄数（上昇・下落それぞれ 0〜10。[count]）。予想・見本・画像の行数がこれに合う
  - 画像の列: 提供スペース（画像）に出す列を決まった一覧から選び、並べ替える
  - 画像の文字と色: 項目（見出し行）・日時・上昇下落・そのほかのセルごとのフォント・文字の大きさ・セルの色・文字の色
  - ファクトチェック: 答え合わせのたびに確かめるか・食い違いがあれば配信を止めるか

タブ「保存先（T_N_E）」（config/control.local.toml の [tne]。stoppred/tne.py）:
  - T_N_E の場所（空ならデスクトップ/T_N_E）・取りに行く場所・保存する物のオン／オフ
  - セット: T_N_E と中のフォルダを作る（あるものはそのまま。消さない・上書きしない）

タブ「つながり」（config/control.local.toml の [links]。stoppred/links.py）:
  - メイン画面の上に抽出ロイド君（in）・erume（out）と今つながっているかを出す・出さない、何秒ごとに確かめるか
  - erume のフォルダ・抽出ロイド君のフォルダ（空なら自動で決める）・今すぐ確かめる

タブ「一緒に起動」（config/control.local.toml の [trio]。stoppred/trio.py）:
  - 抽出ロイド君・仲良し君・erume のどれかを起動したら残りも起動する・しない、どれを起動するか
  - 抽出ロイド君・erume を先に起動したときも合わせるか（自動読み込みが見る間隔）・ブラウザ・待つ秒数・一緒に止めるか
  - 今の様子を見る・今すぐ3つとも起動する

タブ「erume の配信」（stoppred/erume_deliver.py）:
  - 仲良し君から頼むとき: 予約のしかた（配信予約まで・下書きまで・確認だけ）・朝／結果の時刻・テスト用のタグに送る（gui.local.toml の bulk_*）
  - erume の設定: 朝／結果の配信の時刻・管理用タイトル・配信先のタグ（朝・結果・テスト用）を選ぶ。erume の scripts/setup.py で保存
    （erume の検証と .bak がそのまま効く）。erume はこのタブを初めて開いたときだけ読む

ほかの設定を足すときは SettingsWindow.TABS にタブを作る関数を足す（Notebook のタブ1枚ずつ）。
タブを作る関数は、読み込み（self.loaders）と保存（self.savers。False を返すと保存をやめる）を足す。
"""
from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from stoppred import control as C
from stoppred import extractor as X
from stoppred import koyashi as K
from stoppred.gui import inputs_tab

DIM = "#6B6B6B"


class SettingsWindow:
    def __init__(self, parent: tk.Misc, root_dir: Path, *, fonts: dict[str, Any] | None = None,
                 on_saved: Callable[[], None] | None = None, run_collect: Callable[[], None] | None = None,
                 run_fetch: Callable[[], None] | None = None, tab: str | None = None):
        self.root_dir = Path(root_dir)
        self.on_saved = on_saved
        self.run_collect = run_collect
        self.run_fetch = run_fetch
        self.fonts = fonts or {}
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.cands: list[X.Candidate] = []
        self.loaders: list[Callable[[], None]] = []
        self.savers: list[Callable[[], bool]] = []
        self.ctl = C.load_control(self.root_dir)

        self.win = tk.Toplevel(parent)
        self.win.title("仲良し君 設定")
        self.win.transient(parent)
        self.win.geometry("960x700")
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
            ttk.Button(bar, text="保存して今すぐ取り込む（① 予想用のデータを取り込む）",
                       command=self.save_and_collect).pack(side="right", padx=4)
        self.status = ttk.Label(bar, text="", foreground="#6B6B6B")
        self.status.pack(side="left")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.load()
        if tab:
            self.select(tab)
        self.win.after(100, self._poll)

    def select(self, tab: str) -> None:
        for t in self.nb.tabs():
            if self.nb.tab(t, "text") == tab:
                self.nb.select(t)
                return

    # ---- タブ: 抽出ロイド君 --------------------------------------------------
    def _tab_extractor(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="抽出ロイド君")
        self.use_var = tk.BooleanVar(value=True)
        self.auto_var = tk.BooleanVar(value=False)
        self.path_var = tk.StringVar()
        ttk.Checkbutton(f, text="抽出ロイド君のデータを使う（① 予想用のデータを取り込む・毎朝夕の自動実行で取り込む）",
                        variable=self.use_var, command=self._sync).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(f, text="外すと collect は何もしません（data/raw/<日付>/ に手でファイルを置く運用）。",
                  foreground="#6B6B6B").grid(row=1, column=0, columnspan=4, sticky="w", padx=(22, 0))
        self.auto_chk = ttk.Checkbutton(
            f, text="集めても足りないデータがあれば、抽出ロイド君に自動で取らせてから集め直す",
            variable=self.auto_var)
        self.auto_chk.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        sub = ttk.Frame(f)
        sub.grid(row=3, column=0, columnspan=4, sticky="w")
        ttk.Label(sub, text="抽出ロイド君のフォルダで「python cli.py run --mode <モード>」を流します。"
                            "予想用は朝 8:30 まで（それより後に取ると答えが混ざるため）。",
                  foreground="#6B6B6B", wraplength=780).pack(anchor="w", padx=(22, 0))
        # 足りないデータだけを取らせる（stoppred/gapfill.py・collect.toml の [gapfill]）
        self.gap_var = tk.BooleanVar(value=True)
        self.gap_chk = ttk.Checkbutton(
            sub, text="取らせるときは、足りないデータだけにする（一括を丸ごと取り直さない）",
            variable=self.gap_var)
        self.gap_chk.pack(anchor="w", pady=(6, 0))
        ttk.Label(sub, text="足りない入力ごとに、一括のうちその取得だけ（例: JAX だけ・Japannext だけ）を流します。"
                            "抽出ロイド君が取得中なら終わるのを待ってから集め直し、同じものを2回取りません。"
                            "上のチェックが外れているときは取りに行かず、何が足りないか・何を取ればよいかだけを記録します。",
                  foreground="#6B6B6B", wraplength=780).pack(anchor="w", padx=(22, 0))
        # ☆ の解除時刻（stoppred/release_times.py・collect.toml の [release_times]）
        self.release_var = tk.BooleanVar(value=True)
        self.release_chk = ttk.Checkbutton(
            sub, text="答え合わせで☆（一時ストップ）の銘柄だけ1分足を取らせ、解除時刻を備考に入れる",
            variable=self.release_var)
        self.release_chk.pack(anchor="w", pady=(6, 0))
        self.folders_var = tk.BooleanVar(value=True)
        self.daycheck_var = tk.BooleanVar(value=True)
        self.folders_chk = ttk.Checkbutton(
            f, text="抽出ロイド君の data・output フォルダの中の日付フォルダ（前日と当日）からも自動で読み込む",
            variable=self.folders_var)
        self.folders_chk.grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.daycheck_chk = ttk.Checkbutton(
            f, text="予想の前に、前日（前営業日）と当日の日付のファイルがあるか確かめ、足りないデータのファイル名を出す",
            variable=self.daycheck_var)
        self.daycheck_chk.grid(row=5, column=0, columnspan=4, sticky="w")

        # どこから受け取るか（stoppred/koyashi.py・collect.toml の [koyashi]）
        kf = ttk.Frame(f)
        kf.grid(row=6, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(kf, text="受け取り方:").pack(side="left")
        self.koyashi_cb = ttk.Combobox(kf, state="readonly", width=38, values=[K.MODE_TEXT[m] for m in K.MODES])
        self.koyashi_cb.pack(side="left", padx=4)
        self.koyashi_btn = ttk.Button(kf, text="肥しにつながるか調べる", command=self.check_koyashi)
        self.koyashi_btn.pack(side="left")

        ttk.Label(f, text="output フォルダ:").grid(row=7, column=0, sticky="w", pady=(12, 0))
        e = ttk.Entry(f, textvariable=self.path_var)
        e.grid(row=7, column=1, columnspan=2, sticky="ew", pady=(12, 0), padx=4)
        ttk.Button(f, text="参照…", command=self.browse).grid(row=7, column=3, sticky="e", pady=(12, 0))

        btns = ttk.Frame(f)
        btns.grid(row=8, column=0, columnspan=4, sticky="w", pady=6)
        self.find_btn = ttk.Button(btns, text="PC の中から探す", command=lambda: self.find(deep=False))
        self.find_btn.pack(side="left")
        self.deep_btn = ttk.Button(btns, text="ドライブ全体を深く探す（最大1分）", command=lambda: self.find(deep=True))
        self.deep_btn.pack(side="left", padx=4)
        self.inspect_btn = ttk.Button(btns, text="出力を調べる", command=self.inspect)
        self.inspect_btn.pack(side="left", padx=4)

        ttk.Label(f, text="見つかった候補（ダブルクリックで使う）:").grid(row=9, column=0, columnspan=4, sticky="w")
        self.lb = tk.Listbox(f, height=4, activestyle="dotbox")
        self.lb.grid(row=10, column=0, columnspan=4, sticky="ew")
        self.lb.bind("<Double-Button-1>", self.pick)
        self.lb.bind("<Return>", self.pick)

        ttk.Label(f, text="調べた結果:").grid(row=11, column=0, columnspan=4, sticky="w", pady=(8, 0))
        box = ttk.Frame(f)
        box.grid(row=12, column=0, columnspan=4, sticky="nsew")
        self.out = tk.Text(box, height=10, wrap="none", font=self.fonts.get("mono"))
        sy = ttk.Scrollbar(box, orient="vertical", command=self.out.yview)
        self.out.configure(yscrollcommand=sy.set, state="disabled")
        self.out.pack(side="left", fill="both", expand=True)
        sy.pack(side="right", fill="y")
        f.columnconfigure(1, weight=1)
        f.rowconfigure(12, weight=1)
        self.loaders.append(self._load_extractor)
        self.savers.append(self._save_extractor)

    # ---- タブ: トリガー --------------------------------------------------------
    def _tab_trigger(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="トリガー")
        ttk.Label(f, text="予想を始めるきっかけ（いくつでも同時に使えます）", font=self.fonts.get("bold")).grid(
            row=0, column=0, columnspan=3, sticky="w")
        self.tr_file = tk.BooleanVar()
        self.tr_button = tk.BooleanVar()
        self.tr_time = tk.BooleanVar()
        self.tr_times = tk.StringVar()
        self.tr_collect = tk.BooleanVar()
        self.tr_bizday = tk.BooleanVar()
        self.tr_notify = tk.BooleanVar()
        ttk.Checkbutton(f, text="① ファイルが入った時（data/raw にファイルが入ったら自動で読む）",
                        variable=self.tr_file).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(f, text="どこまで進めるか（分析／予想／erume）は config/watch.toml の level。"
                          "自動読み込み（ログオン時に起動）が動いている必要があります。",
                  foreground=DIM, wraplength=780).grid(row=2, column=0, columnspan=3, sticky="w", padx=(22, 0))
        ttk.Checkbutton(f, text="② メイン画面のボタンを押したとき（予想を出す・メニューの ② 予想する・朝の処理・強制的に予想を出す）",
                        variable=self.tr_button).grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(f, text="外すとボタンを押せなくなります（うっかり押すのを防ぐ）。",
                  foreground=DIM).grid(row=4, column=0, columnspan=3, sticky="w", padx=(22, 0))
        ttk.Checkbutton(f, text="③ 時間設定の時間になった時", variable=self.tr_time,
                        command=self._sync_trigger).grid(row=5, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(f, text="時刻（24時間・いくつでも、カンマ区切り。例 07:30, 08:15）:").grid(
            row=6, column=0, sticky="w", padx=(22, 0))
        self.tr_times_entry = ttk.Entry(f, textvariable=self.tr_times, width=30)
        self.tr_times_entry.grid(row=6, column=1, sticky="w", padx=4)
        self.tr_sub = [
            ttk.Checkbutton(f, text="予想の前に「① 予想用のデータを取り込む」を流す", variable=self.tr_collect),
            ttk.Checkbutton(f, text="休場日は動かさない", variable=self.tr_bizday),
            ttk.Checkbutton(f, text="予想を出したら erume にすぐ伝える（config/outputs.toml の [notify] の送り先）",
                            variable=self.tr_notify),
        ]
        for i, w in enumerate(self.tr_sub):
            w.grid(row=7 + i, column=0, columnspan=3, sticky="w", padx=(22, 0))
        ttk.Label(f, text="時刻は自動読み込みが見ます（タスク スケジューラは増やさない・時計を見るだけなので軽い）。"
                          "予想は予想日の 8:30 までに。PC が寝ていて30分より遅れたときは、その回は飛ばします。",
                  foreground=DIM, wraplength=780).grid(row=10, column=0, columnspan=3, sticky="w", padx=(22, 0), pady=(4, 0))
        self.tr_state = ttk.Label(f, text="", foreground=DIM, wraplength=780)
        self.tr_state.grid(row=11, column=0, columnspan=3, sticky="w", pady=(12, 0))
        f.columnconfigure(2, weight=1)
        self.loaders.append(self._load_trigger)
        self.savers.append(self._save_trigger)

    def _sync_trigger(self) -> None:
        on = ["!disabled"] if self.tr_time.get() else ["disabled"]
        self.tr_times_entry.state(on)
        for w in self.tr_sub:
            w.state(on)

    def _load_trigger(self) -> None:
        t = self.ctl["trigger"]
        self.tr_file.set(bool(t.get("on_file", True)))
        self.tr_button.set(bool(t.get("on_button", True)))
        self.tr_time.set(bool(t.get("on_time", False)))
        self.tr_times.set(", ".join(t.get("times") or []))
        self.tr_collect.set(bool(t.get("time_collect", True)))
        self.tr_bizday.set(bool(t.get("time_business_days_only", True)))
        self.tr_notify.set(bool(t.get("time_notify", False)))
        self._sync_trigger()
        try:
            import json
            w = json.loads((self.root_dir / "out" / "monitor" / "watch.json").read_text(encoding="utf-8"))
            tr = w.get("triggers") or {}
            nxt = (tr.get("time") or {}).get("next_at")
            self.tr_state.configure(text=f"自動読み込み: 動いている（最後の記録 {w.get('updated_at', '')}）"
                                         + (f"・次の時刻トリガー {nxt}" if nxt else ""))
        except (OSError, ValueError):
            self.tr_state.configure(text="自動読み込みの記録がまだありません（① と ③ は自動読み込みが動いているときだけ働きます。"
                                         "メニュー「ツール」→「セットアップ」で登録できます）")

    def _save_trigger(self) -> bool:
        times = C.normalize_times(self.tr_times.get())
        if self.tr_time.get() and not times:
            messagebox.showwarning("仲良し君", "時刻が読めません。07:30 のように 24 時間で書いてください。", parent=self.win)
            return False
        self.tr_times.set(", ".join(times))
        C.save_control(self.root_dir, {"trigger": {
            "on_file": self.tr_file.get(), "on_button": self.tr_button.get(), "on_time": self.tr_time.get(),
            "times": times or ["08:00"], "time_collect": self.tr_collect.get(),
            "time_business_days_only": self.tr_bizday.get(), "time_notify": self.tr_notify.get()}})
        return True

    # ---- タブ: オプション機能 ----------------------------------------------------
    def _tab_options(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="オプション機能")
        ttk.Label(f, text="メイン画面に出すボタン", font=self.fonts.get("bold")).grid(row=0, column=0, columnspan=4, sticky="w")
        self.opt_vars: dict[str, tk.BooleanVar] = {}
        for i, (k, label) in enumerate(C.OPTION_LABELS.items()):
            v = tk.BooleanVar()
            self.opt_vars[k] = v
            ttk.Checkbutton(f, text=label, variable=v).grid(row=1 + i // 2, column=(i % 2) * 2, columnspan=2,
                                                            sticky="w", padx=(0, 16))
        r = 2 + len(C.OPTION_LABELS) // 2
        self.force_notify = tk.BooleanVar()
        ttk.Checkbutton(f, text="「強制的に予想を出す」でも erume にすぐ伝える", variable=self.force_notify).grid(
            row=r, column=0, columnspan=4, sticky="w", pady=(12, 0))
        ttk.Label(f, text="抽出ボタンで流すモード（空なら時刻で決める）:").grid(row=r + 1, column=0, sticky="w", pady=(8, 0))
        self.ext_mode = tk.StringVar()
        ttk.Combobox(f, textvariable=self.ext_mode, width=22,
                     values=["", "batch_stop_pre", "batch_stop"]).grid(row=r + 1, column=1, sticky="w", pady=(8, 0))
        self.ext_collect = tk.BooleanVar()
        ttk.Checkbutton(f, text="抽出が終わったら「① 予想用のデータを取り込む」", variable=self.ext_collect).grid(
            row=r + 1, column=2, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(f, text="いらないデータの削除（0 = 消さない。押すと先に一覧を出して確かめます）",
                  font=self.fonts.get("bold")).grid(row=r + 2, column=0, columnspan=4, sticky="w", pady=(14, 0))
        self.cl_vars: dict[str, tk.StringVar] = {}
        for i, (k, label) in enumerate((("raw_keep_days", "入力（data/raw）を残す日数"),
                                        ("out_keep_days", "予想・答え合わせ（out）を残す日数"),
                                        ("errors_keep_days", "修復プロンプト（out/errors）を残す日数"),
                                        ("store_keep_days", "データベース（SQLite）に残す日数"),
                                        ("log_max_mb", "ログの上限（MB）"))):
            v = tk.StringVar()
            self.cl_vars[k] = v
            ttk.Label(f, text=label + ":").grid(row=r + 3 + i, column=0, sticky="w", padx=(22, 0))
            ttk.Spinbox(f, from_=0, to=3650, textvariable=v, width=7).grid(row=r + 3 + i, column=1, sticky="w")
        self.cl_temp = tk.BooleanVar()
        ttk.Checkbutton(f, text="書きかけ・一時ファイル（.tmp・.crdownload・~$*.xlsx）も消す", variable=self.cl_temp).grid(
            row=r + 8, column=0, columnspan=4, sticky="w", padx=(22, 0))
        self.sub_quote = tk.BooleanVar()
        ttk.Checkbutton(f, text="当日の4本値が無いとき、別のデータ（JPX株価の日足・JPXクオート）で代用して予想する",
                        variable=self.sub_quote).grid(row=r + 9, column=0, columnspan=4, sticky="w", pady=(14, 0))
        ttk.Label(f, text="何で代用したかは「足りないデータを見る」と実行中ログに出ます。信用度は代用した分だけ下がります",
                  foreground="#555").grid(row=r + 10, column=0, columnspan=4, sticky="w", padx=(22, 0))
        self.sub_jax = tk.BooleanVar()
        ttk.Checkbutton(f, text="JAX の値幅表が無いとき、東証の値幅の決まりで計算して予想する",
                        variable=self.sub_jax).grid(row=r + 16, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Label(f, text="予想する日（メイン画面を開いたとき・「今日」ボタン・時刻トリガー）:").grid(
            row=r + 11, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self.tg_mode = tk.StringVar()
        ttk.Combobox(f, textvariable=self.tg_mode, width=26, state="readonly",
                     values=list(C.TARGET_MODES.values())).grid(row=r + 11, column=2, sticky="w", pady=(14, 0))
        tg = ttk.Frame(f)
        tg.grid(row=r + 12, column=0, columnspan=4, sticky="w", padx=(22, 0))
        ttk.Label(tg, text="自動のとき、営業日のこの時刻から翌営業日にする:").pack(side="left")
        self.tg_at = tk.StringVar()
        ttk.Entry(tg, textvariable=self.tg_at, width=7).pack(side="left", padx=(4, 8))
        ttk.Label(tg, text="（既定 15:30＝大引け。土日・祝日・年末年始は飛ばす）",
                  foreground="#555").pack(side="left")
        self.sub_files = tk.BooleanVar()
        ttk.Checkbutton(f, text="足りない・読めないデータがあるとき、取り込んだほかのファイルの中身を自動で調べて代用する",
                        variable=self.sub_files).grid(row=r + 13, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.sub_types = tk.BooleanVar()
        ttk.Checkbutton(f, text="代用したデータで新しく出せる予想タイプ・新しいタイプの候補も調べる",
                        variable=self.sub_types).grid(row=r + 14, column=0, columnspan=4, sticky="w")
        ttk.Label(f, text="何を何で代用したかは out/substitute/代用の記録.csv に毎回残ります（見出しだけを見るので重くなりません）",
                  foreground="#555").grid(row=r + 15, column=0, columnspan=4, sticky="w", padx=(22, 0))
        self.loaders.append(self._load_options)
        self.savers.append(self._save_options)

    def _load_options(self) -> None:
        for k, v in self.opt_vars.items():
            v.set(bool(self.ctl["options"].get(k, True)))
        self.force_notify.set(bool(self.ctl["force"].get("notify", False)))
        self.ext_mode.set(str(self.ctl["extract"].get("mode", "") or ""))
        self.ext_collect.set(bool(self.ctl["extract"].get("collect_after", True)))
        for k, v in self.cl_vars.items():
            v.set(str(self.ctl["cleanup"].get(k, 0)))
        self.cl_temp.set(bool(self.ctl["cleanup"].get("temp_files", True)))
        self.sub_quote.set(bool(self.ctl.get("substitute", {}).get("quote_today", True)))
        self.sub_jax.set(bool(self.ctl.get("substitute", {}).get("jax_missing", True)))
        tg = C.normalize_target(self.ctl.get("target"))
        self.tg_mode.set(C.TARGET_MODES[tg["mode"]])
        self.tg_at.set(tg["switch_at"])
        self.sub_files.set(bool(self.ctl.get("substitute", {}).get("auto_files", True)))
        self.sub_types.set(bool(self.ctl.get("substitute", {}).get("auto_types", True)))

    def _save_options(self) -> bool:
        cl: dict[str, Any] = {}
        for k, v in self.cl_vars.items():
            try:
                cl[k] = max(0, int(float(v.get() or 0)))
            except ValueError:
                messagebox.showwarning("仲良し君", f"数字を入れてください: {v.get()}", parent=self.win)
                return False
        cl["temp_files"] = self.cl_temp.get()
        at = C.normalize_times([self.tg_at.get()])
        if not at:
            messagebox.showwarning("仲良し君", "翌営業日にする時刻が読めません。15:30 のように 24 時間で書いてください。",
                                   parent=self.win)
            return False
        mode = next((k for k, v in C.TARGET_MODES.items() if v == self.tg_mode.get()), "auto")
        C.save_control(self.root_dir, {"target": {"mode": mode, "switch_at": at[0]},
            "options": {k: v.get() for k, v in self.opt_vars.items()},
            "force": {"notify": self.force_notify.get()},
            "extract": {"mode": self.ext_mode.get().strip(), "collect_after": self.ext_collect.get()},
            "cleanup": cl, "substitute": {"quote_today": self.sub_quote.get(), "jax_missing": self.sub_jax.get(),
                                            "auto_files": self.sub_files.get(), "auto_types": self.sub_types.get()}})
        return True

    # ---- タブ: 銘柄数 ------------------------------------------------------------
    def _tab_count(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="銘柄数")
        ttk.Label(f, text=f"予想する銘柄数を、上昇・下落それぞれ 0〜{C.MAX_COUNT} の好きな数で選びます"
                          f"（今までは上昇 {C.MAX_COUNT}・下落 {C.MAX_COUNT} の合計 {C.MAX_COUNT * 2}）。"
                          "0 にした側は予想せず、画像にも出しません。",
                  foreground=DIM, wraplength=800).grid(row=0, column=0, columnspan=4, sticky="w")
        self.cnt_vars: dict[str, tk.StringVar] = {}
        box = ttk.Frame(f)                               # 数の欄は左に寄せてまとめる（説明の幅に引っぱられないように）
        box.grid(row=1, column=0, sticky="w", pady=(12, 0))
        for i, (d, label, color) in enumerate((("up", "上昇（ストップ高）", "#C00000"), ("down", "下落（ストップ安）", "#0000C0"))):
            ttk.Label(box, text=label, foreground=color).grid(row=i, column=0, sticky="w", pady=3)
            v = tk.StringVar()
            ttk.Spinbox(box, from_=0, to=C.MAX_COUNT, increment=1, width=5, textvariable=v, justify="right").grid(
                row=i, column=1, sticky="w", padx=(12, 4), pady=3)
            ttk.Label(box, text="銘柄").grid(row=i, column=2, sticky="w", pady=3)
            self.cnt_vars[d] = v
        self.cnt_total = ttk.Label(f, text="", foreground=DIM)
        self.cnt_total.grid(row=2, column=0, sticky="w", pady=(8, 0))
        for v in self.cnt_vars.values():
            v.trace_add("write", lambda *_a: self._cnt_sync())
        ttk.Button(f, text=f"既定に戻す（{C.MAX_COUNT}・{C.MAX_COUNT}）",
                   command=lambda: [v.set(str(C.DEFAULTS["count"][d])) for d, v in self.cnt_vars.items()]).grid(
            row=3, column=0, sticky="w", pady=(10, 0))
        ttk.Label(f, text="この数に合わせるもの:\n"
                          "・予想そのもの（predict.json・Excel・erume に渡す中身）。次に予想を作るときから\n"
                          "・メイン画面の提供スペースの見本と、書き出す画像。行の数だけ画像の高さが変わります"
                          "（行の高さ・余白・文字の大きさは仕様のまま）\n"
                          "・前に予想した日の見本・画像も、予想の上から数えてこの数だけ描きます（予想のファイルは書き換えません）\n"
                          "・上昇だけのパターン（1週間保有・長期目線）は上昇の数を使います",
                  foreground=DIM, wraplength=800, justify="left").grid(row=4, column=0, sticky="w", pady=(14, 0))
        self.loaders.append(self._load_count)
        self.savers.append(self._save_count)

    def _cnt_read(self) -> dict[str, int | None]:
        out: dict[str, int | None] = {}
        for d, v in self.cnt_vars.items():
            t = v.get().strip().translate(str.maketrans("０１２３４５６７８９", "0123456789"))
            out[d] = int(t) if t.isdigit() and 0 <= int(t) <= C.MAX_COUNT else None
        return out

    def _cnt_sync(self) -> None:
        n = self._cnt_read()
        if None in n.values():
            self.cnt_total.configure(text=f"0〜{C.MAX_COUNT} の数を入れてください", foreground="#C00000")
        else:
            self.cnt_total.configure(text=f"合計 {n['up'] + n['down']} 銘柄（上昇 {n['up']}・下落 {n['down']}）",
                                     foreground=DIM)

    def _load_count(self) -> None:
        for d, n in C.pick_counts(self.ctl).items():
            self.cnt_vars[d].set(str(n))

    def _save_count(self) -> bool:
        n = self._cnt_read()
        if None in n.values():
            self.select("銘柄数")
            messagebox.showerror("銘柄数", f"銘柄数は 0〜{C.MAX_COUNT} の数で入れてください。", parent=self.win)
            return False
        C.save_control(self.root_dir, {"count": dict(n)})
        return True

    # ---- タブ: 画像の列 ----------------------------------------------------------
    def _tab_image(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="画像の列")
        ttk.Label(f, text="提供スペース（画像）に出す列を、決まった一覧から選んで並べます。日付と予想（上昇／下落）の列は"
                          "いつも左端に付きます。メイン画面の見本と、predict.json・judge.json の \"image\"（erume が読む）に入ります。",
                  foreground=DIM, wraplength=800).grid(row=0, column=0, columnspan=5, sticky="w")
        self.img_lists: dict[str, tuple[tk.Listbox, tk.Listbox]] = {}
        for col, (key, title) in enumerate((("predict_columns", "予想の画像"), ("judge_columns", "的中記録（答え合わせ）の画像"))):
            box = ttk.Labelframe(f, text=title, padding=6)
            box.grid(row=1, column=col, sticky="nsew", padx=(0, 8), pady=(8, 0))
            ttk.Label(box, text="選べる列").grid(row=0, column=0, sticky="w")
            ttk.Label(box, text="出す列（上から左→右）").grid(row=0, column=2, sticky="w")
            avail = tk.Listbox(box, height=12, exportselection=False)
            chosen = tk.Listbox(box, height=12, exportselection=False)
            avail.grid(row=1, column=0, sticky="nsew")
            chosen.grid(row=1, column=2, sticky="nsew")
            mid = ttk.Frame(box)
            mid.grid(row=1, column=1, padx=4)
            ttk.Button(mid, text="追加 →", command=lambda k=key: self._img_add(k)).pack(fill="x", pady=2)
            ttk.Button(mid, text="← 外す", command=lambda k=key: self._img_remove(k)).pack(fill="x", pady=2)
            ttk.Button(mid, text="↑ 上へ", command=lambda k=key: self._img_move(k, -1)).pack(fill="x", pady=(10, 2))
            ttk.Button(mid, text="↓ 下へ", command=lambda k=key: self._img_move(k, 1)).pack(fill="x", pady=2)
            ttk.Button(mid, text="既定に戻す", command=lambda k=key: self._img_fill(k, C.DEFAULTS["image"][k])).pack(
                fill="x", pady=(10, 2))
            avail.bind("<Double-Button-1>", lambda _e, k=key: self._img_add(k))
            chosen.bind("<Double-Button-1>", lambda _e, k=key: self._img_remove(k))
            box.columnconfigure(0, weight=1)
            box.columnconfigure(2, weight=1)
            self.img_lists[key] = (avail, chosen)
        how = ttk.Labelframe(f, text="画像の出し方（「画像を書き出す」・見本・erume に渡す設定）", padding=6)
        how.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        from stoppred.imaging import SPLITS
        self.img_split = tk.StringVar()
        for i, (k, label) in enumerate(SPLITS.items()):
            ttk.Radiobutton(how, text=label, value=k, variable=self.img_split).grid(row=0, column=i, sticky="w", padx=(0, 16))
        self.img_auto = tk.BooleanVar()
        ttk.Checkbutton(how, text="予想・答え合わせのたびに画像も書く（切なら「画像を書き出す」を押したときだけ。軽い）",
                        variable=self.img_auto).grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        f.columnconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)
        self.img_keys: dict[str, list[str]] = {}
        self.loaders.append(self._load_image)
        self.savers.append(self._save_image)

    def _img_fill(self, key: str, keys: list[str]) -> None:
        judge = key == "judge_columns"
        self.img_keys[key] = list(keys)
        avail, chosen = self.img_lists[key]
        avail.delete(0, "end")
        chosen.delete(0, "end")
        self._img_avail = getattr(self, "_img_avail", {})
        self._img_avail[key] = [k for k, v in C.IMAGE_COLUMNS.items() if (judge or not v[3]) and k not in keys]
        for k in self._img_avail[key]:
            avail.insert("end", f"{C.IMAGE_COLUMNS[k][0]}（{k}）")
        for k in keys:
            chosen.insert("end", f"{C.IMAGE_COLUMNS[k][0]}（{k}）")

    def _img_add(self, key: str) -> None:
        avail, _ = self.img_lists[key]
        sel = avail.curselection()
        if sel:
            self._img_fill(key, self.img_keys[key] + [self._img_avail[key][sel[0]]])

    def _img_remove(self, key: str) -> None:
        _, chosen = self.img_lists[key]
        sel = chosen.curselection()
        if sel and len(self.img_keys[key]) > 1:
            keys = list(self.img_keys[key])
            keys.pop(sel[0])
            self._img_fill(key, keys)

    def _img_move(self, key: str, d: int) -> None:
        _, chosen = self.img_lists[key]
        sel = chosen.curselection()
        if not sel:
            return
        i, keys = sel[0], list(self.img_keys[key])
        j = i + d
        if 0 <= j < len(keys):
            keys[i], keys[j] = keys[j], keys[i]
            self._img_fill(key, keys)
            chosen.selection_set(j)

    def _load_image(self) -> None:
        for key in self.img_lists:
            self._img_fill(key, self.ctl["image"][key])
        self.img_split.set(self.ctl["image"].get("split", "both"))
        self.img_auto.set(bool(self.ctl["image"].get("auto", False)))

    def _save_image(self) -> bool:
        C.save_control(self.root_dir, {"image": {**{k: list(v) for k, v in self.img_keys.items()},
                                                 "split": self.img_split.get() or "both", "auto": self.img_auto.get()}})
        return True

    # ---- タブ: 画像の文字と色 ------------------------------------------------------
    def _tab_image_style(self) -> None:
        from stoppred import imaging as I
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="画像の文字と色")
        self.sty_tab = f
        ttk.Label(f, text="提供スペースの画像（「画像を書き出す」・見本で選んだ範囲の画像・自動の画像）の、セルの種類ごとの"
                          "フォント・文字の大きさ・セルの色・文字の色を変えます。変えたものだけ config/control.local.toml の "
                          "[image_style] に残り、何も変えなければ仕様どおりの見た目です。",
                  foreground=DIM, wraplength=900).grid(row=0, column=0, columnspan=6, sticky="w")
        for c, t in enumerate(("セル", "フォント", "文字の大きさ", "文字の色", "セルの色", "")):
            ttk.Label(f, text=t, font=self.fonts.get("bold")).grid(row=1, column=c, sticky="w", padx=(0, 6), pady=(10, 2))
        self.sty_choices = I.font_choices(self.root_dir)           # [(名前, ファイル)]
        self.sty_vars: dict[str, tk.StringVar] = {}
        self.sty_font_boxes: dict[str, ttk.Combobox] = {}
        self.sty_swatches: dict[str, tk.Label] = {}
        r = 2
        for cell, title in I.STYLE_CELLS.items():
            ttk.Label(f, text=title).grid(row=r, column=0, sticky="w", padx=(0, 6), pady=3)
            fv = tk.StringVar()
            self.sty_vars[f"{cell}_font"] = fv
            cb = ttk.Combobox(f, textvariable=fv, state="readonly", width=24)
            cb.grid(row=r, column=1, sticky="w", padx=(0, 6))
            cb.bind("<<ComboboxSelected>>", lambda _e, c=cell: self._sty_font_picked(c))
            self.sty_font_boxes[cell] = cb
            sv = tk.StringVar()
            self.sty_vars[f"{cell}_size"] = sv
            lo, hi = I.STYLE_SIZE[cell]
            ttk.Spinbox(f, from_=lo, to=hi, textvariable=sv, width=5).grid(row=r, column=2, sticky="w", padx=(0, 6))
            fgf = ttk.Frame(f)
            fgf.grid(row=r, column=3, sticky="w", padx=(0, 6))
            self._sty_color(fgf, f"{cell}_fg")
            bg_keys = ["direction_bg_up", "direction_bg_down"] if cell == "direction" else [f"{cell}_bg"]
            colf = ttk.Frame(f)
            colf.grid(row=r, column=4, sticky="w", padx=(0, 6))
            for k in bg_keys:
                if cell == "direction":
                    ttk.Label(colf, text="上昇" if k.endswith("up") else "下落").pack(side="left")
                self._sty_color(colf, k)
            ttk.Button(f, text="仕様に戻す", command=lambda c=cell: self._sty_reset(c)).grid(row=r, column=5, sticky="w")
            r += 1
        ttk.Label(f, text="・フォントは assets/fonts/ のもの（.ttf・.otf・.ttc を置けば増えます）と Windows の游ゴシック・メイリオ・"
                          "BIZ UD など。英字だけのフォントは日本語が□になります。\n"
                          "・色は四角を押して選ぶか #1F3864 のように入れます。そのほかのセルの大きさ 0 は列ごとの仕様の大きさ（32〜40）。\n"
                          "・そのほかのセルの文字の色は黒い文字だけが変わり、◎〇☆× と騰落率のプラス赤／マイナス青はそのまま。"
                          "画像の大きさ（列の幅・行の高さ）は変わりません。",
                  foreground=DIM, wraplength=900, justify="left").grid(row=r, column=0, columnspan=6, sticky="w", pady=(6, 0))
        pv = ttk.Labelframe(f, text="見本（上昇・下落 2行ずつ。保存しなくても変えたとおりに出ます）", padding=6)
        pv.grid(row=r + 1, column=0, columnspan=6, sticky="nsew", pady=(8, 0))
        self.sty_pv = pv
        top = ttk.Frame(pv)
        top.pack(fill="x")
        self.sty_kind = tk.StringVar(value="judge")
        ttk.Radiobutton(top, text="的中記録の列", value="judge", variable=self.sty_kind,
                        command=self._sty_schedule).pack(side="left")
        ttk.Radiobutton(top, text="予想の列", value="predict", variable=self.sty_kind,
                        command=self._sty_schedule).pack(side="left", padx=8)
        ttk.Button(top, text="すべて仕様どおりに戻す", command=lambda: [self._sty_reset(c) for c in I.STYLE_CELLS]).pack(
            side="right")
        self.sty_preview = ttk.Label(pv, text="", anchor="nw", foreground=DIM)
        self.sty_preview.pack(fill="both", expand=True, pady=(6, 0))
        f.rowconfigure(r + 1, weight=1)
        f.columnconfigure(5, weight=1)
        self._sty_after = None
        self._sty_fonts = None                      # Pillow のフォント（見本で使い回す。見本を出すまで読まない）
        self._sty_shown = False
        for v in self.sty_vars.values():
            v.trace_add("write", lambda *_a: self._sty_schedule())
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self._sty_schedule(), add="+")
        self.loaders.append(self._load_image_style)
        self.savers.append(self._save_image_style)

    def _sty_color(self, parent: tk.Misc, key: str) -> None:
        v = tk.StringVar()
        self.sty_vars[key] = v
        sw = tk.Label(parent, text="    ", relief="solid", borderwidth=1, cursor="hand2")
        sw.pack(side="left", padx=(2, 2))
        sw.bind("<Button-1>", lambda _e, k=key: self._sty_pick_color(k))
        ttk.Entry(parent, textvariable=v, width=8).pack(side="left", padx=(0, 6))
        self.sty_swatches[key] = sw

        def paint(*_a):
            from stoppred.imaging import norm_color
            c = norm_color(v.get(), "")
            try:
                sw.configure(background=c or self.win.cget("background"), text="    " if c else " ? ")
            except tk.TclError:
                pass
        v.trace_add("write", paint)

    def _sty_pick_color(self, key: str) -> None:
        from tkinter import colorchooser

        from stoppred.imaging import STYLE_DEFAULTS, norm_color
        cur = norm_color(self.sty_vars[key].get(), STYLE_DEFAULTS[key])
        rgb, hx = colorchooser.askcolor(color=cur, parent=self.win, title="色を選ぶ")
        if hx:
            self.sty_vars[key].set(hx.upper())

    def _sty_font_label(self, path: str, cell: str) -> str:
        from stoppred.imaging import STYLE_SPEC_FONT
        if not path:
            return f"仕様どおり（{STYLE_SPEC_FONT[cell]}）"
        for label, p in self.sty_choices:
            if p == path:
                return label
        return Path(path).name + ("" if (self.root_dir / path).is_file() or Path(path).is_file() else "（見つからない）")

    def _sty_font_values(self, cell: str) -> list[str]:
        return [self._sty_font_label("", cell)] + [lab for lab, _ in self.sty_choices] + ["ファイルを選ぶ…"]

    def _sty_set_font(self, cell: str, path: str) -> None:
        self.sty_font_path = getattr(self, "sty_font_path", {})
        self.sty_font_path[cell] = path
        label = self._sty_font_label(path, cell)
        vals = self._sty_font_values(cell)
        if label not in vals:
            vals.insert(1, label)
        self.sty_font_boxes[cell].configure(values=vals)
        self.sty_vars[f"{cell}_font"].set(label)

    def _sty_font_picked(self, cell: str) -> None:
        label = self.sty_vars[f"{cell}_font"].get()
        if label == "ファイルを選ぶ…":
            p = filedialog.askopenfilename(parent=self.win, title="フォントのファイルを選ぶ",
                                           initialdir=str(self.root_dir / "assets" / "fonts"),
                                           filetypes=[("フォント", "*.ttf *.otf *.ttc"), ("すべて", "*.*")])
            self._sty_set_font(cell, p or self.sty_font_path.get(cell, ""))
            return
        path = ""
        for lab, p in self.sty_choices:
            if lab == label:
                path = p
        if label == self._sty_font_label(self.sty_font_path.get(cell, ""), cell):
            path = self.sty_font_path.get(cell, "")
        self.sty_font_path[cell] = path

    def _sty_reset(self, cell: str) -> None:
        from stoppred.imaging import STYLE_DEFAULTS
        for k, v in STYLE_DEFAULTS.items():
            if k.startswith(cell + "_"):
                if k.endswith("_font"):
                    self._sty_set_font(cell, "")
                else:
                    self.sty_vars[k].set(str(v))

    def _sty_current(self) -> dict[str, Any]:
        """画面の値 → [image_style] の形（読めない値はそのまま渡し、norm_style が仕様に戻す）。"""
        out: dict[str, Any] = {}
        for k, v in self.sty_vars.items():
            if k.endswith("_font"):
                out[k] = getattr(self, "sty_font_path", {}).get(k[:-5], "")
            else:
                out[k] = v.get().strip()
        return out

    def _sty_schedule(self) -> None:
        try:
            if self.nb.select() != str(self.sty_tab):
                return                                          # 見えていないときは描かない（軽く）
        except tk.TclError:
            return
        if self._sty_after:
            self.win.after_cancel(self._sty_after)
        self._sty_after = self.win.after(250, self._sty_draw)

    def _sty_draw(self) -> None:
        self._sty_after = None
        try:
            import PIL  # noqa: F401

            from stoppred import imaging as I
        except ImportError:
            self.sty_preview.configure(text="Pillow が無いので見本を出せません。setup.bat をもう一度流してください。")
            return
        judged = self.sty_kind.get() == "judge"
        cfg = self.ctl                                      # 列は「画像の列」タブで選んでいる並び（保存前でも）
        cfg = {**cfg, "image": {**cfg["image"], **{k: list(v) for k, v in getattr(self, "img_keys", {}).items()}}}
        if self._sty_fonts is None:
            self._sty_fonts = I.Fonts(self.root_dir, cfg["image"])
        try:
            w = self.sty_pv.winfo_width() - 20              # 枠の幅に合わせて縮める（見本の絵で枠が広がらないように）
            img = I.preview(self.root_dir, C.image_spec(cfg, judged), self._sty_current(), judged=judged,
                            fonts=self._sty_fonts, max_w=w if w > 300 else 900)
        except Exception as e:  # noqa: BLE001
            self.sty_preview.configure(image="", text=f"見本を描けませんでした: {e}")
            return
        self._sty_photo = _photo(img)
        self.sty_preview.configure(image=self._sty_photo, text="")

    def _load_image_style(self) -> None:
        from stoppred import imaging as I
        st = I.norm_style(self.ctl.get("image_style"))
        for k, v in st.items():
            if k.endswith("_font"):
                self._sty_set_font(k[:-5], v)
            else:
                self.sty_vars[k].set(str(v))

    def _save_image_style(self) -> bool:
        from stoppred import imaging as I
        cur = self._sty_current()
        bad = [k for k, v in cur.items() if (k.endswith("_bg") or k.endswith("_fg") or "_bg_" in k)
               and not I.norm_color(v, "")]
        for k, v in cur.items():
            if k.endswith("_size"):
                try:
                    float(v)
                except ValueError:
                    bad.append(k)
        if bad:
            names = {"bg": "セルの色", "fg": "文字の色", "size": "文字の大きさ"}
            msg = "、".join(f"{I.STYLE_CELLS[k.split('_')[0]]}の{names.get(k.split('_')[1], k)}" for k in bad)
            messagebox.showwarning("仲良し君", f"読めない値があります: {msg}\n色は #1F3864 のように、大きさは数字で入れてください。",
                                   parent=self.win)
            return False
        C.save_control(self.root_dir, {"image_style": I.style_changes(cur)}, replace=("image_style",))
        return True

    # ---- タブ: ファクトチェック ----------------------------------------------------
    def _tab_factcheck(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="ファクトチェック")
        ttk.Label(f, text="結果配信のファクトチェック: 答え合わせの ◎☆〇×・騰落率・100株損益・集計を数字から計算し直し、"
                          "予想と銘柄が合っているかを確かめます（out/<日付>/<パターン>/factcheck.json）。",
                  foreground=DIM, wraplength=800).grid(row=0, column=0, sticky="w")
        self.fc_auto = tk.BooleanVar()
        self.fc_gate = tk.BooleanVar()
        self.fc_cross = tk.BooleanVar()
        ttk.Checkbutton(f, text="答え合わせのたびに自動で確かめる（軽い。入力は読み直さない）",
                        variable=self.fc_auto).grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Checkbutton(f, text="食い違いがあれば結果を配信しない（_JUDGED を置かない・erume に送らない）",
                        variable=self.fc_gate).grid(row=2, column=0, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="ボタンで確かめるときは、入力の4本値（data/raw）とも照らす",
                        variable=self.fc_cross).grid(row=3, column=0, sticky="w", pady=(4, 0))
        self.loaders.append(self._load_factcheck)
        self.savers.append(self._save_factcheck)

    def _load_factcheck(self) -> None:
        fc = self.ctl["factcheck"]
        self.fc_auto.set(bool(fc.get("auto", True)))
        self.fc_gate.set(bool(fc.get("gate", False)))
        self.fc_cross.set(bool(fc.get("cross_check", True)))

    def _save_factcheck(self) -> bool:
        C.save_control(self.root_dir, {"factcheck": {"auto": self.fc_auto.get(), "gate": self.fc_gate.get(),
                                                     "cross_check": self.fc_cross.get()}})
        return True

    # ---- タブ: つながり（抽出ロイド君 in・erume out） -----------------------------
    def _tab_links(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="つながり")
        ttk.Label(f, text="抽出ロイド君（in: データを受け取る）と erume（out: 予想を渡す）が今動いていて、つながっているかを"
                          "メイン画面の上に出します。相手のフォルダから動いているプロセスがあれば「接続中」です。"
                          "調べるのは画面が開いていて最小化していないときだけで、変わったときだけ状況モニター"
                          "（out/monitor/gui.json の links）に書きます。",
                  foreground=DIM, wraplength=800).grid(row=0, column=0, columnspan=4, sticky="w")
        self.lk_on = tk.BooleanVar()
        self.lk_sec = tk.StringVar()
        self.lk_erume = tk.StringVar()
        self.lk_ex = tk.StringVar()
        ttk.Checkbutton(f, text="メイン画面の上につながり（in / out）を出す（外すと調べもしない）",
                        variable=self.lk_on).grid(row=1, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(f, text="確かめる間隔（秒。10 以上）:").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Spinbox(f, from_=10, to=3600, increment=10, width=8, textvariable=self.lk_sec).grid(
            row=2, column=1, sticky="w", pady=(6, 0), padx=4)
        for row, (label, var, hint) in enumerate((
                ("erume のフォルダ:", self.lk_erume,
                 "空なら [notify] の送り先 erume の cwd → config/gui.toml の image_dirs → 仲良し君・抽出ロイド君・T_N_E の隣の erume（名前は問わない）の順に探す。見つからなくても T_N_E があれば 仲良し君out に置けば erume が読む"),
                ("抽出ロイド君のフォルダ:", self.lk_ex, "空なら「抽出ロイド君」タブの output フォルダの1つ上")), start=3):
            ttk.Label(f, text=label).grid(row=row * 2 - 3, column=0, sticky="w", pady=(10, 0))
            ttk.Entry(f, textvariable=var).grid(row=row * 2 - 3, column=1, columnspan=2, sticky="ew", pady=(10, 0), padx=4)
            ttk.Button(f, text="参照…", command=lambda v=var: self._lk_browse(v)).grid(
                row=row * 2 - 3, column=3, sticky="e", pady=(10, 0))
            ttk.Label(f, text=hint, foreground=DIM, wraplength=600).grid(row=row * 2 - 2, column=1, columnspan=3, sticky="w", padx=4)
        self.lk_btn = ttk.Button(f, text="今すぐ確かめる（保存した設定で）", command=self._lk_check)
        self.lk_btn.grid(row=7, column=0, columnspan=4, sticky="w", pady=(12, 4))
        self.lk_out = tk.Text(f, height=10, wrap="word", font=self.fonts.get("mono"))
        self.lk_out.configure(state="disabled")
        self.lk_out.grid(row=8, column=0, columnspan=4, sticky="nsew")
        f.columnconfigure(2, weight=1)
        f.rowconfigure(8, weight=1)
        self.loaders.append(self._load_links)
        self.savers.append(self._save_links)

    def _lk_browse(self, var: tk.StringVar) -> None:
        d = filedialog.askdirectory(parent=self.win, initialdir=var.get() or str(self.root_dir.parent))
        if d:
            var.set(d)

    def _load_links(self) -> None:
        lc = self.ctl.get("links") or {}
        self.lk_on.set(bool(lc.get("enabled", True)))
        self.lk_sec.set(str(lc.get("interval_sec", 30)))
        self.lk_erume.set(str(lc.get("erume_dir", "") or ""))
        self.lk_ex.set(str(lc.get("extractor_dir", "") or ""))

    def _save_links(self) -> bool:
        try:
            sec = int(float(self.lk_sec.get().strip() or 30))
        except ValueError:
            messagebox.showerror("仲良し君", "確かめる間隔は数字（秒）で書いてください。", parent=self.win)
            return False
        C.save_control(self.root_dir, {"links": {"enabled": self.lk_on.get(), "interval_sec": max(10, sec),
                                                 "erume_dir": self.lk_erume.get().strip(),
                                                 "extractor_dir": self.lk_ex.get().strip()}})
        return True

    def _lk_check(self) -> None:
        from stoppred import links as L
        self.lk_btn.state(["disabled"])

        def work():
            try:
                res = L.check(self.root_dir)
                text = "\n".join(line for v in res.values() for line in [*v.lines(), ""])
            except Exception as e:  # noqa: BLE001
                text = f"確かめられませんでした: {type(e).__name__}: {e}"
            self.q.put(("links", text))
        threading.Thread(target=work, daemon=True).start()

    # ---- タブ: 一緒に起動（抽出ロイド君・仲良し君・erume） ------------------------
    def _tab_trio(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="一緒に起動")
        ttk.Label(f, text="抽出ロイド君・仲良し君・erumeのどれか1つを起動すると、残りも起動します（もう動いているものは"
                          "起動しません）。相手のアプリは相手自身の起動の入口（抽出ロイド君のstart_all.bat・erumeの"
                          "起動セットアップ.bat）で起動するので、相手のセットアップや二重起動防止もそのまま効きます。"
                          "フォルダは「つながり」タブと同じ決め方です。",
                  foreground=DIM, wraplength=820).grid(row=0, column=0, columnspan=4, sticky="w")
        self.tr = {k: tk.BooleanVar() for k in ("enabled", "extractor", "nakayoshi", "erume", "follow",
                                                "open_browser", "stop_together")}
        self.tr_check = tk.StringVar()
        self.tr_wait = tk.StringVar()
        rows = (("enabled", "どれかを起動したら、3つとも起動する（外すとそれぞれ単独で起動）", 0),
                ("extractor", "抽出ロイド君も起動する", 1),
                ("nakayoshi", "抽出ロイド君・erume が起動したら、仲良し君のメイン画面も開く", 1),
                ("erume", "erume も起動する（erume は最小化した窓で動きます。その窓を閉じると erume も止まります）", 1),
                ("follow", "抽出ロイド君・erume を先に起動したときも合わせる（仲良し君の自動読み込みが動いている間だけ）", 0),
                ("open_browser", "抽出ロイド君・erume のブラウザも開く", 0),
                ("stop_together", "stop_all.bat で、一緒に起動した抽出ロイド君・erume も止める（自分で起動したものは止めない）", 0))
        for i, (key, text, indent) in enumerate(rows, start=1):
            ttk.Checkbutton(f, text=text, variable=self.tr[key]).grid(row=i, column=0, columnspan=4, sticky="w",
                                                                    padx=(indent * 24, 0), pady=(6 if i == 1 else 2, 0))
        r = len(rows) + 1
        ttk.Label(f, text="起動を見る間隔（秒。5〜300）:").grid(row=r, column=0, sticky="w", pady=(8, 0))
        ttk.Spinbox(f, from_=5, to=300, increment=5, width=8, textvariable=self.tr_check).grid(
            row=r, column=1, sticky="w", pady=(8, 0), padx=4)
        ttk.Label(f, text="応答を待つ秒数（30〜900）:").grid(row=r + 1, column=0, sticky="w", pady=(4, 0))
        ttk.Spinbox(f, from_=30, to=900, increment=30, width=8, textvariable=self.tr_wait).grid(
            row=r + 1, column=1, sticky="w", pady=(4, 0), padx=4)
        bf = ttk.Frame(f)
        bf.grid(row=r + 2, column=0, columnspan=4, sticky="w", pady=(12, 4))
        self.tr_btn = ttk.Button(bf, text="今の様子を見る", command=lambda: self._tr_run("status"))
        self.tr_btn.pack(side="left")
        self.tr_go = ttk.Button(bf, text="今すぐ3つとも起動する（保存した設定で）", command=lambda: self._tr_run("start"))
        self.tr_go.pack(side="left", padx=8)
        self.tr_out = tk.Text(f, height=9, wrap="word", font=self.fonts.get("mono"))
        self.tr_out.configure(state="disabled")
        self.tr_out.grid(row=r + 3, column=0, columnspan=4, sticky="nsew")
        f.columnconfigure(2, weight=1)
        f.rowconfigure(r + 3, weight=1)
        self.loaders.append(self._load_trio)
        self.savers.append(self._save_trio)

    def _load_trio(self) -> None:
        from stoppred import trio as T
        cfg = T.trio_config(self.root_dir)
        for k, v in self.tr.items():
            v.set(bool(cfg[k]))
        self.tr_check.set(str(cfg["check_sec"]))
        self.tr_wait.set(str(cfg["wait_sec"]))

    def _save_trio(self) -> bool:
        try:
            chk = int(float(self.tr_check.get().strip() or 10))
            wait = int(float(self.tr_wait.get().strip() or 120))
        except ValueError:
            messagebox.showerror("仲良し君", "間隔・待つ秒数は数字（秒）で書いてください。", parent=self.win)
            return False
        vals: dict[str, Any] = {k: bool(v.get()) for k, v in self.tr.items()}
        vals.update(check_sec=min(300, max(5, chk)), wait_sec=min(900, max(30, wait)))
        C.save_control(self.root_dir, {"trio": vals})
        return True

    def _tr_run(self, action: str) -> None:
        from stoppred import trio as T
        self.tr_btn.state(["disabled"])
        self.tr_go.state(["disabled"])
        if action == "start":
            ok = T.spawn_background(self.root_dir, "nakayoshi")
            text = ("3つのうち止まっているものを起動しています（別の処理で流しています。結果は logs/launcher.log）。"
                    "少ししてから「今の様子を見る」を押してください。" if ok else
                    "起動しませんでした（一緒に起動が「使わない」設定か、起動するアプリが選ばれていません）。")
            self.q.put(("trio", text))
            return

        def work():
            try:
                text = "\n".join(f"{m} {t}" for m, t in T.status_lines(self.root_dir))
            except Exception as e:  # noqa: BLE001
                text = f"確かめられませんでした: {type(e).__name__}: {e}"
            self.q.put(("trio", text))
        threading.Thread(target=work, daemon=True).start()

    # ---- タブ: 保存先（T_N_E） ----------------------------------------------------
    def _tab_tne(self) -> None:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="保存先（T_N_E）")
        ttk.Label(f, text="ツールどうしの受け渡しは T_N_E フォルダにまとめます。データを送るときは「ツール名in」に置き、"
                          "取りに行くときは「ツール名out」を探します（抽出ロイド君in・抽出ロイド君out・仲良し君in・"
                          "仲良し君out・erumein・erumeout）。T_N_E が無いうちは何もしません。「セット」で作ります。"
                          "抽出ロイド君out/manifest（取得記録）があれば、予想のデータはいつもそこから集めます。",
                  foreground=DIM, wraplength=820).grid(row=0, column=0, columnspan=4, sticky="w")
        self.tn_on = tk.BooleanVar()
        self.tn_root = tk.StringVar()
        self.tn_raw = tk.BooleanVar()
        self.tn_in = tk.BooleanVar()
        self.tn_types = tk.BooleanVar()
        self.tn_imgs = tk.BooleanVar()
        self.tn_auto = tk.BooleanVar()
        ttk.Checkbutton(f, text="T_N_E を使う（外すと読みも書きもしない）", variable=self.tn_on).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(f, text="T_N_E の場所:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(f, textvariable=self.tn_root).grid(row=2, column=1, sticky="ew", pady=(8, 0), padx=4)
        ttk.Button(f, text="参照…", command=self._tn_browse).grid(row=2, column=2, sticky="e", pady=(8, 0))
        ttk.Button(f, text="既定に戻す", command=lambda: self.tn_root.set("")).grid(row=2, column=3, sticky="e",
                                                                                  pady=(8, 0), padx=(4, 0))
        ttk.Label(f, text="空ならデスクトップの T_N_E（デスクトップの場所は Windows に聞くので、OneDrive に移していても合います）。"
                          "T_N_E を別の場所・別の名前にしたいときは、ここにそのフォルダを書きます。",
                  foreground=DIM, wraplength=700).grid(row=3, column=1, columnspan=3, sticky="w", padx=4)
        for row, (var, text) in enumerate((
                (self.tn_raw, "取りに行く: 抽出ロイド君out/Raw/<日付>原本（抽出したまま）・<日付>加工（output の Excel）"),
                (self.tn_in, "取りに行く: 仲良し君in の日付フォルダ（ほかのツールが仲良し君に送ったデータ）"),
                (self.tn_types, "保存する: 仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/ に予想タイプ別の予想・使った値・使ったデータ"),
                (self.tn_imgs, "保存する: 仲良し君out/提供画像/予想画像・結果画像/<予想日>.png（erume が読む）と <予想日>_<予想の時刻>.png"),
                (self.tn_auto, "自動で書く: 「画像を書き出す」を押さなくても、予想・答え合わせのたびに翌日ストップの画像を書いて置く（erume が朝に読む。T_N_E が無い PC では書かない）")), start=4):
            ttk.Checkbutton(f, text=text, variable=var).grid(row=row, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(f, text="取りに行くのは前日（前営業日）と当日の日付のフォルダだけです（日付は 2026-12-13 の形。"
                          "ほかの書き方も読みます）。抽出ロイド君の保存先そのものは抽出ロイド君の設定で決まり、"
                          "仲良し君からは変えられません。",
                  foreground=DIM, wraplength=820).grid(row=9, column=0, columnspan=4, sticky="w", pady=(6, 0))
        bar = ttk.Frame(f)
        bar.grid(row=10, column=0, columnspan=4, sticky="w", pady=(10, 4))
        self.tn_btn = ttk.Button(bar, text="セット（保存してから T_N_E と中のフォルダを作る。あるものはそのまま）",
                                 command=self._tn_set)
        self.tn_btn.pack(side="left")
        ttk.Button(bar, text="場所を見る", command=self._tn_show).pack(side="left", padx=6)
        ttk.Button(bar, text="フォルダを開く", command=self._tn_open).pack(side="left")
        self.tn_out = tk.Text(f, height=12, wrap="word", font=self.fonts.get("mono"))
        self.tn_out.configure(state="disabled")
        self.tn_out.grid(row=11, column=0, columnspan=4, sticky="nsew")
        f.columnconfigure(1, weight=1)
        f.rowconfigure(11, weight=1)
        self.loaders.append(self._load_tne)
        self.savers.append(self._save_tne)

    def _tn_browse(self) -> None:
        from stoppred import tne
        d = filedialog.askdirectory(parent=self.win, initialdir=self.tn_root.get() or str(tne.desktop()))
        if d:
            self.tn_root.set(d)

    def _tn_text(self, text: str) -> None:
        self.tn_out.configure(state="normal")
        self.tn_out.delete("1.0", "end")
        self.tn_out.insert("end", text)
        self.tn_out.configure(state="disabled")

    def _load_tne(self) -> None:
        from stoppred import tne
        tc = tne.config(ctl=self.ctl)
        self.tn_on.set(tc["enabled"])
        self.tn_root.set(tc["root"])
        self.tn_raw.set(tc["read_raw"])
        self.tn_in.set(tc["read_in"])
        self.tn_types.set(tc["save_types"])
        self.tn_imgs.set(tc["save_images"])
        self.tn_auto.set(tc["auto_images"])

    def _save_tne(self) -> bool:
        C.save_control(self.root_dir, {"tne": {"enabled": self.tn_on.get(), "root": self.tn_root.get().strip(),
                                               "read_raw": self.tn_raw.get(), "read_in": self.tn_in.get(),
                                               "save_types": self.tn_types.get(),
                                               "save_images": self.tn_imgs.get(),
                                               "auto_images": self.tn_auto.get()}})
        return True

    def _tn_show(self) -> None:
        from stoppred import tne
        self._save_tne()
        self._tn_text("\n".join(tne.describe(self.root_dir)))

    def _tn_open(self) -> None:
        import os
        import subprocess
        import sys
        from stoppred import tne
        self._save_tne()
        p = tne.tne_root(tne.config(self.root_dir))
        if not p.is_dir():
            self._tn_text(f"{p} はまだありません。「セット」で作ります。")
            return
        try:
            if os.name == "nt":
                os.startfile(str(p))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)])
        except OSError as e:
            self._tn_text(f"フォルダを開けませんでした: {e}\n場所: {p}")

    def _tn_set(self) -> None:
        from stoppred import tne
        self._save_tne()
        self.tn_btn.state(["disabled"])
        self._tn_text("作っています…")

        def work():
            try:
                res = tne.setup(self.root_dir)
                text = "\n".join(tne.setup_lines(res) + [""] + tne.describe(self.root_dir))
            except Exception as e:  # noqa: BLE001
                text = f"フォルダを作れませんでした: {type(e).__name__}: {e}"
            self.q.put(("tne", text))
        threading.Thread(target=work, daemon=True).start()

    # ---- タブ: erume の配信（配信の時刻・予約のしかた・配信先のタグ） ----------------
    ER_TIMES = {"now": "すぐ", "same": "前回と同じ"}

    def _tab_erume(self) -> None:
        from stoppred.gui import state as S
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text="erume の配信")
        self.er_tab = f
        ttk.Label(f, text="エルメへの配信のしかたを仲良し君から決めます。上は「予想を出す」「結果を出す」の erume の工程で"
                          "毎回渡すもの（この PC の config/gui.local.toml）。下は erume 自身の設定（erume の config/config.json と"
                          " config/tags.json）で、erume の一括セットアップと同じ確かめ方で保存し、erume が .bak を残します。"
                          "配信登録は今までどおり erume の操作画面の「配信前の確認」で承認したときだけです。",
                  foreground=DIM, wraplength=900).grid(row=0, column=0, sticky="w")
        top = ttk.LabelFrame(f, text="仲良し君から頼むとき（予想を出す・結果を出す）", padding=6)
        top.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.er_mode = tk.StringVar()
        self.er_test = tk.BooleanVar()
        self.er_when = {"predict": tk.StringVar(), "result": tk.StringVar()}
        ttk.Label(top, text="予約のしかた:").grid(row=0, column=0, sticky="nw")
        modes = ttk.Frame(top)
        modes.grid(row=0, column=1, columnspan=3, sticky="w")
        for k, text in S.ERUME_MODES.items():
            ttk.Radiobutton(modes, text=text, value=k, variable=self.er_mode).pack(anchor="w", padx=4)
        for r, (which, label, ex) in enumerate((("predict", "朝の配信の時刻:", "07:00"),
                                                ("result", "結果の配信の時刻:", "22:00")), start=1):
            ttk.Label(top, text=label).grid(row=r, column=0, sticky="w", pady=(4, 0))
            ttk.Combobox(top, textvariable=self.er_when[which], width=18, values=[*S.TIMING_CHOICES, ex]).grid(
                row=r, column=1, sticky="w", padx=4, pady=(4, 0))
        ttk.Label(top, text="「erumeの設定どおり」は下の erume の時刻。07:00 のように書けば\nその時刻に予約（配信まで10分以上あること）",
                  foreground=DIM).grid(row=1, column=2, rowspan=2, columnspan=2, sticky="w", padx=(8, 0))
        ttk.Checkbutton(top, text="テスト用のタグに送る（本番の友だちには送らない。下の「テスト用」のタグの人だけ）",
                        variable=self.er_test).grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))

        low = ttk.LabelFrame(f, text="erume の設定（erume に保存）", padding=6)
        low.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        self.er_info = ttk.Label(low, text="このタブを開くと erume から読み込みます", foreground=DIM, wraplength=880)
        self.er_info.grid(row=0, column=0, columnspan=6, sticky="w")
        self.er_send = {"morning": tk.StringVar(), "result": tk.StringVar()}
        self.er_title = {"morning": tk.StringVar(), "result": tk.StringVar()}
        for r, (kind, label, ex) in enumerate((("morning", "朝の配信", "07:00"), ("result", "結果の配信", "22:00")), start=1):
            ttk.Label(low, text=f"{label}  時刻:").grid(row=r, column=0, sticky="w", pady=(4, 0))
            ttk.Combobox(low, textvariable=self.er_send[kind], width=12, values=[*self.ER_TIMES.values(), ex]).grid(
                row=r, column=1, sticky="w", padx=4, pady=(4, 0))
            ttk.Label(low, text="管理用タイトル:").grid(row=r, column=2, sticky="e", pady=(4, 0))
            ttk.Entry(low, textvariable=self.er_title[kind], width=22).grid(row=r, column=3, sticky="w", padx=4, pady=(4, 0))
        ttk.Label(low, text="{md} は 12月10日、{date} は 2026/12/10", foreground=DIM).grid(row=1, column=4, rowspan=2,
                                                                                      columnspan=2, sticky="w")
        ttk.Label(low, text="配信先のタグ（クリックで選ぶ・外す。どれか1つでも付いている人に送る。エルメのタグ名と一字一句同じに）:").grid(
            row=3, column=0, columnspan=6, sticky="w", pady=(8, 2))
        self.er_lb: dict[str, tk.Listbox] = {}
        from stoppred.erume_deliver import TAG_KINDS
        for i, (kind, label) in enumerate(TAG_KINDS.items()):
            box = ttk.Frame(low)
            box.grid(row=4, column=i * 2, columnspan=2, sticky="nsew", padx=(0, 8))
            ttk.Label(box, text=label).pack(anchor="w")
            lb = tk.Listbox(box, selectmode="multiple", exportselection=False, height=6, activestyle="none")
            sb = ttk.Scrollbar(box, orient="vertical", command=lb.yview)
            lb.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            lb.pack(side="left", fill="both", expand=True)
            self.er_lb[kind] = lb
        add = ttk.Frame(low)
        add.grid(row=5, column=0, columnspan=6, sticky="w", pady=(4, 0))
        self.er_new = tk.StringVar()
        ttk.Label(add, text="タグを足す:").pack(side="left")
        e = ttk.Entry(add, textvariable=self.er_new, width=20)
        e.pack(side="left", padx=4)
        e.bind("<Return>", lambda _e: self._er_add_tag())
        ttk.Button(add, text="一覧に足す", command=self._er_add_tag).pack(side="left")
        self.er_reload_btn = ttk.Button(add, text="erume から読み直す", command=self._er_read)
        self.er_reload_btn.pack(side="left", padx=(16, 4))
        self.er_dry_btn = ttk.Button(add, text="変わる項目を見る（保存しない）", command=self._er_dry)
        self.er_dry_btn.pack(side="left")
        self.er_out = tk.Text(low, height=4, wrap="word", font=self.fonts.get("mono"))
        self.er_out.configure(state="disabled")
        self.er_out.grid(row=6, column=0, columnspan=6, sticky="nsew", pady=(6, 0))
        for c in range(6):
            low.columnconfigure(c, weight=1)
        low.rowconfigure(6, weight=1)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(2, weight=1)
        self.er_cur: dict[str, Any] | None = None       # erume から読んだ設定（読めていなければ None。保存しない）
        self.er_busy = False
        self.nb.bind("<<NotebookTabChanged>>", self._er_tab_changed, add="+")
        self.loaders.append(self._load_erume)
        self.savers.append(self._save_erume)

    def _er_tab_changed(self, _e: Any = None) -> None:
        """erume の設定は、このタブを初めて開いたときだけ読む（設定ウィンドウを開くたびに erume を流さない）。"""
        try:
            if self.nb.select() == str(self.er_tab) and self.er_cur is None and not self.er_busy:
                self._er_read()
        except tk.TclError:
            pass

    def _er_text(self, text: str) -> None:
        self.er_out.configure(state="normal")
        self.er_out.delete("1.0", "end")
        self.er_out.insert("1.0", text)
        self.er_out.configure(state="disabled")

    def _er_buttons(self, on: bool) -> None:
        for b in (self.er_reload_btn, self.er_dry_btn):
            b.state(["!disabled"] if on else ["disabled"])

    def _er_read(self) -> None:
        from stoppred import erume_deliver as E
        self.er_busy = True
        self._er_buttons(False)
        self.er_info.configure(text="erume から読み込んでいます…")

        def work():
            try:
                res = E.read_settings(self.root_dir)
            except Exception as e:  # noqa: BLE001
                res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            self.q.put(("erume_read", res))
        threading.Thread(target=work, daemon=True).start()

    def _er_show(self, res: dict[str, Any]) -> None:
        self.er_busy = False
        self._er_buttons(True)
        if not res.get("ok"):
            self.er_cur = None
            self.er_info.configure(text=f"✗ erume の設定を読めませんでした: {res.get('error', '')}\n"
                                        "直し方: 「つながり」タブで erume のフォルダを決めてから「erume から読み直す」。"
                                        "読めていないあいだは erume の設定は保存しません（上の欄は保存します）。")
            return
        s = res["settings"]
        self.er_cur = s
        self.er_info.configure(text=f"erume: {res['dir']}（{res['how']}）" + (f"\n⚠ {res['warning']}" if res.get("warning") else ""))
        for kind in ("morning", "result"):
            d = (s.get("deliveries") or {}).get(kind) or {}
            v = str(d.get("sendTime", "now"))
            self.er_send[kind].set(self.ER_TIMES.get(v, v))
            self.er_title[kind].set(str(d.get("nameFormat", "")))
        tags = s.get("tags") or {}
        known: list[str] = []
        for kind in self.er_lb:
            for t in tags.get(kind) or []:
                if t not in known:
                    known.append(t)
        for kind, lb in self.er_lb.items():
            lb.delete(0, "end")
            for i, t in enumerate(known):
                lb.insert("end", t)
                if t in (tags.get(kind) or []):
                    lb.selection_set(i)
        self._er_text("")

    def _er_add_tag(self) -> None:
        from stoppred.erume_deliver import clean_tags
        for t in clean_tags(self.er_new.get()):
            for lb in self.er_lb.values():
                if t not in lb.get(0, "end"):
                    lb.insert("end", t)
        self.er_new.set("")

    def _er_values(self) -> dict[str, Any]:
        new: dict[str, Any] = {"deliveries": {}, "tags": {}}
        for kind in ("morning", "result"):
            new["deliveries"][kind] = {"sendTime": self.er_send[kind].get().strip(),
                                       "nameFormat": self.er_title[kind].get().strip()}
        for kind, lb in self.er_lb.items():
            new["tags"][kind] = [lb.get(i) for i in lb.curselection()]
        return new

    def _er_dry(self) -> None:
        from stoppred import erume_deliver as E
        if self.er_cur is None:
            self._er_text("erume の設定をまだ読めていません。「erume から読み直す」を押してください。")
            return
        r = E.apply_settings(self.root_dir, self._er_values(), dry_run=True, current=self.er_cur)
        self._er_text(r["output"] if r["ok"] else f"✗ {r['error']}\n{r['output']}")

    def _load_erume(self) -> None:
        from stoppred.gui import state as S
        bs = S.bulk_settings(S.gui_config(self.root_dir))
        self.er_mode.set(bs["erume_mode"])
        self.er_test.set(bs["erume_test"])
        for which in ("predict", "result"):
            self.er_when[which].set(bs[f"{which}_time"])

    def _save_erume(self) -> bool:
        from stoppred import erume_deliver as E
        from stoppred.gui import stats as T
        when = {}
        for which, label in (("predict", "朝の配信"), ("result", "結果の配信")):
            v = self.er_when[which].get().strip()
            try:
                E.norm_timing(v)
            except ValueError as e:
                messagebox.showerror("仲良し君", f"{label}の時刻: {e}", parent=self.win)
                return False
            when[f"bulk_{which}_time"] = v
        T.save_local(self.root_dir, bulk_erume_mode=self.er_mode.get() or "register",
                     bulk_erume_test=bool(self.er_test.get()), **when)
        if self.er_cur is None:                         # erume を読めていなければ erume には書かない
            return True
        r = E.apply_settings(self.root_dir, self._er_values(), current=self.er_cur)
        if not r["ok"]:
            self._er_text(f"✗ {r['error']}\n{r['output']}")
            messagebox.showerror("仲良し君", f"erume の設定を保存できませんでした:\n{r['error']}\n{r['output'][-600:]}",
                                 parent=self.win)
            return False
        self._er_text(r["output"])
        if r["changed"]:
            self._er_read()                              # erume が書いた値を読み直して表示を合わせる
        return True

    TABS: list[Callable[["SettingsWindow"], None]] = [_tab_extractor, inputs_tab.make, _tab_trigger, _tab_options, _tab_count,
                                                       _tab_image,
                                                       _tab_image_style, _tab_factcheck, _tab_links, _tab_trio, _tab_tne,
                                                       _tab_erume]

    # ---- 読み書き ----------------------------------------------------------
    def load(self) -> None:
        self.ctl = C.load_control(self.root_dir)
        for f in self.loaders:
            f()
        self.status.configure(text=f"設定ファイル: {self.root_dir / 'config' / X.LOCAL_CONFIG}・"
                                   f"{self.root_dir / 'config' / C.LOCAL}")

    def save(self) -> bool:
        for f in self.savers:
            if not f():
                return False
        self.ctl = C.load_control(self.root_dir)
        self.status.configure(text=f"保存しました → config/{X.LOCAL_CONFIG}・config/{C.LOCAL}")
        if self.on_saved:
            self.on_saved()
        return True

    def _load_extractor(self) -> None:
        st = X.load_settings(self.root_dir)
        self.use_var.set(st.use_extractor)
        self.auto_var.set(st.auto_extract)
        self.gap_var.set(st.gapfill)
        self.release_var.set(st.release_times)
        self.koyashi_cb.set(K.MODE_TEXT[st.koyashi])
        try:
            from stoppred.collect import load_collect_config
            from stoppred.core.dayfolders import folders_config
            fc = folders_config(load_collect_config(self.root_dir))
            self.folders_var.set(fc["enabled"])
            self.daycheck_var.set(fc["daycheck"])
        except Exception:  # noqa: BLE001
            pass
        try:
            from stoppred.collect import extractor_out_dir, load_collect_config
            p = extractor_out_dir(load_collect_config(self.root_dir), self.root_dir, tne=False)
            self.path_var.set(str(p))
        except Exception:  # noqa: BLE001
            self.path_var.set(st.extractor_out)
        self._sync()

    def _sync(self) -> None:
        for w in (self.auto_chk, self.gap_chk, self.release_chk, self.folders_chk):  # gap_chk は auto_chk と一緒に使う
            w.state(["!disabled"] if self.use_var.get() else ["disabled"])

    def _save_extractor(self) -> bool:
        raw = self.path_var.get().strip()
        out = X.normalize(Path(raw)) if raw else None
        if out is not None and self.use_var.get() and not out.is_dir():
            if not messagebox.askyesno("仲良し君", f"このフォルダはありません:\n{out}\n\nこのまま保存しますか？",
                                       parent=self.win):
                return False
        p = X.save_settings(self.root_dir, use_extractor=self.use_var.get(), auto_extract=self.auto_var.get(),
                            gapfill=self.gap_var.get(), release_times=self.release_var.get(),
                            koyashi=K.MODES[max(0, self.koyashi_cb.current())],
                            extractor_out=out if out is not None else None,
                            folders={"enabled": bool(self.folders_var.get()), "daycheck": bool(self.daycheck_var.get())})
        if out is not None:
            self.path_var.set(str(out))
        return p is not None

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
        for b in (self.find_btn, self.deep_btn, self.inspect_btn, self.koyashi_btn):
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

    def check_koyashi(self) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self._write("肥しの窓口を調べています …")
        threading.Thread(target=lambda: self.q.put(("inspected", K.check())), daemon=True).start()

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
                elif msg[0] == "inputs_files":
                    self.inputs_tab.show_files(msg[1], msg[2])
                elif msg[0] == "inputs_sheets":
                    self.inputs_tab.show_sheets(msg[1], msg[2])
                elif msg[0] == "links":
                    self.lk_btn.state(["!disabled"])
                    self.lk_out.configure(state="normal")
                    self.lk_out.delete("1.0", "end")
                    self.lk_out.insert("1.0", msg[1])
                    self.lk_out.configure(state="disabled")
                elif msg[0] == "trio":
                    self.tr_btn.state(["!disabled"])
                    self.tr_go.state(["!disabled"])
                    self.tr_out.configure(state="normal")
                    self.tr_out.delete("1.0", "end")
                    self.tr_out.insert("1.0", msg[1])
                    self.tr_out.configure(state="disabled")
                elif msg[0] == "erume_read":
                    self._er_show(msg[1])
                elif msg[0] == "tne":
                    self.tn_btn.state(["!disabled"])
                    self._tn_text(msg[1])
                elif msg[0] == "inspected":
                    self._set_busy(False)
                    self._write("\n".join(msg[1]))
        except queue.Empty:
            pass
        try:
            self.win.after(150, self._poll)
        except tk.TclError:
            pass


def _photo(img) -> Any:
    """Pillow の絵 → tkinter の絵。PIL.ImageTk が無い Pillow（Linux の配布物など）でも、
    PNG にして tk.PhotoImage で読む（Tk 8.6 は PNG を読める）。"""
    try:
        from PIL import ImageTk
        return ImageTk.PhotoImage(img)
    except ImportError:
        import base64
        import io
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return tk.PhotoImage(data=base64.b64encode(buf.getvalue()))


def open_settings(parent: tk.Misc, root_dir: Path, **kw: Any) -> SettingsWindow:
    return SettingsWindow(parent, root_dir, **kw)


__all__ = ["SettingsWindow", "open_settings"]
