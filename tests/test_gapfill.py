"""予想・答え合わせに足りないデータだけを抽出ロイド君に取らせる（stoppred/gapfill.py・tools/extract_only.py）。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from stoppred import extractor as X
from stoppred import gapfill as G
from stoppred.collect import load_collect_config, run_collect
from test_extractor_link import _manifest, droid, repo  # noqa: F401  （fixture を使い回す）


class _R:
    def __init__(self, code: int = 0):
        self.returncode = code


def _cfg(repo):
    return load_collect_config(repo)


# ---- 何を取らせるか（plan） ----------------------------------------------------
def test_plan_groups_missing_inputs_by_batch_and_takes_only_their_parts(repo):
    parts = G.plan(["pts_night", "limit_master", "pts_day", "quote_today", "short_sale_jpx"], [], "predict", _cfg(repo))
    got = [(p.parent, p.children) for p in parts]
    assert got == [("batch_stop_pre", ["jpts", "jax", "jpx"]), ("batch_stop", ["jpxquote"])]
    assert parts[0].logicals == ["pts_night", "limit_master", "pts_day", "short_sale_jpx"]
    assert "jpts・jax・jpx だけ" in parts[0].label()


def test_plan_unknown_input_falls_back_to_the_whole_batch(repo):
    # 表に無い入力（jpxdetail）は [auto_extract.modes] か predict_mode の一括を丸ごと。同じ一括の分は丸ごとにまとめる
    parts = G.plan(["disclosure", "pts_night"], [], "predict", _cfg(repo))
    assert [(p.parent, p.children) for p in parts] == [("batch_stop_pre", [])]


def test_plan_record_only_missing_runs_the_whole_mode_and_nothing_when_nothing_is_missing(repo):
    assert [(p.parent, p.children) for p in G.plan([], ["batch_stop_pre"], "predict", _cfg(repo))] == \
        [("batch_stop_pre", [])]
    assert G.plan([], [], "predict", _cfg(repo)) == []
    # 足りない入力があれば、その取得だけを流せば取得記録もできるので丸ごとにしない
    assert [(p.parent, p.children) for p in G.plan(["pts_day"], ["batch_stop_pre"], "predict", _cfg(repo))] == \
        [("batch_stop_pre", ["jpts"])]


def test_plan_judge_uses_after_close_parts(repo):
    parts = G.plan(["quote_today", "labels_daily"], [], "judge", _cfg(repo))
    assert [(p.parent, p.children) for p in parts] == [("batch_stop", ["jpxquote", "jpx"])]


# ---- collect から流す --------------------------------------------------------------
def _app(droid):
    app = droid.parent
    (app / "cli.py").write_text("# 抽出ロイド君の代わり\n", encoding="utf-8")
    return app


def test_collect_fetches_only_missing_parts_by_default_then_collects_again(repo, droid):
    app = _app(droid)
    X.save_settings(repo, extractor_out=droid, auto_extract=True)   # 足りないデータだけ（[gapfill]）は既定で入
    st = X.load_settings(repo)
    assert st.auto_extract is True and st.gapfill is True
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append((cmd, cwd))
        assert Path(cmd[1]) == G.HELPER and Path(cwd) == app
        if cmd[2] == "batch_stop_pre":
            _manifest(droid, "batch_stop_pre", "2026-12-08T06:00:00", "2026-12-08T06:05:00",
                      ["raw/2026-12-08/pts_Japannext_20261207_FSA四本値_夜.csv",
                       "raw/2026-12-08/pts_Japannext_20261207_FSA四本値_昼.csv"])
        return _R(0)

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    assert calls, "抽出ロイド君を流していない"
    pre = [c for c, _ in calls if c[2] == "batch_stop_pre"]
    assert len(pre) == 1 and "jpts" in pre[0][3].split(",")
    assert all("--mode" not in c for c, _ in calls), "一括を丸ごと流した"
    text = "\n".join(res.lines())
    assert "足りないデータだけを抽出ロイド君に取らせた" in text
    raw = repo / "data" / "raw" / "2026-12-08"
    assert (raw / "pts_Japannext_20261207_FSA四本値_夜.csv").exists()
    rec = json.loads((raw / G.RECORD).read_text(encoding="utf-8"))
    assert rec["purpose"] == "predict" and rec["parts"][0]["parent"] == "batch_stop_pre"
    assert "pts_night" in rec["parts"][0]["logicals"] and rec["runs"][0]["exit_code"] == 0


def test_old_extractor_falls_back_to_the_whole_batch(repo, droid):
    _app(droid)
    X.save_settings(repo, extractor_out=droid, auto_extract=True)
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append(cmd)
        return _R(G.EXIT_NO_HELPER if Path(cmd[1]) == G.HELPER else 0)

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    whole = [c[c.index("--mode") + 1] for c in calls if "--mode" in c]
    assert "batch_stop_pre" in whole
    assert any("版が違い" in x for x in res.lines())


def test_busy_extractor_is_not_taken_for_an_old_version(repo, droid):
    """抽出ロイド君が取得中で始めなかった（終了コード 3）ときは、一括を丸ごと流し直さない。"""
    _app(droid)
    X.save_settings(repo, extractor_out=droid, auto_extract=True)
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append(cmd)
        return _R(G.EXIT_BUSY)

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    assert calls and all(Path(c[1]) == G.HELPER for c in calls)    # 丸ごと（cli.py run --mode）は流していない
    assert any("ほかの取得をしていて始めなかった" in x for x in res.lines())
    assert not any("版が違い" in x for x in res.lines())
    assert G.EXIT_BUSY != G.EXIT_NO_HELPER


def test_no_extractor_body_means_no_run_but_a_note(repo, droid):
    X.save_settings(repo, extractor_out=droid, auto_extract=True)   # droid の1つ上に cli.py が無い
    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0))
    assert any("cli.py が無い" in w and "取ればよいのは" in w for w in res.warnings)
    rec = json.loads((repo / "data" / "raw" / "2026-12-08" / G.RECORD).read_text(encoding="utf-8"))
    assert rec["fetched"] is False and rec["runs"] == [] and "cli.py" in rec["note"]


def test_default_auto_extract_off_only_notes_what_is_missing(repo, droid):
    _app(droid)
    X.save_settings(repo, extractor_out=droid)                     # 既定: 自動抽出は切・[gapfill] は入

    def fake_run(cmd, cwd, timeout):
        raise AssertionError("自動抽出が切なのに流した")

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    note = next(w for w in res.warnings if w.startswith("足りない: "))
    assert "batch_stop_pre（" in note and "自動抽出が切" in note
    rec = json.loads((repo / "data" / "raw" / "2026-12-08" / G.RECORD).read_text(encoding="utf-8"))
    assert rec["fetched"] is False and any("pts_night" in p["logicals"] for p in rec["parts"])
    # [gapfill] も切れば、前と同じく何も残さない
    (repo / "data" / "raw" / "2026-12-08" / G.RECORD).unlink()
    X.save_settings(repo, gapfill=False)
    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    assert not any(w.startswith("足りない: ") for w in res.warnings)
    assert not (repo / "data" / "raw" / "2026-12-08" / G.RECORD).exists()


def test_never_after_the_window_and_off_switch(repo, droid):
    _app(droid)
    X.save_settings(repo, extractor_out=droid, auto_extract=True)

    def fake_run(cmd, cwd, timeout):
        raise AssertionError("流してはいけない")

    res = run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 9, 0), extract_runner=fake_run)
    assert any("自動抽出はしない" in w for w in res.warnings)
    # [gapfill] を切ると、これまでどおり一括を丸ごと流す
    X.save_settings(repo, gapfill=False)
    calls = []

    def whole(cmd, cwd, timeout):
        calls.append(cmd)
        return _R(1)

    run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=whole)
    assert calls and all("--mode" in c for c in calls)


def test_cli_gap_on_off(repo, capsys):
    import argparse
    assert X.load_settings(repo).gapfill is True       # 既定は入（取りに行くのは自動抽出が入のときだけ）
    assert X.cli(argparse.Namespace(action="gap-off"), repo) == 0
    assert X.load_settings(repo).gapfill is False
    assert X.cli(argparse.Namespace(action="gap-on"), repo) == 0
    assert X.load_settings(repo).gapfill is True
    X.cli(argparse.Namespace(action="show"), repo)
    assert "足りないデータだけを取らせる: はい" in capsys.readouterr().out


# ---- 抽出ロイド君が取得中なら待つ ---------------------------------------------------
def test_wait_idle_waits_until_the_running_job_ends(tmp_path):
    seq = [{"job_id": "a", "mode": "batch_stop_pre"}, {"job_id": "a", "mode": "batch_stop_pre"}, None]
    slept = []
    did, what = G.wait_idle(tmp_path, max_sec=600, poll_sec=10, sleep=slept.append, probe=lambda app: seq.pop(0))
    assert did and what == "batch_stop_pre" and slept == [10, 10]
    did, _ = G.wait_idle(tmp_path, max_sec=600, sleep=slept.append, probe=lambda app: None)
    assert not did
    # 長く続いても max_sec で諦める
    slept.clear()
    G.wait_idle(tmp_path, max_sec=30, poll_sec=10, sleep=slept.append, probe=lambda app: {"job_id": "x"})
    assert sum(slept) == 30


def test_active_job_is_none_when_extractor_screen_is_not_running(tmp_path):
    assert G.active_job(tmp_path) is None              # run/server.json が無い


# ---- tools/extract_only.py（抽出ロイド君の Python・フォルダで動く） -----------------------
_FAKE_SETTINGS = '''
MODES = {"batch_stop_pre": {"engine": "batch", "batch_modes": ["jpx", "jax", "tdnet", "jpts"]},
         "jax": {"engine": "jax"}}
def load_settings():
    return {"sleep_min": 2}
'''
_FAKE_STORE = '''
def init_db():
    print("init_db")
def seed_stocks_if_empty():
    pass
'''
_FAKE_CLI = '''
import json
def _run_and_print(mode, tickers, opts):
    print("RUN", json.dumps({"mode": mode, "tickers": tickers, "include": opts.get("batch_include")}))
    return 0
'''


def _fake_extractor(tmp_path: Path) -> Path:
    app = tmp_path / "extractor-droid-no1"
    (app / "core").mkdir(parents=True)
    (app / "core" / "__init__.py").write_text("", encoding="utf-8")
    (app / "core" / "settings.py").write_text(_FAKE_SETTINGS, encoding="utf-8")
    (app / "core" / "store.py").write_text(_FAKE_STORE, encoding="utf-8")
    (app / "cli.py").write_text(_FAKE_CLI, encoding="utf-8")
    return app


def _helper(app: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(G.HELPER), *args], cwd=str(app), capture_output=True,
                          text=True, encoding="utf-8", timeout=60)


def test_extract_only_passes_batch_include(tmp_path):
    app = _fake_extractor(tmp_path)
    cp = _helper(app, "batch_stop_pre", "jpts,jax,nosuch")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    line = next(x for x in cp.stdout.splitlines() if x.startswith("RUN "))
    assert json.loads(line[4:]) == {"mode": "batch_stop_pre", "tickers": ["BULK"], "include": ["jpts", "jax"]}


def test_extract_only_refuses_bad_args_and_reports_other_versions(tmp_path):
    app = _fake_extractor(tmp_path)
    assert _helper(app, "jax", "jax").returncode == 2                  # 一括ではない
    assert _helper(app, "batch_stop_pre", "jpxquote").returncode == 2  # その一括に入っていない
    assert _helper(app, "batch_stop_pre").returncode == 2
    (app / "cli.py").write_text("raise ImportError('別の版')\n", encoding="utf-8")
    cp = _helper(app, "batch_stop_pre", "jax")
    assert cp.returncode == G.EXIT_NO_HELPER and "丸ごと" in cp.stdout
    assert G.EXIT_NO_HELPER != G.EXIT_BUSY


def test_extract_only_passes_through_busy_exit(tmp_path):
    """抽出ロイド君の cli が「取得中なので始めない」（3）を返したら、そのまま 3 を返す（版違いの 9 にしない）。"""
    app = _fake_extractor(tmp_path)
    (app / "cli.py").write_text(_FAKE_CLI.replace("    return 0", "    return 3"), encoding="utf-8")
    assert _helper(app, "batch_stop_pre", "jax").returncode == G.EXIT_BUSY


def test_auto_extract_on_uses_only_missing_parts_when_gapfill_is_on(repo, droid):
    _app(droid)
    X.save_settings(repo, extractor_out=droid, auto_extract=True)
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append(cmd)
        return _R(1)

    run_collect("2026-12-08", root=repo, now=datetime(2026, 12, 8, 6, 0), extract_runner=fake_run)
    assert calls and all(Path(c[1]) == G.HELPER for c in calls)
