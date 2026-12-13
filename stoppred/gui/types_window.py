"""「予想タイプの一覧」ウィンドウ（管理側が見る画面。tkinter）。

  一覧         短期 1〜16・長期 L1〜L11（ユーザーの表の文言のまま）＋ オン／オフ・データの判定・いま足りないもの・的中率
  データが増えればできる分析   G1〜G11（足すデータ・できる分析）と、いまのデータの有無。全部そろったら「使える」
  集計（管理用） 全タイプ×方向の全項目（共通の項目 ＋ 型ごとの項目。30件未満は「検証中」）
  明細（全項目） 1予想1行の全部の列（タイプ・状態で絞れる）
  書き出し     集計・明細・一覧を Excel / CSV に（export の「予想タイプの…」と同じ中身）

重さ: 開いたときと「読み直す」を押したときに、設定ファイルと SQLite を読むだけ（ファイルの中身・入力は読まない）。
明細は画面に出すのを新しい順の MAX_ROWS 行までにする（書き出しは全部）。
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import messagebox, ttk

from stoppred import ptypes as P

MAX_ROWS = 3000
ON_TEXT = {True: "✓ オン", False: "✗ オフ"}       # オンとオフを見分けやすく（記号つき）
STATE_TEXT = {"ok": "そろっている", "partial": "使える（足りないものあり）", "missing": "データ不足"}


def _fmt(v: Any, key: str = "") -> str:
    if v is None:
        return ""
    try:
        import math
        if isinstance(v, float) and math.isnan(v):
            return ""
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, float):
        if key in ("pnl_100", "entry_px", "exit_px", "target_px"):
            return f"{v:,.0f}"
        if key in ("score", "avg_streak", "avg_peak_days", "turnover", "peak_days", "confidence_pct"):
            return f"{v:.2f}".rstrip("0").rstrip(".")
        if key in ("picks", "judged", "pending", "hits"):
            return f"{int(v)}"
        return f"{v:+.1%}" if key in ("ret", "gain", "excess", "avg_gain", "avg_win", "avg_loss", "worst", "mfe",
                                      "mae", "gap", "avg_gap", "avg_excess", "avg_mfe", "avg_mae", "max_drawdown",
                                      "interim_gain") else f"{v:.0%}"
    return str(v)


class TypesWindow:
    def __init__(self, parent: tk.Misc, root: Path, *, fonts: dict | None = None,
                 run_job: Callable[[str], None] | None = None, open_path: Callable[[Path], None] | None = None,
                 day: Callable[[], Any] | None = None):
        self.root = Path(root)
        self.run_job = run_job
        self.open_path = open_path
        self.day = day
        self.w = tk.Toplevel(parent)
        self.w.title("予想タイプの一覧（管理用）")
        self.w.geometry("1280x720")
        self.enabled: dict[str, bool] = {}
        self.state_of: dict[str, str] = {}              # タイプごとのデータの判定（ok/partial/missing）
        self.cat = P.load_catalog(self.root)
        top = ttk.Frame(self.w, padding=(8, 6))
        top.pack(fill="x")
        ttk.Label(top, text="予想のあとに、オンのタイプを全部流して結果を残します（データ不足のタイプは飛ばす）。"
                            "行をダブルクリックでオン／オフ。").pack(side="left")
        ttk.Button(top, text="読み直す", command=self.reload).pack(side="right")
        ttk.Button(top, text="Excel / CSV に書き出す", command=self.export).pack(side="right", padx=4)
        ttk.Button(top, text="今日の分を流す", command=lambda: self._job("types_run")).pack(side="right")
        ttk.Button(top, text="答え合わせ", command=lambda: self._job("types_judge")).pack(side="right", padx=4)
        self.nb = ttk.Notebook(self.w)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.t_types = self._tree("一覧", ("on", "id", "title", "period", "aim", "data", "stocks", "status",
                                         "state", "missing", "rate"),
                                  ("オン／オフ", "番号", "予想タイプ", "期間", "狙う動き・考え方", "主に使うデータ", "浮かぶ銘柄の型",
                                   "実装・足りないデータ（表）", "データの判定", "いま足りないもの", "的中率（件数）"),
                                  (78, 44, 210, 90, 230, 230, 260, 170, 120, 220, 110))
        self.t_types.bind("<Double-1>", self._toggle)
        bar = ttk.Frame(self.t_types.master.master)
        bar.pack(fill="x", side="bottom", before=self.t_types.master)
        ttk.Button(bar, text="選んだタイプをオン", command=lambda: self._set_selected(True)).pack(side="left", padx=2, pady=3)
        ttk.Button(bar, text="選んだタイプをオフ", command=lambda: self._set_selected(False)).pack(side="left", padx=2)
        ttk.Button(bar, text="全部オン", command=lambda: self._all(True)).pack(side="left", padx=(12, 2))
        ttk.Button(bar, text="全部オフ", command=lambda: self._all(False)).pack(side="left", padx=2)
        ttk.Button(bar, text="保存（次の予想から効く）", command=lambda: self.save()).pack(side="left", padx=2)
        ttk.Button(bar, text="説明（予想タイプ一覧.md）", command=self._doc).pack(side="right", padx=2)
        self.t_genres = self._tree("データが増えればできる分析", ("id", "title", "data", "analysis", "stocks", "state", "missing"),
                                   ("番号", "ジャンル", "足すデータ", "できる分析", "浮かぶ銘柄の型・狙う動き", "いま", "足りないデータ"),
                                   (50, 150, 300, 300, 300, 150, 300))
        from stoppred.ptypes.report import DETAIL_HEADERS, SUMMARY_HEADERS
        self.sum_keys = [k for k in SUMMARY_HEADERS]
        self.t_sum = self._tree("集計（管理用）", tuple(self.sum_keys), tuple(SUMMARY_HEADERS.values()),
                                tuple(140 if k in ("title", "band_rates", "monthly", "by_listing_days", "overlap_with")
                                      else 90 for k in self.sum_keys))
        self.det_keys = [k for k in DETAIL_HEADERS]
        self.t_det = self._tree("明細（全項目）", tuple(self.det_keys), tuple(DETAIL_HEADERS.values()),
                                tuple(150 if k in ("title", "why", "extra") else 85 for k in self.det_keys))
        flt = ttk.Frame(self.t_det.master.master)
        flt.pack(fill="x", side="top", before=self.t_det.master)
        ttk.Label(flt, text="タイプ").pack(side="left")
        self.f_type = ttk.Combobox(flt, width=36, state="readonly",
                                   values=["全部"] + [f"{t.id} {t.title}" for t in self.cat["types"]])
        self.f_type.set("全部")
        self.f_type.pack(side="left", padx=4)
        ttk.Label(flt, text="状態").pack(side="left")
        self.f_state = ttk.Combobox(flt, width=14, state="readonly", values=["全部", "答え合わせ済み", "結果待ち", "結果なし"])
        self.f_state.set("全部")
        self.f_state.pack(side="left", padx=4)
        self.f_type.bind("<<ComboboxSelected>>", lambda e: self._fill_detail())
        self.f_state.bind("<<ComboboxSelected>>", lambda e: self._fill_detail())
        self.det_note = ttk.Label(flt, text="")
        self.det_note.pack(side="left", padx=8)
        self.note = ttk.Label(self.w, text="", foreground="#555")
        self.note.pack(fill="x", padx=8, pady=(0, 6))
        self.detail_df = None
        self.reload()

    # ------------------------------------------------------------------ 部品
    def _tree(self, title: str, keys: tuple, heads: tuple, widths: tuple) -> ttk.Treeview:
        frame = ttk.Frame(self.nb)
        self.nb.add(frame, text=title)
        inner = ttk.Frame(frame)
        inner.pack(fill="both", expand=True)
        tv = ttk.Treeview(inner, columns=keys, show="headings", selectmode="extended")
        for k, h, wd in zip(keys, heads, widths):
            tv.heading(k, text=h)
            tv.column(k, width=wd, stretch=False, anchor="w")
        ys = ttk.Scrollbar(inner, orient="vertical", command=tv.yview)
        xs = ttk.Scrollbar(inner, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        inner.rowconfigure(0, weight=1)
        inner.columnconfigure(0, weight=1)
        tv.tag_configure("off", foreground="#999")
        tv.tag_configure("missing", foreground="#b06000")
        tv.tag_configure("ok", foreground="#00663a")
        return tv

    # ------------------------------------------------------------------ 読む
    def reload(self) -> None:
        self.cat = P.load_catalog(self.root)
        self.enabled = P.enabled_map(self.root, self.cat)
        probe = P.DataProbe(self.root)
        try:
            from stoppred.ptypes.report import detail, summary
            summ = summary(self.root)
            self.detail_df = detail(self.root)
        except Exception as e:  # noqa: BLE001
            summ, self.detail_df = None, None
            self.note.configure(text=f"集計を読めませんでした: {type(e).__name__}: {e}")
        rate: dict[str, str] = {}
        if summ is not None and len(summ):
            for r in summ.to_dict("records"):
                if r["direction"] in ("all",) or r["type_id"] not in rate:
                    hr = r.get("hit_rate")
                    rate[r["type_id"]] = ("—" if hr is None or hr != hr else f"{hr:.0%}") + f"（{r.get('judged') or 0}）"
        self.t_types.delete(*self.t_types.get_children())
        for x in self.cat["types"]:
            state, missing = P.readiness(probe, x)
            on = self.enabled.get(x.id, True)
            self.state_of[x.id] = state
            self.t_types.insert("", "end", iid=x.id, tags=self._tags(x.id),
                                values=(ON_TEXT[on], x.id, x.title, x.get("period"),
                                        x.get("aim") or x.get("idea"), x.get("data"), x.get("stocks"),
                                        x.get("status") or x.get("missing"), STATE_TEXT[state], "・".join(missing),
                                        rate.get(x.id, "")))
        self.t_genres.delete(*self.t_genres.get_children())
        ready = []
        for g in self.cat["genres"]:
            state, missing = P.readiness(probe, g)
            if state == "ok":
                ready.append(g.title)
            self.t_genres.insert("", "end", iid=g.id, tags=("ok",) if state == "ok" else ("missing",),
                                 values=(g.id, g.title, g.get("data"), g.get("analysis"), g.get("stocks"),
                                         "使える（データがそろった）" if state == "ok" else STATE_TEXT[state],
                                         "・".join(missing)))
        self.t_sum.delete(*self.t_sum.get_children())
        if summ is not None:
            for i, r in enumerate(summ.to_dict("records")):
                self.t_sum.insert("", "end", iid=f"s{i}", values=[_fmt(r.get(k), k) for k in self.sum_keys],
                                  tags=("off",) if not r.get("picks") else ())
        self._fill_detail()
        n_on = sum(1 for v in self.enabled.values() if v)
        msg = f"オン {n_on} / {len(self.enabled)} タイプ。"
        if ready:
            msg += "データがそろったジャンル: " + "・".join(ready) + "（予想タイプとして足せます）。"
        self.note.configure(text=msg)

    def _fill_detail(self) -> None:
        self.t_det.delete(*self.t_det.get_children())
        d = self.detail_df
        if d is None or d.empty:
            self.det_note.configure(text="まだ記録がありません（予想のあとに流れます）")
            return
        t = self.f_type.get()
        if t and t != "全部":
            d = d[d["type_id"] == t.split(" ", 1)[0]]
        s = self.f_state.get()
        if s and s != "全部":
            d = d[d["state"] == s]
        total = len(d)
        d = d.head(MAX_ROWS)
        for i, r in enumerate(d.to_dict("records")):
            self.t_det.insert("", "end", iid=f"d{i}", values=[_fmt(r.get(k), k) for k in self.det_keys])
        self.det_note.configure(text=f"{total:,} 行" + (f"（画面は新しい順に {MAX_ROWS:,} 行まで。書き出しは全部）"
                                                       if total > MAX_ROWS else ""))

    # ------------------------------------------------------------------ 操作
    def _tags(self, iid: str) -> tuple[str, ...]:
        if not self.enabled.get(iid, True):
            return ("off",)
        return ("missing",) if self.state_of.get(iid) == "missing" else ()

    def _show(self, iid: str) -> None:
        vals = list(self.t_types.item(iid, "values"))
        vals[0] = ON_TEXT[bool(self.enabled.get(iid, True))]
        self.t_types.item(iid, values=vals, tags=self._tags(iid))

    def _toggle(self, _e=None) -> None:
        """ダブルクリック: そのタイプのオン／オフを入れ替える。"""
        iid = self.t_types.identify_row(_e.y) if _e is not None else ""
        sel = [iid] if iid else list(self.t_types.selection())
        if not sel:
            return
        for i in sel:
            self.enabled[i] = not self.enabled.get(i, True)
            self._show(i)
        self.save(f"{sel[0]} を{'オン' if self.enabled[sel[0]] else 'オフ'}にしました。" if len(sel) == 1 else "")

    def _set_selected(self, on: bool) -> None:
        sel = list(self.t_types.selection())
        if not sel:
            self.note.configure(text=f"{'オン' if on else 'オフ'}にするタイプを一覧で選んでください"
                                     "（Ctrl・Shift を押しながらで複数。ダブルクリックでも切り替わります）。")
            return
        for i in sel:
            self.enabled[i] = on
            self._show(i)
        self.save(f"{len(sel)} タイプを{'オン' if on else 'オフ'}にしました。")

    def _all(self, on: bool) -> None:
        kids = self.t_types.get_children()
        changed = [i for i in kids if self.enabled.get(i, True) != on]
        for i in kids:
            self.enabled[i] = on
            self._show(i)
        self.t_types.selection_remove(*self.t_types.selection())
        word = "オン" if on else "オフ"
        self.save(f"{len(changed)} タイプを{word}にしました。" if changed else f"もう全部{word}でした。")

    def save(self, head: str = "") -> None:
        try:
            p = P.save_enabled(self.root, self.enabled)
        except OSError as e:
            self.note.configure(text=f"保存できませんでした: {e}（config フォルダに書けるか確かめてください）")
            return
        n_on = sum(1 for v in self.enabled.values() if v)
        wait = sum(1 for k, v in self.enabled.items() if v and self.state_of.get(k) == "missing")
        msg = f"{head}保存しました: {p.name}（オン {n_on} / {len(self.enabled)} タイプ。次の予想から効く）"
        if wait:
            msg += f"。オンのうち {wait} タイプはデータ不足なので、データがそろうまで飛ばします"
        self.note.configure(text=msg)

    def _job(self, kind: str) -> None:
        if self.run_job:
            self.run_job(kind)

    def _doc(self) -> None:
        if self.open_path:
            self.open_path(self.root / "docs" / "予想タイプ一覧.md")

    def export(self) -> None:
        """集計・明細・一覧を Excel と CSV に（別スレッド。SQLite を読むだけ）。"""
        from datetime import date
        day = self.day() if self.day else date.today()
        dest = self.root / "out" / "types" / "export"
        self.note.configure(text="書き出しています…")

        box: list[tuple[bool, str, bool]] = []          # 別スレッドは結果を置くだけ（tkinter は画面のスレッドだけで触る。KI-18）

        def work():
            from stoppred import export as ex
            try:
                res = ex.export(day, ["ptypes_summary", "ptypes_detail", "ptypes_catalog"], ["xlsx", "csv"],
                                strategy="types", root=self.root, dest=dest, log=lambda s: None)
                msg = "書き出しました: " + (str(res.written[0]) if res.written else "（書けるものがありません）")
                box.append((True, msg, bool(res.written)))
            except Exception as e:  # noqa: BLE001
                box.append((False, f"書き出せませんでした: {type(e).__name__}: {e}", False))

        def wait():
            if not box:
                try:
                    self.w.after(200, wait)
                except tk.TclError:                       # 窓が閉じられた
                    pass
                return
            ok, msg, written = box[0]
            if ok:
                self.note.configure(text=msg)
                if self.open_path and written:
                    self.open_path(dest)
            else:
                messagebox.showerror("仲良し君", msg, parent=self.w)
        threading.Thread(target=work, daemon=True).start()
        self.w.after(200, wait)
