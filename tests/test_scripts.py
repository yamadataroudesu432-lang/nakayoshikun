"""毎日の自動実行のスクリプト（B）。合成データで predict → judge が通り、終了コードが stoppred のものになる。"""
import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT


@pytest.mark.skipif(sys.platform.startswith("win"), reason="bash のスクリプト")
def test_daily_scripts(tmp_path):
    from synth import make_raw
    root = tmp_path / "repo"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", ".venv",
                                                              "__pycache__", "*.egg-info", "collect.local.toml"))
    make_raw(root / "data" / "raw" / "2026-12-08", with_result_quote=True)
    env = {**os.environ, "WAIT_MIN": "0", "PYTHONPATH": str(root), "PYTHON": sys.executable}
    p = subprocess.run(["bash", str(root / "scripts" / "daily_predict.sh"), "2026-12-08"], env=env)
    assert p.returncode == 4                                   # 合成データは条件該当が10未満
    j = subprocess.run(["bash", str(root / "scripts" / "daily_judge.sh"), "2026-12-08"], env=env)
    assert j.returncode == 0
    d = root / "out" / "2026-12-08" / "stop_next_day"
    assert (d / "_DONE").exists() and (d / "_JUDGED").exists()
    assert (root / "out" / "2026-12-08" / "hold_1week" / "_DONE").exists()
    log = (root / "out" / "daily.log").read_text(encoding="utf-8")
    assert "predict 2026-12-08 stop_next_day 終了コード 4" in log
    assert "predict 2026-12-08 hold_1week 終了コード" in log
    assert "judge 2026-12-08 stop_next_day 終了コード 0" in log
    assert "judge 2026-12-08 hold_1week 終了コード 0" in log      # 5営業日前の予想が無いので飛ばす
    h = subprocess.run(["bash", str(root / "scripts" / "daily_predict.sh"), "2026-12-06"], env=env)
    assert h.returncode == 3                                   # 休場日
