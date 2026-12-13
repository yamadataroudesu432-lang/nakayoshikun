"""画面の表示倍率（stoppred/gui/zoom.py と、メイン画面の「−」「100%」「＋」・Ctrl+＋/−/0）。"""
import pytest

from conftest import ROOT
from stoppred.gui import state as S

pytest.importorskip("tkinter")                       # stoppred.gui.zoom は tkinter を読む。無い Python では飛ばす（KI-01）
from stoppred.gui.zoom import MAX, MIN, clamp, size_at  # noqa: E402


def test_clamp_rounds_to_10_and_limits():
    assert clamp(100) == 100 and clamp(114) == 110 and clamp(116) == 120
    assert clamp(10) == MIN == 50 and clamp(999) == MAX == 200
    assert clamp("abc") == 100 and clamp(None) == 100 and clamp("130") == 130
    assert size_at(10, 100) == 10 and size_at(10, 150) == 15 and size_at(9, 50) == 6


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "strategies").mkdir()
    for name in ("holidays.csv", "setup.toml", "sources.toml", "source_info.toml"):
        (root / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    for p in (ROOT / "strategies").glob("*.toml"):
        (root / "strategies" / p.name).write_bytes(p.read_bytes())
    return root


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_zoom_buttons_keys_and_saved(repo):
    from tkinter import ttk

    from stoppred.gui.app import App
    app = App(repo, "2026-12-10")
    try:
        app.tk.update()
        assert app.zoom_var.get() == "100%" and app.fonts["base"].cget("size") == 10
        trees = []
        stack = [app.tk]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if w.winfo_class() == "Treeview" and w.cget("columns"):
                trees.append(w)
        tv = trees[0]
        col = tv.cget("columns")[0]
        w0 = int(tv.column(col, "width"))
        rh0 = int(ttk.Style(app.tk).lookup("Treeview", "rowheight"))

        app.zoom_plus.invoke()                                          # ＋ → 110%
        assert app.zoom_var.get() == "110%" and app.fonts["base"].cget("size") == 11
        assert app.fonts["title"].cget("size") == 18
        for _ in range(5):
            app.zoom_plus.invoke()                                      # 160%
        app.tk.update()
        assert app.zoom.pct == 160
        assert int(tv.column(col, "width")) == round(w0 * 1.6) or abs(int(tv.column(col, "width")) - w0 * 1.6) <= 2
        assert int(ttk.Style(app.tk).lookup("Treeview", "rowheight")) > rh0

        # 開いた窓（設定）にも効く: 文字は同じフォント、折り返し幅は倍率を掛ける
        app.open_settings("つながり")
        app.tk.update()
        win = app.settings_win.win
        labels = []
        stack = [win]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            raw = str(w.cget("wraplength")) if w.winfo_class() == "TLabel" else ""
            if raw and int(w.winfo_fpixels(raw)) > 0:
                labels.append(int(w.winfo_fpixels(raw)))
        assert labels and 780 * 1.6 - 2 <= max(labels) <= 900 * 1.6 + 2
        n = app.zoom.walk(win)
        assert n == 0                                                   # 同じ倍率なら何もしない
        win.destroy()

        # キー: Ctrl+0 で 100%、Ctrl+− で 90%
        app.tk.focus_force()
        app.tk.event_generate("<Control-Key-0>", when="now")
        app.tk.update()
        assert app.zoom.pct == 100 and int(tv.column(col, "width")) == w0
        app.tk.event_generate("<Control-minus>", when="now")
        app.tk.update()
        assert app.zoom.pct == 90

        # 切り離した下の欄の窓（PR 53。同じ部品をそのまま別の窓にしている）にも効く
        assert app.dock.detach(app.tab_missing)
        app.tk.update()
        inner = [w for w in app.tab_missing.winfo_children()]
        trees = []
        while inner:
            w = inner.pop()
            inner.extend(w.winfo_children())
            if w.winfo_class() == "Treeview" and w.cget("columns"):
                trees.append(w)
        mt = trees[0]
        mc = mt.cget("columns")[0]
        m0 = int(mt.column(mc, "width"))
        app.zoom.set(120, save=False)
        app.tk.update()
        assert abs(int(mt.column(mc, "width")) - m0 * 1.2 / 0.95) <= 2         # 90% のとき列は 0.95 倍（縮めすぎない）
        assert app.fonts["mono"].cget("size") == 12
        app.dock.dock_all()
        app.tk.update()

        for _ in range(10):
            app.zoom_minus.invoke()
        assert app.zoom.pct == MIN and app.zoom_minus.instate(["disabled"])
        app.zoom.set(130)
        app.zoom.flush()                                                # 続けて押しても書くのは最後の1回
        assert S.gui_config(repo)["zoom"] == 130
    finally:
        app.tk.destroy()

    app = App(repo, "2026-12-10")                                       # 次に開いたときも 130%
    try:
        app.tk.update()
        assert app.zoom_var.get() == "130%" and app.fonts["base"].cget("size") == 13
    finally:
        app.tk.destroy()


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_bad_zoom_in_config_falls_back(repo):
    from stoppred.gui.app import App
    (repo / "config" / "gui.local.toml").write_text('zoom = "big"\n', encoding="utf-8")
    app = App(repo, "2026-12-10")
    try:
        app.tk.update()
        assert app.zoom.pct == 100 and not app.zoom.touched
    finally:
        app.tk.destroy()
