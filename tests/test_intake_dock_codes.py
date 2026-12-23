"""ドラッグ＆ドロップで入れる（core/intake.py）・下の欄の配置（gui/dock.py）・エラーコードの一覧（errorcodes.py）。"""
import re
import zipfile
from datetime import date
from pathlib import Path

import pytest

from stoppred import errorcodes as E
from stoppred.core import intake

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 7)


def _src(tmp_path: Path) -> Path:
    s = tmp_path / "src"
    s.mkdir()
    (s / "a.csv").write_text("code,name\n1301,x\n", encoding="utf-8")
    (s / "empty.csv").write_text("", encoding="utf-8")
    (s / "~$lock.xlsx").write_text("x", encoding="utf-8")
    d = s / "2026年12月8日"
    d.mkdir()
    (d / "b.csv").write_text("x\n1\n", encoding="utf-8")
    (d / "sub").mkdir()
    (d / "sub" / "c.csv").write_text("y\n2\n", encoding="utf-8")
    (d / "Thumbs.db").write_text("x", encoding="utf-8")
    nd = s / "まとめ"
    nd.mkdir()
    (nd / "d.csv").write_text("z\n3\n", encoding="utf-8")
    with zipfile.ZipFile(s / "2026-12-09.zip", "w") as z:
        z.writestr("g.csv", "a\n1\n")
    with zipfile.ZipFile(s / "bundle.zip", "w") as z:
        z.writestr("inner.csv", "a\n1\n")
    with zipfile.ZipFile(s / "multi.zip", "w") as z:
        z.writestr("all/2026-12-10/h.csv", "a\n1\n")
    return s


def test_plan_places_by_date_name(tmp_path):
    root = tmp_path / "app"
    (root / "data" / "raw").mkdir(parents=True)
    s = _src(tmp_path)
    pl = intake.plan(root, [s / "a.csv", s / "empty.csv", s / "~$lock.xlsx", s / "2026年12月8日", s / "まとめ",
                            s / "2026-12-09.zip", s / "bundle.zip", s / "multi.zip", s / "nothing.csv"], DAY)
    raw = root / "data" / "raw"
    got = {i.src.name: i.dst.relative_to(raw).as_posix() for i in pl.items}
    assert got["a.csv"] == "2026-12-07/a.csv"                   # 表示中の日
    assert got["b.csv"] == "2026-12-08/b.csv"                   # 日付名のフォルダ → その日（書き方はそろえる）
    assert got["c.csv"] == "2026-12-08/c.csv"                   # 中のフォルダはならす
    assert got["d.csv"] == "2026-12-07/d.csv"                   # 日付でないフォルダ → 表示中の日
    assert got["2026-12-09.zip"] == "2026-12-09.zip"            # 日付名の zip は data/raw の直下
    assert got["multi.zip"] == "multi.zip"                      # 中に日付フォルダがある zip も直下
    assert got["bundle.zip"] == "2026-12-07/bundle.zip"
    assert "Thumbs.db" not in got and "~$lock.xlsx" not in got and "empty.csv" not in got
    assert any("0 バイト" in x for x in pl.skipped) and any("見つからない" in x for x in pl.skipped)


def test_apply_copies_unzips_and_keeps_existing(tmp_path):
    root = tmp_path / "app"
    raw = root / "data" / "raw"
    (raw / "2026-12-07").mkdir(parents=True)
    (raw / "2026-12-07" / "a.csv").write_text("old\n", encoding="utf-8")       # 中身の違う同じ名前
    s = _src(tmp_path)
    paths = [s / "a.csv", s / "2026-12-09.zip", s / "bundle.zip", s / "multi.zip"]
    pl = intake.plan(root, paths, DAY)
    assert [i.src.name for i in pl.conflicts] == ["a.csv"]
    res = intake.apply(pl, overwrite=False)
    assert (raw / "2026-12-07" / "a.csv").read_text(encoding="utf-8") == "old\n"   # 聞いて「いいえ」なら残す
    assert (raw / "2026-12-09" / "g.csv").exists()
    assert (raw / "2026-12-10" / "h.csv").exists()
    assert (raw / "2026-12-07" / "inner.csv").exists()
    assert (s / "bundle.zip").exists()                                            # 元は消さない
    assert date(2026, 12, 9) in res.dates and not res.errors
    assert not list(raw.rglob(".*.part"))
    # 上書き・同じものは入れ直さない
    res2 = intake.apply(intake.plan(root, paths, DAY), overwrite=True)
    assert (raw / "2026-12-07" / "a.csv").read_text(encoding="utf-8") == "code,name\n1301,x\n"
    assert any("入れ直さない" in x for x in res2.lines)
    pl3 = intake.plan(root, [s / "a.csv"], DAY)
    assert [i.status for i in pl3.items] == ["same"]


def test_plan_refuses_files_already_in_raw(tmp_path):
    root = tmp_path / "app"
    f = root / "data" / "raw" / "2026-12-07" / "x.csv"
    f.parent.mkdir(parents=True)
    f.write_text("a\n", encoding="utf-8")
    pl = intake.plan(root, [f], DAY)
    assert not pl.items and "data/raw" in pl.skipped[0]


def test_error_codes_cover_contracts_and_design_doc():
    from stoppred import contracts
    from stoppred.gui import state as S
    exits = {v for k, v in vars(contracts).items() if k.startswith("EXIT_")}
    for v in exits | set(S.EXIT_TEXT):
        c = E.lookup(v)
        assert c and c.group == E.G_EXIT, v
    for v, t in S.EXIT_TEXT.items():
        assert E.lookup(v).title == t                              # 画面の文と同じ
    doc = (ROOT / "docs" / "設計書.md").read_text(encoding="utf-8")
    for e in sorted(set(re.findall(r"^E\d{2}$", doc, flags=re.M))):
        assert E.lookup(e), e
    kinds = re.search(r"kind: str\s+# (.+)", (ROOT / "stoppred/core/diagnose.py").read_text(encoding="utf-8")).group(1)
    for k in [x.strip() for x in kinds.split("/")]:
        assert E.lookup(f"D-{k}"), k
    assert len({(c.group, c.code) for c in E.CODES}) == len(E.CODES)
    assert all(c.title and c.cause and c.todo for c in E.CODES)
    assert E.search("文字化け") and E.search("ｅ０２")[0].code == "E02"


def test_codes_cli(capsys):
    from stoppred.__main__ import main
    assert main(["codes", "5"]) == 0
    assert "レイアウト" in capsys.readouterr().out
    assert main(["codes", "そんなコードは無い"]) == 1


def test_fit_geometry_keeps_windows_on_screen():
    tk = pytest.importorskip("tkinter")
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("画面（DISPLAY）が無い")
    try:
        from stoppred.gui.dock import fit_geometry, screen_box
        sx, sy, sw, sh = screen_box(r)          # モニターが複数なら全部（左にあれば x はマイナス）
        assert fit_geometry(r, "800x400+100+100") == "800x400+100+100"
        w, h, x, y = map(int, re.match(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", fit_geometry(r, "800x400+99999+99999")).groups())
        assert sx <= x <= sx + sw - 80 and sy <= y <= sy + sh - 60
        assert fit_geometry(r, "こわれた") is None
        assert fit_geometry(r, "10x10+0+0").startswith("240x160")
    finally:
        r.destroy()


def test_gui_toml_has_monitor_and_drop_switches():
    import tomllib
    cfg = tomllib.loads((ROOT / "config" / "gui.toml").read_text(encoding="utf-8"))
    assert cfg["tab_detach"] is True and cfg["remember_layout"] is True
    assert cfg["drop_enabled"] is True and cfg["drop_store"] is False
