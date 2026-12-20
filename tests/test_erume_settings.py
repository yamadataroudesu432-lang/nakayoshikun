"""仲良し君から erume の配信設定（時刻・予約のしかた・配信先のタグ・テスト送信）を変える（stoppred/erume_deliver.py、
設定の「erume の配信」タブ）。erume の中身は変えず、erume 自身の scripts/setup.py（--export / --apply）に頼む。

ここでは erume の setup.py の代わりに、同じ入口（--export FILE・--apply FILE [--dry-run]、終了コード 0/2）を持つ
小さな偽物を置く。本物の erume での確かめは docs/TEST_REPORT.md（TEST-ERUME-SETTINGS）。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from stoppred import erume_deliver as E
from stoppred.gui import state as S

ROOT = Path(__file__).resolve().parents[1]

FAKE_SETUP = r'''
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parents[1]
state = here / "state.json"
cur = json.loads(state.read_text(encoding="utf-8"))
a = sys.argv[1:]
if a[0] == "--export":
    Path(a[1]).write_text(json.dumps({"_comment": "x", **cur}, ensure_ascii=False), encoding="utf-8")
    print("ok"); sys.exit(0)
if a[0] == "--apply":
    b = json.loads(Path(a[1]).read_text(encoding="utf-8"))
    (here / "last_bundle.json").write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
    for k, d in (b.get("deliveries") or {}).items():
        if "{x}" in d.get("nameFormat", ""):
            print("✗ 保存しませんでした:\n  - タイトルが正しくありません"); sys.exit(2)
    print("── 変わる項目 ──\n  " + json.dumps(b, ensure_ascii=False))
    if "--dry-run" in a:
        print("（--dry-run のため保存していません）"); sys.exit(0)
    for k, d in (b.get("deliveries") or {}).items():
        cur["deliveries"][k].update(d)
    cur["tags"].update(b.get("tags") or {})
    state.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    print("✓ 保存: config.json\n\n── セットアップの状態 ──\n✗ 元ブック: 無い"); sys.exit(0)
'''

START = {"deliveries": {"morning": {"sendTime": "now", "nameFormat": "{md}", "copyTitlePattern": "x"},
                        "result": {"sendTime": "now", "nameFormat": "{md} 予想結果", "copyTitlePattern": "結果"}},
         "tags": {"morning": ["フェーズ②", "新規登録"], "result": ["フェーズ②", "新規登録"], "test": ["テスト0"]}}


@pytest.fixture
def nk(tmp_path):
    erume = tmp_path / "erume"
    (erume / "scripts").mkdir(parents=True)
    (erume / "config").mkdir()
    (erume / "scripts" / "deliver.mjs").write_text("// fake", encoding="utf-8")
    (erume / "scripts" / "setup.py").write_text(FAKE_SETUP, encoding="utf-8")
    (erume / "state.json").write_text(json.dumps(START, ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "nk"
    (root / "config").mkdir(parents=True)
    (root / "config" / "control.local.toml").write_text(f'[links]\nerume_dir = "{erume.as_posix()}"\n', encoding="utf-8")
    return root, erume


def test_norm_timing_same_and_send_time():
    assert E.norm_timing("前回と同じ") == "same" and E.norm_timing("same") == "same"
    assert E.norm_send_time("すぐ") == "now" and E.norm_send_time("7:05") == "07:05"
    with pytest.raises(ValueError):
        E.norm_send_time("erumeの設定どおり")         # erume 自身の値なので「設定どおり」は書けない


def test_clean_tags():
    assert E.clean_tags("フェーズ②, 新規登録、フェーズ②\n\n テスト ") == ["フェーズ②", "新規登録", "テスト"]
    assert E.clean_tags(["a", " a ", "", "b"]) == ["a", "b"]


def test_make_bundle_only_changes_and_refuses_empty_tags():
    assert E.make_bundle(START, {"deliveries": {"morning": {"sendTime": "すぐ", "nameFormat": "{md}"}},
                                 "tags": {"morning": ["フェーズ②", "新規登録"]}}) == {}
    b = E.make_bundle(START, {"deliveries": {"result": {"sendTime": "22:00", "nameFormat": "{md} 予想結果"}},
                              "tags": {"test": "テスト0,テスト1"}})
    assert b == {"deliveries": {"result": {"sendTime": "22:00"}}, "tags": {"test": ["テスト0", "テスト1"]}}
    with pytest.raises(ValueError, match="1つ以上"):
        E.make_bundle(START, {"tags": {"morning": []}})
    with pytest.raises(ValueError, match="空にはできません"):
        E.make_bundle(START, {"deliveries": {"morning": {"nameFormat": " "}}})
    with pytest.raises(ValueError):
        E.make_bundle(START, {"deliveries": {"night": {"sendTime": "now"}}})


def test_read_and_apply_through_erume_setup(nk):
    root, erume = nk
    r = E.read_settings(root)
    assert r["ok"] and r["settings"]["tags"]["test"] == ["テスト0"] and "_comment" not in r["settings"]
    assert r["warning"] == ""
    # 変わらなければ erume を流さない
    r2 = E.apply_settings(root, {"tags": {"morning": ["フェーズ②", "新規登録"]}}, current=r["settings"])
    assert r2["ok"] and not r2["changed"] and not (erume / "last_bundle.json").exists()
    # 確かめるだけ（保存しない）
    r3 = E.apply_settings(root, {"deliveries": {"morning": {"sendTime": "07:00"}}}, dry_run=True)
    assert r3["ok"] and not r3["changed"] and "dry-run" in r3["output"]
    assert json.loads((erume / "state.json").read_text(encoding="utf-8"))["deliveries"]["morning"]["sendTime"] == "now"
    # 保存（erume が保存する。セットアップの状態の一覧は出さない）
    r4 = E.apply_settings(root, {"deliveries": {"morning": {"sendTime": "07:00"}}, "tags": {"result": ["新規登録"]}})
    assert r4["ok"] and r4["changed"] and "セットアップの状態" not in r4["output"]
    st = json.loads((erume / "state.json").read_text(encoding="utf-8"))
    assert st["deliveries"]["morning"]["sendTime"] == "07:00" and st["tags"]["result"] == ["新規登録"]
    # erume が断れば保存できなかったと返す
    r5 = E.apply_settings(root, {"deliveries": {"result": {"nameFormat": "{x}"}}})
    assert not r5["ok"] and "保存しなかった" in r5["error"] and "タイトル" in r5["output"]


def test_local_override_warning(nk):
    root, erume = nk
    (erume / "config" / "config.local.json").write_text(json.dumps({"broadcast": {"deliveries": []}}), encoding="utf-8")
    assert "優先" in E.read_settings(root)["warning"]


def test_without_erume_or_old_erume(nk, tmp_path):
    root, erume = nk
    (erume / "scripts" / "setup.py").unlink()
    r = E.read_settings(root)
    assert not r["ok"] and "setup.py" in r["error"]
    assert not E.apply_settings(root, {"tags": {"test": ["a"]}})["ok"]
    (root / "config" / "control.local.toml").write_text('[links]\nerume_dir = "no_such"\n', encoding="utf-8")
    assert not E.read_settings(root)["ok"]


def test_cli_show_and_set(nk):
    root, erume = nk
    base = [sys.executable, "-m", "stoppred", "erume-settings"]
    run = lambda *a: subprocess.run([*base, *a, "--root", str(root)], cwd=ROOT, capture_output=True, text=True,
                                    encoding="utf-8")
    r = run("show")
    assert r.returncode == 0 and "朝の配信: 時刻 すぐ配信" in r.stdout and "テスト0" in r.stdout
    r = run("show", "--json")
    assert json.loads(r.stdout)["ok"]
    r = run("set", "--result-time", "22:30", "--morning-tags", "フェーズ②,フェーズ④")
    assert r.returncode == 0, r.stderr
    st = json.loads((erume / "state.json").read_text(encoding="utf-8"))
    assert st["deliveries"]["result"]["sendTime"] == "22:30" and st["tags"]["morning"] == ["フェーズ②", "フェーズ④"]
    assert run("set").returncode == 2                                     # 変える項目なし
    assert run("set", "--morning-time", "25:00").returncode == 2          # 読めない時刻
    assert run("set", "--test-tags", " ").returncode == 2                 # タグを空にしない


def test_deliver_test_flag_and_bulk(tmp_path):
    d = tmp_path / "e"
    (d / "config").mkdir(parents=True)
    assert E.build_command(d, "morning", "2026-12-21", "draft", "same", "node", test=True)[-3:] == ["--timing", "same", "--test"]
    assert "--test" not in E.build_command(d, "morning", "2026-12-21", "draft", "", "node")
    bs = S.bulk_settings({})
    assert bs["erume_test"] is False
    assert S.bulk_settings({"bulk_erume_test": True})["erume_test"] is True
    assert "前回と同じ" in S.TIMING_CHOICES


def test_build_bulk_passes_test(tmp_path):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "strategies").mkdir()
    for name in ("holidays.csv", "setup.toml", "sources.toml", "source_info.toml", "predict_types.toml"):
        (root / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    for p in (ROOT / "strategies").glob("*.toml"):
        (root / "strategies" / p.name).write_bytes(p.read_bytes())
    cal = S.load_calendar(root)
    d = date(2026, 12, 21)
    steps = S.build_bulk("predict", d, "stop_next_day", {"erume"}, S.Options(), root=root, cal=cal,
                         erume_mode="check", timing="前回と同じ", erume_test=True)
    assert steps[-1].args[-5:] == ("--mode", "check", "--timing", "same", "--test")
    steps = S.build_bulk("result", d, "stop_next_day", {"erume"}, S.Options(), root=root, cal=cal)
    assert "--test" not in steps[-1].args


def test_cli_erume_has_test_flag():
    r = subprocess.run([sys.executable, "-m", "stoppred", "erume", "--help"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0 and "--test" in r.stdout


def _tk_ok() -> bool:
    try:
        import tkinter as tk
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _tk_ok(), reason="tkinter か画面が無い")
def test_settings_tab_reads_selects_and_saves(nk):
    import tkinter as tk
    from stoppred.gui.settings import SettingsWindow
    root, erume = nk
    top = tk.Tk()
    try:
        w = SettingsWindow(top, root, tab="erume の配信")
        for _ in range(200):                                          # 初めて開いたときだけ別スレッドで読む
            top.update()
            if w.er_cur is not None:
                break
            top.after(20)
        assert w.er_cur is not None
        assert w.er_send["morning"].get() == "すぐ" and w.er_title["result"].get() == "{md} 予想結果"
        lb = w.er_lb["result"]
        assert list(lb.get(0, "end")) == ["フェーズ②", "新規登録", "テスト0"]
        assert [lb.get(i) for i in lb.curselection()] == ["フェーズ②", "新規登録"]
        # タグを足して選ぶ・外す、時刻を変える、仲良し君側のしかたも変える
        w.er_new.set("フェーズ④")
        w._er_add_tag()
        lb.selection_clear(0)
        lb.selection_set(list(lb.get(0, "end")).index("フェーズ④"))
        w.er_send["morning"].set("07:10")
        w.er_mode.set("draft")
        w.er_test.set(True)
        w.er_when["result"].set("前回と同じ")
        assert w.save()
        st = json.loads((erume / "state.json").read_text(encoding="utf-8"))
        assert st["tags"]["result"] == ["新規登録", "フェーズ④"] and st["deliveries"]["morning"]["sendTime"] == "07:10"
        g = S.gui_config(root)
        assert g["bulk_erume_mode"] == "draft" and g["bulk_erume_test"] is True and g["bulk_result_time"] == "前回と同じ"
        # タグを全部外すと保存しない（全員に送らないため）
        import tkinter.messagebox as mb
        errs = []
        orig = mb.showerror
        mb.showerror = lambda *a, **k: errs.append(a)
        try:
            w.er_lb["test"].selection_clear(0, "end")
            assert not w.save()
        finally:
            mb.showerror = orig
        assert errs and json.loads((erume / "state.json").read_text(encoding="utf-8"))["tags"]["test"] == ["テスト0"]
    finally:
        top.destroy()
