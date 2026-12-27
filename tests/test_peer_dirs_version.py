"""設定に「データの受け渡しフォルダ」が入っていてもアプリ本体を見つける（2026-12-28 実機）と、動いている版の表示。

実機の形: Desktop に nakayoshikun・extractor-droid-no1-main・erume-claude-…・T_N_E が並び、
設定は 抽出ロイド君＝T_N_E（output は T_N_E/抽出ロイド君out）、erume＝T_N_E/仲良し君out になっていた。
"""
import json
import logging
import os
import shutil
from datetime import date
from types import SimpleNamespace

import pytest

from conftest import ROOT
from stoppred import control as C
from stoppred import extractor as X
from stoppred import links as L
from stoppred import trio as T
from stoppred import version_info as V
from stoppred.collect import extractor_out_dir, load_collect_config


def _app(d, manifest_at):
    (d / "tools").mkdir(parents=True)
    for n in ("cli.py", "start_all.bat", "起動.bat"):
        (d / n).write_text("", encoding="utf-8")
    m = d / "output" / "manifest"
    m.mkdir(parents=True)
    (d / "output" / "raw" / "2026-12-25").mkdir(parents=True)
    os.utime(m, (manifest_at, manifest_at))
    return d


@pytest.fixture
def pc(tmp_path, monkeypatch):
    X._found_app.clear()
    L._found.clear()
    desk = tmp_path / "Desktop"
    root = desk / "nakayoshikun"
    shutil.copytree(ROOT / "config", root / "config", ignore=shutil.ignore_patterns("*.local.toml"))
    shutil.copytree(ROOT / "stoppred" / "gui", root / "stoppred" / "gui", ignore=shutil.ignore_patterns("*"))
    _app(desk / "抽出ロイド", 1000)                                  # 古いコピー
    ex = _app(desk / "extractor-droid-no1-main", 2000)
    er = desk / "erume-claude-project-thread-96nn1n"
    (er / "scripts").mkdir(parents=True)
    (er / "scripts" / "deliver.mjs").write_text("", encoding="utf-8")
    (er / "起動セットアップ.bat").write_text("", encoding="utf-8")
    tne = desk / "T_N_E"
    for n in ("抽出ロイド君out/manifest", "抽出ロイド君in", "仲良し君out", "仲良し君in"):
        (tne / n).mkdir(parents=True)
    monkeypatch.delenv("NAKAYOSHI_TNE", raising=False)
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(tne))
    return SimpleNamespace(root=root, ex=ex, er=er, tne=tne, desk=desk)


def _wrong(pc):
    X.save_settings(pc.root, extractor_out=pc.tne / "抽出ロイド君out")
    C.save_control(pc.root, {"links": {"extractor_dir": str(pc.tne), "erume_dir": str(pc.tne / "仲良し君out")}})


def test_handoff_folders_in_settings_still_launch(pc, monkeypatch):
    _wrong(pc)
    d = T.peer_dirs(pc.root)
    assert d == {"extractor": pc.ex, "erume": pc.er}                 # 隣に2つあれば取得記録が新しい方
    p = L.resolve_peers(pc.root)
    assert "本体ではない" in p["extractor"].how and "本体ではない" in p["erume"].how
    monkeypatch.setattr(T, "IS_WIN", True)
    assert T.launch_command("extractor", d["extractor"], dict(T.DEFAULTS))[1] == "start_all.bat"
    assert T.launch_command("erume", d["erume"], dict(T.DEFAULTS))[1] == "起動セットアップ.bat"


def test_handoff_folder_does_not_change_where_data_is_read(pc):
    _wrong(pc)
    cfg = load_collect_config(pc.root)
    out = extractor_out_dir(cfg, pc.root)
    assert out == pc.tne / "抽出ロイド君out"                          # 読む所は T_N_E のまま
    assert X.extractor_app_dir(out, cfg, pc.root) == pc.ex             # 抽出を流す所は本体
    p = L.resolve_peers(pc.root)
    assert p["extractor"].via == str(out) and p["erume"].via == str(pc.tne / "仲良し君out")   # 受け渡しもそのまま


def test_right_settings_are_kept(pc):
    other = _app(pc.desk / "別の場所" / "抽出ロイド君", 1)             # 取得記録が古くても、選んだ本体を使う
    X.save_settings(pc.root, extractor_out=pc.tne / "抽出ロイド君out")
    C.save_control(pc.root, {"links": {"extractor_dir": str(other), "erume_dir": str(pc.er)}})
    assert T.peer_dirs(pc.root) == {"extractor": other, "erume": pc.er}
    cfg = load_collect_config(pc.root)
    assert X.extractor_app_dir(extractor_out_dir(cfg, pc.root), cfg, pc.root) == other   # つながりの本体を抽出にも使う


def test_day_folder_inside_output(pc):
    day = pc.ex / "output" / "raw" / "2026-12-25"                     # 12/26 の実機の設定
    assert X.normalize(day) == pc.ex / "output"
    (pc.root / "config" / X.LOCAL_CONFIG).write_text(f'extractor_out = "{day.as_posix()}"\n', encoding="utf-8")
    cfg = load_collect_config(pc.root)
    assert extractor_out_dir(cfg, pc.root, tne=False) == pc.ex / "output"
    assert T.peer_dirs(pc.root)["extractor"] == pc.ex


def test_nothing_found_says_what_to_choose(pc, monkeypatch):
    shutil.rmtree(pc.ex)
    shutil.rmtree(pc.desk / "抽出ロイド")
    _wrong(pc)
    monkeypatch.setattr(T, "IS_WIN", True)
    said = []
    assert T.launch_peer(pc.root, "extractor", T.peer_dirs(pc.root), dict(T.DEFAULTS), lambda *a: said.append(a), {}) is False
    assert said[0][0] == "✗" and "本体のフォルダ" in said[0][2] and "T_N_E" in said[0][2]


def test_tne_root_pointing_inside(pc):
    from stoppred import tne
    assert tne.tne_root({"root": str(pc.tne / "抽出ロイド君out")}) == pc.tne
    assert tne.tne_root({"root": str(pc.desk / "受け渡し")}) == pc.desk / "受け渡し"


def test_version_tail_is_not_a_date():
    from stoppred.core.datefmt import find_date
    ref = date(2026, 12, 28)
    for n in ("JPX株価_132A__200201_7b0d1e12.json", "JPX株価_1330__200204_19c12e75.json"):
        assert find_date(n, ref=ref, allow_no_year=False) is None
    assert find_date("tdnet_20261222__200201_7b0d1e12.csv", ref=ref) == date(2026, 12, 22)


def test_short_sale_of_another_day_counts_as_missing(monkeypatch):
    """12/28 実機: 12/25 朝に保存した冊（シート 1224 だけ）で「必須がそろった」とし、予想が日付照合で止まった。"""
    from stoppred import collect
    f = SimpleNamespace(path="jpx_空売り規制_トリガー抵触.xls")
    inv = SimpleNamespace(candidates={"short_sale_jpx": [f]}, get=lambda k: [f])
    monkeypatch.setattr("stoppred.core.io_utils.list_sheets", lambda p: ["1224"])
    assert "1225" in collect._old_short_sale(inv, date(2026, 12, 25))
    assert collect._old_short_sale(inv, date(2026, 12, 24)) == ""
    assert collect._old_short_sale(SimpleNamespace(candidates={}, get=lambda k: []), date(2026, 12, 25)) == ""


def test_replace_retry(tmp_path, monkeypatch):
    from stoppred.core import io_utils as U
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("x")
    real, n = os.replace, []

    def flaky(s, d):
        n.append(1)
        if len(n) < 3:
            raise PermissionError(32, "使用中")
        real(s, d)
    monkeypatch.setattr(U.os, "replace", flaky)
    U.replace_retry(a, b, wait=0)
    assert b.read_text() == "x" and len(n) == 3
    monkeypatch.setattr(U.os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError(32, "使用中")))
    with pytest.raises(PermissionError):
        U.replace_retry(b, a, tries=2, wait=0)


def _copy_of(d, v):
    (d / "stoppred").mkdir(parents=True, exist_ok=True)
    (d / "stoppred" / "__init__.py").write_text(f'"""x"""\n__version__ = "{v}"\n', encoding="utf-8")


def test_newer_copy_is_reported(tmp_path, caplog):
    root = tmp_path / "nakayoshikun"
    _copy_of(root, "0.3.0")
    _copy_of(tmp_path / "old", "0.2.0")
    assert V.newer_copies(root) == [] and V.newer_lines(root) is None
    _copy_of(root / "nakayoshikun", "0.4.0")                          # 上書きのつもりで1段深く入った
    _copy_of(tmp_path / "nakayoshikun_latest_x" / "nakayoshikun", "0.10.0")
    assert [v for v, _ in V.newer_copies(root)] == ["0.10.0", "0.4.0"]
    from stoppred.tools import launcher as Lc
    c = Lc.Check()
    with caplog.at_level(logging.INFO):
        Lc.check_version(root, logging.getLogger("t"), c)
    assert c.warns == 1 and "0.10.0" in caplog.text


def test_running_old_version_is_reported(tmp_path):
    from stoppred import __version__
    p = tmp_path / "logs" / "run" / "gui.json"
    p.parent.mkdir(parents=True)
    p.write_text("{}", encoding="utf-8")
    assert V.stale_running(tmp_path, "gui") == "不明"                  # 0.4.0 までは版を書いていない
    p.write_text(json.dumps({"version": __version__}), encoding="utf-8")
    assert V.stale_running(tmp_path, "gui") == "" and V.stale_running(tmp_path, "watch") == ""
