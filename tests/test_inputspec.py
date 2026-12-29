"""予想に使うファイル名とシート名の指定（stoppred/core/inputspec.py）。"""
from __future__ import annotations

import json
import os
import shutil
from datetime import date, datetime

import pandas as pd
import pytest

from stoppred.__main__ import main
from stoppred.collect import run_collect
from stoppred.contracts import LayoutError, MissingInputError
from stoppred.core import inputspec as S
from stoppred.core.discover import discover, load_sources
from stoppred.loaders import load_all
from test_collect import D, T, world  # noqa: F401

NOW = datetime(2026, 12, 8, 6, 0)


def _touch(p, at: str) -> None:
    ts = datetime.fromisoformat(at).timestamp()
    os.utime(p, (ts, ts))


def _book(world, name: str, sheets: dict[str, str], at: str = f"{D}T19:30:00"):  # noqa: F811
    """手で置いた見本の jpxquote（2本）を1冊にまとめ、別のファイル名・シート名で抽出ロイド君の output に置く。"""
    df = pd.concat([pd.read_excel(p, sheet_name="JPX株価_現在値", dtype=object)
                    for p in sorted(world["hand"].glob("抽出roid君1号_jpxquote_*.xlsx"))])
    p = world["out"] / name
    with pd.ExcelWriter(p) as w:
        pd.DataFrame({"メモ": ["これは使わない"]}).to_excel(w, sheet_name="表紙", index=False)
        for s in sheets:
            df.to_excel(w, sheet_name=s, index=False)
    _touch(p, at)
    return p


def _collect(world, **kw):  # noqa: F811
    return run_collect(T, root=world["root"], extractor_out=world["out"], now=NOW, **kw)


def _load(world, **kw):  # noqa: F811
    root = world["root"]
    inv = discover(root / "data" / "raw" / T, root / "config" / "sources.toml")
    return load_all(inv, T, config_dir=root / "config", layout_dir=root / "config" / "layouts", **kw)


def test_names():
    assert S.to_pattern("抽出roid君1号_jpxquote_20261229_053012.xlsx") == "抽出roid君1号_jpxquote_*.xlsx"
    assert S.to_pattern("pts_Japannext_2026-12-28_FSA四本値_夜__061201_0a1b2c3d.csv") == "pts_Japannext_*_FSA四本値_夜.csv"
    assert S.to_pattern("jpx_日報.csv") == "jpx_日報.csv"
    assert S.match("jpx_日報__061201_0a1b2c3d.csv", "jpx_日報.csv") and S.match("foo__judge.xlsx", "Foo.xlsx")
    assert S.match("表[1].xlsx", "表[1].xlsx") and not S.match("foo2.xlsx", "foo.xlsx")
    assert S.dated("a_20261229_053012.xlsx") and not S.dated("a_*.xlsx")
    assert S.mode_of("抽出roid君1号_batch_stop_pre_*.xlsx") == "batch_stop_pre"
    assert S.mode_of("抽出roid君1号_jpxquote_分割*_*.xlsx") == "jpxquote" and S.mode_of("jpx_日報*.csv") == ""
    assert S.clean_file('"C:\\Users\\User\\a.xlsx"') == "a.xlsx"


def test_pick_sheet():
    day = date(2026, 12, 7)
    assert S.pick_sheet(["1204", "1207"], "MMDD", day)[0] == "1207"
    assert S.pick_sheet(["JN2026-12-07_夜", "JN2026-12-04_夜"], "JNYYYY-MM-DD_夜", day)[0] == "JN2026-12-07_夜"
    assert S.pick_sheet(["株価_A", "メモ"], "株価_*", day)[0] == "株価_A"
    hit, why = S.pick_sheet(["株価_A", "株価_B"], "株価_*", day)
    assert hit is None and "2 つ" in why


def test_no_spec_changes_nothing(world):  # noqa: F811
    _book(world, "自分の株価_20261207.xlsx", {"株価": ""})
    res = _collect(world)
    assert res.ready and not res.given_missing
    assert not (world["root"] / "data" / "raw" / T / "自分の株価_20261207.xlsx").exists()


def test_given_file_and_sheet_are_fetched_and_read(world):  # noqa: F811
    """取得記録に無い名前・シートでも、指定すれば抽出ロイド君から持ってきて、そのシートで予想の表を作る。"""
    _book(world, "自分の株価_20261207.xlsx", {"株価": ""})
    cfg = world["root"] / "config"
    base = _collect(world)
    want, _ = _load(world)
    S.save(cfg, {"quote_today": S.Spec(["自分の株価_*.xlsx"], "株価", False)})
    res = _collect(world)
    assert base.ready and res.ready and not res.missing
    assert any(c["name"] == "自分の株価_20261207.xlsx" and c["kind"] == "given" for c in res.copied)
    got, ctx = _load(world)
    assert [f["name"] for f in ctx.files if f["logical"] == "quote_today"] == ["自分の株価_20261207.xlsx"]
    pd.testing.assert_frame_equal(got["quote_today"].sort_values("code", ignore_index=True),
                                  want["quote_today"].sort_values("code", ignore_index=True))
    # シート名がまちがっていれば、ほかのシートを黙って読まない
    S.save(cfg, {"quote_today": S.Spec(["自分の株価_*.xlsx"], "無いシート", True)})
    with pytest.raises(LayoutError, match="指定したシート「無いシート」が無い"):
        _load(world)


def test_file_outside_window_is_not_used(world):  # noqa: F811
    """予想日の 8:30 より後（答えが混ざる）・前営業日の 15:30 より前（古い）のファイルは、指定してあっても持ってこない。"""
    for at in (f"{T}T16:00:00", f"{D}T10:00:00"):
        _book(world, "自分の株価.xlsx", {"株価": ""}, at)
        S.save(world["root"] / "config", {"quote_today": S.Spec(["自分の株価.xlsx"], "株価")})
        res = _collect(world)
        assert not (world["root"] / "data" / "raw" / T / "自分の株価.xlsx").exists()
        assert any("時間" in w and "自分の株価.xlsx" in w for w in res.warnings)
        assert res.ready and not res.missing                       # いつものファイルで続ける


def test_only_does_not_fall_back(world):  # noqa: F811
    S.save(world["root"] / "config", {"quote_today": S.Spec(["無い_*.xlsx"], "", True)})
    res = _collect(world)
    assert res.missing == ["quote_today"]
    with pytest.raises(MissingInputError, match="無い_"):
        _load(world)


def test_given_beats_ignore_and_pin_and_shares_a_book(tmp_path):
    from conftest import ROOT
    cfg = tmp_path / "config"
    cfg.mkdir()
    shutil.copy(ROOT / "config" / "sources.toml", cfg)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "merge_全部.xlsx").write_bytes(b"a")                      # merge* は無視リスト
    (raw / "jax_JAX_全銘柄_デイ.csv").write_bytes(b"b")
    S.save(cfg, {"limit_master": S.Spec(["merge_全部.xlsx"], "値幅"), "halt": S.Spec(["merge_全部.xlsx"], "停止")})
    inv = discover(raw, cfg / "sources.toml", require_ready=False, pins={"limit_master": "jax_JAX_全銘柄_デイ.csv"})
    assert [f.name for f in inv.get("limit_master")] == ["merge_全部.xlsx"] == [f.name for f in inv.get("halt")]
    assert not inv.ignored
    src = load_sources(cfg / "sources.toml")[0]["limit_master"]
    assert src.uses_given_sheet("merge_全部.xlsx") and not src.uses_given_sheet("jax_JAX_全銘柄_デイ.csv")


def test_fetch_runs_extractor_only_when_asked(world):  # noqa: F811
    """無いときに抽出ロイド君に取らせるのは、頼まれたときだけ。名前から分かるモードを流す。"""
    root, out = world["root"], world["out"]
    (out.parent / "cli.py").write_text("", encoding="utf-8")
    S.save(root / "config", {"alert": S.Spec(["抽出roid君1号_jpxnews_*.xlsx"], "注意")})
    ran = []

    def runner(cmd, cwd, timeout):
        ran.append(cmd)
        p = out / "抽出roid君1号_jpxnews_20261208_055500.xlsx"
        with pd.ExcelWriter(p) as w:
            pd.DataFrame({"a": [1]}).to_excel(w, sheet_name="注意", index=False)
        _touch(p, f"{T}T05:55:00")
        return type("R", (), {"returncode": 0})()

    res = _collect(world, auto_extract=True, extract_runner=runner)
    assert not ran and res.given_missing == {"alert": "jpxnews"}
    res = _collect(world, auto_extract=True, extract_runner=runner, fetch_given=True)
    assert len(ran) == 1 and "jpxnews" in ran[0]
    assert (root / "data" / "raw" / T / "抽出roid君1号_jpxnews_20261208_055500.xlsx").exists() and not res.given_missing
    # 日付入りの名前は、取り直しても出てこないので取らせない
    S.save(root / "config", {"alert": S.Spec(["抽出roid君1号_jpxnews_20261201_060000.xlsx"])})
    assert _collect(world, auto_extract=True, extract_runner=runner, fetch_given=True).given_missing == {}
    assert len(ran) == 1


def test_commands(world, capsys):  # noqa: F811
    root = world["root"]
    r = ["--root", str(root)]
    (root / "config" / "collect.local.toml").write_text(f"extractor_out = {json.dumps(str(world['out']))}\n", encoding="utf-8")
    assert main(["inputs", "set", "--input", "nai", "--file", "a", *r]) == 1
    assert main(["inputs", "set", "--input", "quote_today", "--file", "抽出roid君1号_jpxquote_*.xlsx",
                 "--sheet", "JPX株価_現在値", *r]) == 0
    assert main(["inputs", "files", "--find", "jpxquote", *r]) == 0
    assert "→ 抽出roid君1号_jpxquote_*" in capsys.readouterr().out
    assert main(["inputs", "fetch", "--date", T, *r]) == 0
    assert "［JPX株価_現在値］" in capsys.readouterr().out
    assert main(["inputs", *r]) == 0
    assert "📌 quote_today" in capsys.readouterr().out
    assert main(["inputs", "clear", "--input", "quote_today", *r]) == 0
    assert S.load(root / "config") == {}


def _tk_ok() -> bool:
    try:
        import tkinter as tk
        tk.Tk().destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _tk_ok(), reason="tkinter か画面が無い")
def test_settings_tab(world, monkeypatch):  # noqa: F811
    import time
    import tkinter as tk

    from stoppred.gui import inputs_tab
    from stoppred.gui.settings import SettingsWindow
    root = world["root"]
    (root / "config" / "collect.local.toml").write_text(f"extractor_out = {json.dumps(str(world['out']))}\n", encoding="utf-8")
    p = _book(world, "自分の株価_20261207.xlsx", {"株価": ""})
    fetched = []
    top = tk.Tk()
    try:
        w = SettingsWindow(top, root, tab="使うファイル", run_fetch=lambda: fetched.append(1))
        t = w.inputs_tab

        def wait(cond):
            end = time.time() + 20
            while not cond() and time.time() < end:
                top.update()
                time.sleep(0.02)
            assert cond()
        t.look()
        wait(lambda: t.files)
        i = [f.name for f, _ in t.files].index(p.name)
        t.lb.selection_set(i)
        t.pick()
        assert t.file_var.get() == "自分の株価_*.xlsx"
        wait(lambda: "株価" in t.sheet_cb.cget("values"))
        t.sheet_var.set("株価")
        t.only_var.set(True)
        t.tree.selection_set("pts_night")                      # ほかの入力に移っても残る
        t.select()
        assert t.file_var.get() == ""
        t.fetch()
        assert fetched and S.load(root / "config") == {"quote_today": S.Spec(["自分の株価_*.xlsx"], "株価", True)}
        # 日付入りのままなら、* にするか聞く
        monkeypatch.setattr(inputs_tab.messagebox, "askyesnocancel", lambda *a, **k: True)
        t.file_var.set("pts_2026-12-07_夜.csv")
        assert w.save() and S.load(root / "config")["pts_night"].files == ["pts_*_夜.csv"]
        t.clear()
        assert w.save() and "pts_night" not in S.load(root / "config")
    finally:
        top.destroy()
