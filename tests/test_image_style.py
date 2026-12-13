"""画像の文字と色（[image_style]・「設定」→「画像の文字と色」）。

何も変えなければ仕様どおりの絵のまま（1画素も変わらない）、変えた項目だけ control.local.toml に残る、
変えた色・大きさ・フォントが画像に出る、を確かめる。画面は tkinter と DISPLAY があるときだけ。"""
import json
import shutil

import pytest

from conftest import ROOT
from stoppred import control as C
from stoppred import imaging as I

PIL = pytest.importorskip("PIL")


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    return root


def _body(n=10):
    rows = [{"rank": i + 1, "code": str(7000 + i), "name": f"銘柄{i}", "base": 1000 + i, "prev_close": 1000 + i,
             "mark": "◎〇☆×"[i % 4], "return": (i - 4) / 100} for i in range(n)]
    return {"target_date": "2026-12-14", "stop_high": rows, "stop_low": rows}


def _render(world, style, judged=True):
    cfg = C.load_control(world)
    return I.render(_body(), judged=judged, spec=C.image_spec(cfg, judged), dirs=["up", "down"],
                    day_text="2026/12/14", root=world, cfg_image=cfg["image"], style=style)


def test_norm_style_and_changes():
    st = I.norm_style(None)
    assert st == I.STYLE_DEFAULTS
    assert st["head_bg"] == "#1F3864" and st["head_size"] == I.HEAD_SIZE and st["direction_bg_up"] == "#FF0000"
    st = I.norm_style({"head_bg": "c00", "body_fg": "#00ff00", "head_size": "200", "body_size": -3,
                       "date_size": "abc", "date_bg": "not a color", "unknown": 1})
    assert st["head_bg"] == "#CC0000" and st["body_fg"] == "#00FF00"
    assert st["head_size"] == 110 and st["body_size"] == 0                 # 行の高さに収まる範囲に
    assert st["date_size"] == 34 and st["date_bg"] == "#FFFFFF"            # 読めない値は仕様どおり
    assert "unknown" not in st
    assert I.style_changes({"head_size": 78, "head_bg": "#1f3864", "body_bg": "#ddebf7"}) == {"body_bg": "#DDEBF7"}


def test_default_style_is_unchanged_pixels(world):
    a = _render(world, None)
    b = _render(world, {"head_size": I.HEAD_SIZE, "body_bg": "#ffffff"})   # 仕様と同じ値を書いても同じ絵
    assert a.size == (3354, 1638)
    from PIL import ImageChops
    assert ImageChops.difference(a, b).getbbox() is None


def test_colors_appear_in_image(world):
    st = {"head_bg": "#C00000", "date_bg": "#FFF2CC", "direction_bg_up": "#E46C0A", "direction_bg_down": "#00B050",
          "body_bg": "#DDEBF7", "body_fg": "#333399"}
    img = _render(world, st)
    assert img.size == (3354, 1638)                                        # 大きさは変わらない
    px = img.convert("RGB").getpixel
    assert px((10, 10)) == (0xC0, 0x00, 0x00)                              # 見出し行
    assert px((20, 130)) == (0xFF, 0xF2, 0xCC)                             # 日時（左上の端）
    assert px((310, 130)) == (0xE4, 0x6C, 0x0A)                            # 上昇
    assert px((310, 120 + 62 * 10 + 130)) == (0x00, 0xB0, 0x50)            # 下落
    assert px((560, 126)) == (0xDD, 0xEB, 0xF7)                            # そのほかのセル
    colors = {c for _, c in img.convert("RGB").getcolors(1 << 20)}
    assert (0x33, 0x33, 0x99) in colors                                    # 黒い文字が選んだ色に
    assert (0xC0, 0x00, 0x00) in colors                                    # ◎ の色（意味のある色）は残る


def test_size_and_font_change_text(world, tmp_path):
    from PIL import ImageChops
    base = _render(world, None)
    big = _render(world, {"body_size": 50})
    assert ImageChops.difference(base, big).getbbox() is not None
    fonts = I.font_choices(world)
    path = I.font_file(ROOT, "assets/fonts/NotoSansJP-Black.ttf")
    if not path:
        pytest.skip("assets/fonts にフォントが無い（python -m stoppred fonts で取れる）")
    other = _render(world, {"date_font": path, "head_font": path})
    assert ImageChops.difference(base, other).getbbox() is not None
    assert I.font_file(world, "assets/fonts/nothing.ttf") == ""            # 無いファイルは仕様どおりで描く
    assert isinstance(fonts, list)


def test_saved_only_changes_and_reset(world):
    C.save_control(world, {"image_style": I.style_changes({"head_size": 60, "body_bg": "#FFFFFF"})},
                   replace=("image_style",))
    txt = (world / "config" / C.LOCAL).read_text(encoding="utf-8")
    assert "[image_style]" in txt and "head_size = 60" in txt and "body_bg" not in txt
    assert C.load_control(world)["image_style"] == {"head_size": 60}
    C.save_control(world, {"image_style": I.style_changes({"head_size": 78})}, replace=("image_style",))
    assert "[image_style]" not in (world / "config" / C.LOCAL).read_text(encoding="utf-8")   # 戻したら消える
    assert C.load_control(world)["image_style"] == {}


def test_write_images_uses_saved_style(world):
    C.save_control(world, {"image_style": {"head_bg": "#00FF00"}}, replace=("image_style",))
    out = world / "out" / "2026-12-14" / "p"
    paths, why = I.write_images(world, out, kind="predict", body=_body(), split="up")
    assert not why and paths
    from PIL import Image
    assert Image.open(paths[0]).convert("RGB").getpixel((10, 10)) == (0, 255, 0)


def test_preview_small():
    cfg = C.load_control(ROOT)
    img = I.preview(ROOT, C.image_spec(cfg, True), {"head_bg": "#123456"}, max_w=600)
    assert img.width == 600


def _tk_ok() -> bool:
    try:
        import tkinter as tk
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _tk_ok(), reason="tkinter か画面が無い")
def test_settings_tab_edit_save_reopen(world):
    import tkinter as tk

    from stoppred.gui.settings import SettingsWindow
    r = tk.Tk()
    try:
        w = SettingsWindow(r, world, tab="画像の文字と色")
        assert w.nb.tab(w.nb.select(), "text") == "画像の文字と色"
        assert w.sty_vars["head_bg"].get() == "#1F3864" and w.sty_vars["body_size"].get() == "0"
        w.use_var.set(False)
        w.sty_vars["head_bg"].set("#c00000")
        w.sty_vars["date_size"].set("44")
        w.sty_vars["direction_bg_down"].set("#00B050")
        w._sty_set_font("body", "assets/fonts/NotoSansJP-Black.ttf")
        r.update()
        w._sty_draw()
        assert w.sty_preview.cget("image")                                 # 見本が出た
        assert w.save()
        st = C.load_control(world)["image_style"]
        assert st == {"head_bg": "#C00000", "date_size": 44, "direction_bg_down": "#00B050",
                      "body_font": "assets/fonts/NotoSansJP-Black.ttf"}
        w.sty_vars["date_fg"].set("zzz")                                   # 読めない色は保存しない
        import tkinter.messagebox as mb
        orig = mb.showwarning
        mb.showwarning = lambda *a, **k: None
        try:
            assert not w.save()
        finally:
            mb.showwarning = orig
        w.close()
        w2 = SettingsWindow(r, world, tab="画像の文字と色")                  # 開き直しても残っている
        assert w2.sty_vars["head_bg"].get() == "#C00000" and w2.sty_vars["date_size"].get() == "44"
        assert w2.sty_font_path["body"] == "assets/fonts/NotoSansJP-Black.ttf"
        w2._sty_reset("head")
        w2._sty_reset("date")
        w2._sty_reset("direction")
        w2._sty_reset("body")
        w2.use_var.set(False)
        assert w2.save()
        assert C.load_control(world)["image_style"] == {}
        w2.close()
    finally:
        r.destroy()
