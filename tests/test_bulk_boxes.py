"""メイン画面の一括ボックス「予想を出す」「結果を出す」と、erume への配信予約（stoppred/erume_deliver.py）。"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from stoppred.erume_deliver import build_command, norm_timing, run
from stoppred.gui import state as S

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "strategies").mkdir()
    for name in ("holidays.csv", "setup.toml", "sources.toml", "source_info.toml", "predict_types.toml"):
        (root / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    for p in (ROOT / "strategies").glob("*.toml"):
        (root / "strategies" / p.name).write_bytes(p.read_bytes())
    return root


def _cmds(steps):
    return [s.args[0] for s in steps]


def test_predict_kinds_follow_files(repo):
    kinds = S.predict_kinds(repo)
    keys = [k for k, _t in kinds]
    assert keys[0] == "stop_next_day" and "hold_1week" in keys and S.BULK_ALL in keys
    assert "type:1" in keys and "type:L1" in keys
    # 予想パターンが増えれば、そのまま選択肢に出る
    (repo / "strategies" / "new_one.toml").write_text('name = "new_one"\ntitle = "新しい予想"\nhorizon_days = 1\n',
                                                     encoding="utf-8")
    assert ("new_one", "新しい予想（new_one）") in S.predict_kinds(repo)
    # オフにした予想タイプは出ない
    from stoppred.ptypes import save_enabled
    save_enabled(repo, {"4": False})
    assert "type:4" not in [k for k, _t in S.predict_kinds(repo)]


def test_build_bulk_predict_all_steps(repo):
    cal = S.load_calendar(repo)
    d = date(2026, 12, 9)
    chosen = {k for k, _t, _d in S.BULK_STEPS["predict"]}
    steps = S.build_bulk("predict", d, "stop_next_day", chosen, S.Options(), root=repo, cal=cal, timing="7:05")
    assert _cmds(steps) == ["extractor", "collect", "predict", "types", "image", "erume"]
    assert steps[0].args[:4] == ("extractor", "run", "--mode", "batch_stop_pre") and "--no-collect" in steps[0].args
    pred = steps[2]
    assert pred.ok_codes == (0, 4) and "--date" in pred.args and "2026-12-09" in pred.args
    assert steps[4].args == ("image", "--date", "2026-12-09", "--strategy", "stop_next_day", "--kind", "predict")
    assert steps[5].args == ("erume", "--kind", "morning", "--date", "2026-12-09", "--mode", "register",
                             "--timing", "07:05")
    assert steps[5].ok_codes == (0,)


def test_build_bulk_choices_and_types(repo):
    cal = S.load_calendar(repo)
    d = date(2026, 12, 9)
    # 工程を選ぶ: 画像と erume だけ（予想はやり直さない）
    steps = S.build_bulk("predict", d, "stop_next_day", {"image", "erume"}, S.Options(), root=repo, cal=cal)
    assert _cmds(steps) == ["image", "erume"] and "--timing" not in steps[1].args
    # 予想タイプ: 本番の予想 → そのタイプだけ。画像・erume は流さない（タイプの画像はまだ無い）
    steps = S.build_bulk("predict", d, "type:4", {"collect", "run", "image", "erume"}, S.Options(), root=repo, cal=cal)
    assert _cmds(steps) == ["collect", "predict", "types"]
    assert steps[2].args[-2:] == ("--only", "4")
    assert not S.bulk_can(repo, "type:4", "image")[0] and S.bulk_can(repo, "type:1", "image")[0]
    # 1週間保有は erume には配らない（erume が読むのは stop_next_day の画像）
    steps = S.build_bulk("predict", d, "hold_1week", {"run", "image", "erume"}, S.Options(), root=repo, cal=cal)
    assert _cmds(steps)[-1] == "image" and not S.bulk_can(repo, "hold_1week", "erume")[0]
    # 全パターン: パターンごとに予想と画像、erume は1回
    steps = S.build_bulk("predict", d, S.BULK_ALL, {"run", "image", "erume"}, S.Options(), root=repo, cal=cal)
    assert _cmds(steps).count("predict") == 3 and _cmds(steps).count("image") == 3 and _cmds(steps).count("erume") == 1
    # 試し実行では画像と erume を流さない
    steps = S.build_bulk("predict", d, "stop_next_day", {"run", "image", "erume"}, S.Options(dry_run=True),
                         root=repo, cal=cal)
    assert _cmds(steps) == ["predict"]
    with pytest.raises(ValueError):
        S.build_bulk("predict", d, "stop_next_day", {"erume"}, S.Options(), root=repo, cal=cal, timing="25:00")


def test_build_bulk_result(repo):
    cal = S.load_calendar(repo)
    d = date(2026, 12, 9)
    chosen = {"collect", "run", "image", "erume"}
    steps = S.build_bulk("result", d, "stop_next_day", chosen, S.Options(), root=repo, cal=cal,
                         result_image="separate", erume_mode="draft", timing="22:00")
    assert _cmds(steps) == ["collect", "judge", "types", "image", "erume"]
    assert "--for" in steps[0].args and steps[1].ok_codes == (0, 4)
    assert steps[3].args == ("image", "--date", "2026-12-09", "--strategy", "stop_next_day", "--kind", "judge",
                             "--split", "separate")
    assert steps[4].args == ("erume", "--kind", "result", "--date", "2026-12-09", "--mode", "draft", "--timing", "22:00")
    # 全パターン: 夜の処理と同じ答え合わせ。結果画像は翌日に答えが出るパターンだけ
    steps = S.build_bulk("result", d, S.BULK_ALL, {"run", "image"}, S.Options(), root=repo, cal=cal)
    assert _cmds(steps).count("judge") == 3
    imgs = [s for s in steps if s.args[0] == "image"]
    assert [s.args[4] for s in imgs] == ["stop_next_day"]
    # 抽出ロイド君は結果用のモード
    steps = S.build_bulk("result", d, "stop_next_day", {"extract"}, S.Options(), root=repo, cal=cal)
    assert steps[0].args[:4] == ("extractor", "run", "--mode", "batch_stop")


def test_bulk_settings_defaults_and_saved():
    bs = S.bulk_settings({})
    assert bs["predict"] == {"collect", "run", "image", "erume"} and bs["result_image"] == "both"
    assert bs["erume_mode"] == "register" and bs["kind"] == "stop_next_day"
    bs = S.bulk_settings({"bulk_predict_steps": ["run"], "bulk_result_steps": [], "bulk_result_image": "up",
                          "bulk_erume_mode": "check", "bulk_kind": "type:2"})
    assert bs["predict"] == {"run"} and bs["result"] == set() and bs["result_image"] == "up"
    assert bs["erume_mode"] == "check" and bs["kind"] == "type:2"


def test_norm_timing():
    assert norm_timing("") == "" and norm_timing("erume の設定どおり") == ""
    assert norm_timing("すぐ") == "now" and norm_timing("７：００") == "07:00" and norm_timing("22:30") == "22:30"
    with pytest.raises(ValueError):
        norm_timing("夜")


def _fake_erume(tmp_path: Path) -> Path:
    d = tmp_path / "erume"
    (d / "scripts").mkdir(parents=True)
    (d / "config").mkdir()
    (d / "scripts" / "deliver.mjs").write_text("// fake", encoding="utf-8")
    (d / "config" / "config.example.json").write_text(json.dumps({"upload": {"screenshotDir": "shots"}}),
                                                      encoding="utf-8")
    return d


def test_build_command_register_uses_erume_approval_dir(tmp_path):
    d = _fake_erume(tmp_path)
    cmd = build_command(d, "morning", "2026-12-09", "register", "07:00", "node")
    assert cmd[2:] == ["--kind", "morning", "--date", "2026-12-09", "--register", "--approval-dir",
                       str(d / "shots"), "--timing", "07:00"]
    assert "--draft" in build_command(d, "result", "2026-12-09", "draft", "", "node")
    assert build_command(d, "result", "2026-12-09", "check", "", "node")[2:] == ["--kind", "result", "--date", "2026-12-09"]


@pytest.mark.skipif(os.name == "nt", reason="偽の node はシェルスクリプト")
def test_run_calls_erume_and_falls_back_to_draft(tmp_path, monkeypatch, capsys):
    root = tmp_path / "nk"
    (root / "config").mkdir(parents=True)
    d = _fake_erume(tmp_path)
    (root / "config" / "control.local.toml").write_text(f'[links]\nerume_dir = "{d.as_posix()}"\n', encoding="utf-8")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    node = bin_ / "node"
    node.write_text('#!/bin/sh\necho "args: $*"\nexit 0\n', encoding="utf-8")
    node.chmod(node.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr("stoppred.erume_deliver.erume_screen_up", lambda _r: False)
    code = run(root, "morning", "2026-12-09", mode="register", timing="")
    out = capsys.readouterr().out
    assert code == 0
    assert "下書きまでにする" in out and "--draft" in out and "--register" not in out.split("args:")[1]
    monkeypatch.setattr("stoppred.erume_deliver.erume_screen_up", lambda _r: True)
    assert run(root, "result", "2026-12-09", mode="register", timing="すぐ") == 0
    out = capsys.readouterr().out
    assert "--register --approval-dir" in out and "--timing now" in out


def test_run_without_erume_says_how_to_fix(tmp_path, capsys):
    root = tmp_path / "nk"
    (root / "config").mkdir(parents=True)
    (root / "config" / "control.local.toml").write_text('[links]\nerume_dir = "no_such_dir"\n', encoding="utf-8")
    assert run(root, "morning", "2026-12-09") == 2
    err = capsys.readouterr().err
    assert "deliver.mjs" in err or "見つからない" in err
    assert "直し方" in err


def test_cli_parses_erume():
    r = subprocess.run([sys.executable, "-m", "stoppred", "erume", "--help"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0 and "--timing" in r.stdout


def _tk_ok() -> bool:
    try:
        import tkinter as tk
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _tk_ok(), reason="tkinter か画面が無い")
def test_main_screen_two_boxes_saved(repo):
    from stoppred.gui import stats as T
    from stoppred.gui.app import App
    app = App(repo, "2026-12-10")
    try:
        app.tk.update()
        assert set(app.bulk_btn) == {"predict", "result"}
        assert [b.cget("text") for b in app.opt_buttons] == ["抽出ロイド君で抽出"]
        # 前の朝①②・夜③④・保守のボタンはメイン画面に無い
        texts = []

        def walk(w):
            for c in w.winfo_children():
                try:
                    texts.append(str(c.cget("text")))
                except Exception:  # noqa: BLE001
                    pass
                walk(c)
        walk(app.ops_frame)
        assert not any(t.startswith(("① ", "② ", "③ ", "④ ", "運用チェック", "出力フォルダを開く")) for t in texts)
        # 予想タイプを選ぶと画像と erume は押せない
        label = dict(app.bulk_kinds)["type:4"]
        app.bulk_kind_var.set(label)
        app._bulk_changed()
        assert app.bulk_checks["predict"]["erume"].instate(["disabled"])
        assert "予想タイプの画像" in app.bulk_note["predict"].cget("text")
        app.bulk_vars["result"]["extract"].set(True)
        app.bulk_split_var.set(app.split_names["up"])
        app._bulk_changed()
        saved = S.gui_config(repo)
        assert saved["bulk_kind"] == "type:4" and "extract" in saved["bulk_result_steps"]
        assert saved["bulk_result_image"] == "up"
        assert T  # save_local を使っている
        # 何も選ばないと流さない
        for v in app.bulk_vars["predict"].values():
            v.set(False)
        import tkinter.messagebox as mb
        shown = []
        orig = mb.showinfo
        mb.showinfo = lambda *a, **k: shown.append(a)
        try:
            app.run_bulk("predict")
        finally:
            mb.showinfo = orig
        assert shown and not app.runner.running
    finally:
        app.tk.destroy()
    app2 = App(repo, "2026-12-10")                                  # 次に開いたときも同じ
    try:
        assert app2.bulk_kind() == "type:4" and app2.bulk_vars["result"]["extract"].get()
    finally:
        app2.tk.destroy()


@pytest.mark.skipif(not _tk_ok(), reason="tkinter か画面が無い")
def test_runner_stops_after_failed_step(repo):
    import queue as q
    from stoppred.gui.app import Runner
    r = Runner(repo)
    steps = [S.Step("a", ("codes", "E01"), ok_codes=(0,)),
             S.Step("b", ("no-such-command",), ok_codes=(0,)),
             S.Step("c", ("codes", "E02"))]
    r.start("t", steps)
    r.thread.join(60)
    msgs = []
    while True:
        try:
            msgs.append(r.q.get_nowait())
        except q.Empty:
            break
    done = [m for m in msgs if m[0] == "job_done"][0]
    assert [c[0] for c in done[2]] == ["a", "b"]
    assert any(m[0] == "line" and "ここで止めました" in m[1] and "c" in m[1] for m in msgs)
