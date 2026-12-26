import os
import sys
import time
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_store_in_repo(monkeypatch):
    """予想のテストがこのリポジトリの data/store にデータベースを作らないように（tests/test_store.py は自分で戻す）。"""
    monkeypatch.setenv("NAKAYOSHI_STORE", "0")
    # 本物のデスクトップの T_N_E を読み書きさせない（stoppred/tne.py。tests/test_tne.py は自分で戻す）
    monkeypatch.setenv("NAKAYOSHI_TNE", "0")


@pytest.fixture(autouse=True)
def _no_real_tne(monkeypatch, tmp_path_factory):
    """デスクトップに本物の T_N_E があっても、テストは読まない・書かない（無い場所を指す。tests/test_tne.py は自分で決める）。"""
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(tmp_path_factory.getbasetemp() / "no_T_N_E"))


@pytest.fixture(autouse=True)
def _no_real_koyashi(monkeypatch, tmp_path_factory):
    """同じ PC で本物の肥しが動いていても、テストは窓口につながない（tests/test_koyashi.py は自分で決める）。"""
    monkeypatch.setenv("TAMETE_MADO_FILE", str(tmp_path_factory.getbasetemp() / "no_koyashi" / "mado.json"))


@pytest.fixture(scope="session", autouse=True)
def _fixtures_are_settled():
    """git から取り出した直後でも、実データの見本を「書き終わってから時間がたった」形にする（core/ready.py）。"""
    for p in FIXTURES.rglob("*"):               # backtest_days/ の日付フォルダも（2026-12-07 だけだと取り出した直後に落ちる）
        if p.is_file() and time.time() - p.stat().st_mtime < 600:
            old = time.time() - 600
            os.utime(p, (old, old))


@pytest.fixture
def synth_raw(tmp_path):
    from synth import make_raw
    return make_raw(tmp_path / "raw" / "2026-12-08", with_result_quote=True)


@pytest.fixture
def synth_features(synth_raw, tmp_path):
    from stoppred.features import build
    return build("2026-12-08", synth_raw, history_dir=tmp_path / "hist")
