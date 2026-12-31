"""出力先を変えた試しの予想（--out）が、本番の記録（データベース・T_N_E・答え合わせの台帳）に触らないこと。

Windows 実機で、試しの予想が T_N_E の <予想日>.png（erume が配信に読む）と data/store を書きかえた（KI-37）。
"""
from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path

import pytest

from stoppred import tne as T
from stoppred.api import is_trial_out, run_predict
from stoppred.evaluate.judge import run_judge

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-08"


@pytest.fixture
def app(tmp_path, monkeypatch, _no_store_in_repo, _no_real_tne):
    pytest.importorskip("PIL")
    r = tmp_path / "app"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, r / d, ignore=shutil.ignore_patterns("*.local.toml"))
    monkeypatch.setenv("NAKAYOSHI_STORE", "1")
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(tmp_path / "T_N_E"))
    T.setup(r)
    return r


def _files(*tops: Path) -> dict[str, int]:
    return {str(p): p.stat().st_mtime_ns for top in tops for p in top.rglob("*") if p.is_file()}


def _records(app: Path) -> Path:
    return app / "data" / "history" / "stop_next_day" / "records.csv"


def test_trial_out_leaves_store_tne_and_records_alone(app, synth_raw, tmp_path):
    tne, store, trial = tmp_path / "T_N_E", app / "data" / "store", tmp_path / "trial"
    before = _files(tne, store)
    assert run_predict(DAY, raw_dir=synth_raw, root=app, out_root=trial).exit_code in (0, 4)
    assert run_judge(DAY, raw_dir=synth_raw, root=app, out_root=trial).exit_code in (0, 4)
    assert (trial / DAY / "stop_next_day" / "_DONE").exists()
    assert (trial / DAY / "stop_next_day" / "_JUDGED").exists()
    assert _files(tne, store) == before
    assert not _records(app).exists()


@pytest.mark.parametrize("explicit", [False, True])
def test_usual_out_still_writes_everything(app, synth_raw, tmp_path, explicit):
    """いつもの out/（省いても、同じ場所を書いても）は今までどおり全部に書く。"""
    out = app / "out" if explicit else None
    assert run_predict(DAY, raw_dir=synth_raw, root=app, out_root=out).exit_code in (0, 4)
    assert run_judge(DAY, raw_dir=synth_raw, root=app, out_root=out).exit_code in (0, 4)
    assert (app / "data" / "store" / "nakayoshi.sqlite").exists()
    images = tmp_path / "T_N_E" / T.OUT_DIR / T.IMAGES
    assert (images / T.PREDICT_IMAGES / f"{DAY}.png").exists() and (images / T.JUDGE_IMAGES / f"{DAY}.png").exists()
    assert _records(app).exists()


def test_is_trial_out(tmp_path, monkeypatch):
    assert not is_trial_out(tmp_path, None) and not is_trial_out(tmp_path, tmp_path / "out")
    assert is_trial_out(tmp_path, tmp_path / "other")
    monkeypatch.chdir(tmp_path)
    assert not is_trial_out(tmp_path, "out" + os.sep) and is_trial_out(tmp_path, "試し")


def test_setup_smoke_test_leaves_store_and_tne_alone(app, tmp_path):
    """setup.bat の動作確認（合成データの 2026-12-08）が、本物の 12/08 の記録を上書きしない（KI-38）。"""
    from stoppred.tools.setup_env import smoke_test
    shutil.copytree(ROOT / "tests", app / "tests", ignore=shutil.ignore_patterns("fixtures", "test_*", "__pycache__"))
    said = []

    class Rep:
        def head(self, text):
            pass

        def ok(self, text):
            said.append(text)

        def err(self, text):
            raise AssertionError(text)

    before = _files(tmp_path / "T_N_E")
    smoke_test(app, Rep(), run_tests=False, run=None, today=date(2026, 12, 11))   # 休場日は 2027 年分まで
    assert any("合成データで予想を1回作れました" in s for s in said)
    assert _files(tmp_path / "T_N_E") == before and not (app / "data" / "store").exists()
