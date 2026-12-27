"""朝の予想の取り込みが、待つ・取らせる・集め直すを合わせて --wait-min 分で終わる（KI-39）。

前は、取得記録を待つ30分・取得中が終わるのを待つ30分・集め直しの30分が重なり、90分かかった。
"""
from __future__ import annotations

from datetime import datetime

import pytest

from conftest import ROOT
from stoppred import gapfill as G
from stoppred.collect import run_collect
from stoppred.extractor import ExtractRun
from test_collect import T, world  # noqa: F401  （fixture を使い回す）

NOW = datetime(2026, 12, 8, 6, 0)


@pytest.fixture
def late(world, monkeypatch):
    """予想直前の取得記録がまだ無い朝。pre.write_text(body) で「取得が終わった」にする。"""
    pre = next((world["out"] / "manifest").glob("*batch_stop_pre.json"))
    body = pre.read_text(encoding="utf-8")
    pre.unlink()
    (world["out"].parent / "cli.py").write_text("# 抽出ロイド君の代わり\n", encoding="utf-8")
    st = {"slept": 0.0, "busy": False, "done_at": None, "runs": [], "code": 3}

    def sleep(sec):
        st["slept"] += sec
        if st["done_at"] is not None and st["slept"] >= st["done_at"] * 60:
            pre.write_text(body, encoding="utf-8")
            st["busy"] = False

    def run_parts(out_dir, parts, *, cfg, **kw):
        st["runs"].append((st["slept"] / 60, cfg["auto_extract"]["timeout_min"]))
        if st["code"] == 0:
            pre.write_text(body, encoding="utf-8")
        return [ExtractRun(p.label(), [], "", exit_code=st["code"]) for p in parts]

    monkeypatch.setattr(G, "active_job", lambda app: {"job_id": "x", "mode": "batch_stop"} if st["busy"] else None)
    monkeypatch.setattr(G, "run_parts", run_parts)
    st["collect"] = lambda **kw: run_collect(T, root=world["root"], extractor_out=world["out"], now=NOW, sleep=sleep,
                                             auto_extract=True, **{"wait_min": 30, **kw})
    return st


def test_busy_extractor_does_not_stretch_the_wait(late):
    late["busy"] = True
    res = late["collect"]()
    assert late["slept"] == 30 * 60 and late["runs"] == []      # 前は 90 分
    assert not res.ready and res.lacking_modes == ["batch_stop_pre"]
    assert any("待ち時間の上限" in w for w in res.lines())


def test_idle_extractor_is_asked_before_the_limit_with_the_time_left(late):
    late["code"] = 0
    res = late["collect"]()
    assert res.ready and late["slept"] == 20 * 60
    (at, timeout), = late["runs"]
    assert at == 20 and 9 < timeout <= 10


def test_refused_run_still_waits_until_the_limit(late):
    late["done_at"] = 25                                        # 画面からは見えない取得（cli）が 25 分で終わる
    res = late["collect"]()
    assert len(late["runs"]) == 1 and res.ready and late["slept"] == 25 * 60
    assert any("取らせた" in x for x in res.extract_runs)


def test_refused_run_ends_at_the_limit(late):
    res = late["collect"]()
    assert not res.ready and late["slept"] == 30 * 60


def test_no_wait_keeps_the_old_behaviour(late):
    late["busy"], late["done_at"] = True, 12                    # 画面のボタン（待たない）は、取得中なら終わるのを待つ
    res = late["collect"](wait_min=0)
    assert res.ready and late["slept"] == 12 * 60


def test_scripts_count_the_collect_time_in():
    bat = (ROOT / "scripts" / "daily_predict.bat").read_text(encoding="utf-8")
    assert "set /a W=T1-T0" in bat and "set /a W=0" not in bat
    assert "SECONDS / 60" in (ROOT / "scripts" / "daily_predict.sh").read_text(encoding="utf-8")
