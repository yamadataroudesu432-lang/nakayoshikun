"""一括セットアップ（python -m stoppred setup）。タスク スケジューラ・crontab はコマンドを横取りして確かめる。"""
import shutil
from datetime import date
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred.collect import extractor_out_dir, load_collect_config
from stoppred.tools.setup_env import (CRON_BEGIN, CRON_END, cron_block, find_extractor, normalize_extractor,
                                      replace_cron_block, run_setup, task_xml, TASKS)


def _no_net():
    raise OSError("ネットなし")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "nakayoshikun"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", ".venv",
                                                              "__pycache__", "*.egg-info", "collect.local.toml"))
    return root


@pytest.fixture
def extractor(tmp_path):
    out = tmp_path / "extractor-droid-no1-main" / "output"
    (out / "manifest").mkdir(parents=True)
    (out / "manifest" / "20261209_053000_batch_stop_pre.json").write_text("{}", encoding="utf-8")
    return out


class FakeRunner:
    def __init__(self, fail_xml=False, crontab="", no_crontab=False):
        self.calls, self.fail_xml, self.crontab, self.no_crontab = [], fail_xml, crontab, no_crontab
        self.xml = {}

    def __call__(self, cmd, input_text=None):
        self.calls.append(cmd)
        if cmd[0] == "schtasks" and "/XML" in cmd:
            self.xml[cmd[cmd.index("/TN") + 1]] = Path(cmd[cmd.index("/XML") + 1]).read_text(encoding="utf-16")
            return (1, "エラー") if self.fail_xml else (0, "成功")
        if cmd[0] == "schtasks":
            return 0, "成功"
        if cmd[0] == "crontab":
            if self.no_crontab:
                return 127, ""
            if cmd[1] == "-l":
                return (0, self.crontab) if self.crontab else (1, "no crontab for user")
            self.crontab = input_text
            return 0, ""
        return 127, ""


def test_setup_windows_registers_tasks_and_writes_local_config(repo, extractor):
    run = FakeRunner()
    rc = run_setup(repo, extractor_out=str(extractor.parent), system="Windows", run=run,
                   today=date(2026, 12, 10), fetch=_no_net, echo=False)
    assert rc == 0
    for d in ("data/raw", "data/history", "out"):
        assert (repo / d).is_dir()
    # 抽出ロイド君のフォルダ（output の親）を渡しても output を使い、この PC だけの設定に書く
    cfg = load_collect_config(repo)
    assert extractor_out_dir(cfg, repo) == extractor
    assert "collect.local.toml" in (repo / ".gitignore").read_text(encoding="utf-8")
    # タスク スケジューラ: 3つを XML で登録し、登録できたか確かめる
    assert set(run.xml) == {"仲良し君 予想", "仲良し君 答え合わせ", "仲良し君 較正"}
    x = run.xml["仲良し君 予想"]
    assert "T06:00:00</StartBoundary>" in x and "<Monday/>" in x and "<Saturday/>" not in x
    assert "<WakeToRun>true</WakeToRun>" in x and "<StartWhenAvailable>true</StartWhenAvailable>" in x
    assert f'"{repo / "scripts" / "daily_predict.bat"}"' in x
    assert "T19:00:00" in run.xml["仲良し君 答え合わせ"]
    assert "<Saturday/>" in run.xml["仲良し君 較正"]
    assert ["schtasks", "/Query", "/TN", "仲良し君 予想"] in run.calls
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8")
    assert "合成データで予想を1回作れました" in log
    assert "セットアップ完了" in log


def test_setup_windows_falls_back_to_simple_schtasks(repo, extractor):
    run = FakeRunner(fail_xml=True)
    rc = run_setup(repo, extractor_out=str(extractor), system="Windows", run=run, fetch=_no_net, echo=False)
    assert rc == 0
    simple = [c for c in run.calls if c[:2] == ["schtasks", "/Create"] and "/TR" in c]
    assert len(simple) == 3
    c = simple[0]
    assert c[c.index("/TR") + 1] == f'"{repo / "scripts" / "daily_predict.bat"}"'
    assert c[c.index("/D") + 1] == "MON,TUE,WED,THU,FRI" and c[c.index("/ST") + 1] == "06:00"


def test_setup_unix_installs_cron_block_idempotently(repo, extractor):
    run = FakeRunner(crontab="MAILTO=me\n0 1 * * * echo other\n")
    assert run_setup(repo, extractor_out=str(extractor), system="Linux", run=run, fetch=_no_net, echo=False) == 0
    first = run.crontab
    assert first.startswith("MAILTO=me\n0 1 * * * echo other\n")
    assert first.count(CRON_BEGIN) == 1 and "daily_predict.sh" in first and "weekly_calibrate.sh" in first
    run_setup(repo, extractor_out=str(extractor), system="Linux", run=run, fetch=_no_net, echo=False)
    assert run.crontab == first                                  # 何度やっても同じ
    run_setup(repo, system="Linux", run=run, unschedule=True, echo=False)
    assert CRON_BEGIN not in run.crontab and "echo other" in run.crontab


def test_setup_without_crontab_or_extractor_is_only_a_warning(repo):
    run = FakeRunner(no_crontab=True)
    rc = run_setup(repo, system="Linux", run=run, fetch=_no_net, echo=False)
    assert rc == 0                                               # ⚠ だけ（手でファイルを置く運用もある）
    assert not (repo / "config" / "collect.local.toml").exists()


def test_setup_dry_run_changes_nothing(repo, extractor):
    run = FakeRunner()
    before = (repo / "config" / "holidays.csv").read_bytes()
    assert run_setup(repo, extractor_out=str(extractor), system="Windows", run=run, dry_run=True,
                     fetch=_no_net, echo=False) == 0
    assert run.calls == [] and not (repo / "out").exists()
    assert not (repo / "config" / "collect.local.toml").exists()
    assert (repo / "config" / "holidays.csv").read_bytes() == before


def test_setup_adds_missing_calendar_year(repo, extractor):
    run_setup(repo, extractor_out=str(extractor), schedule=False, today=date(2027, 1, 4), fetch=_no_net,
              echo=False, system="Linux", run=FakeRunner())
    from stoppred.core.jp_calendar import read_holidays_csv
    years = {d.year for d in read_holidays_csv(repo / "config" / "holidays.csv")}
    assert {2026, 2027, 2028} <= years


def test_find_extractor_and_normalize(tmp_path, extractor):
    root = tmp_path / "nakayoshikun"
    root.mkdir()
    cfg = {"extractor": {"names": ["extractor-droid-no1"], "search": [".."]}}
    assert find_extractor(root, cfg) == [extractor.resolve()]
    assert normalize_extractor(extractor.parent) == extractor
    assert normalize_extractor(extractor) == extractor


def test_task_xml_escapes_paths():
    x = task_xml(TASKS[0], Path("C:/a & b/scripts/daily_predict.bat"), Path("C:/a & b"), "06:00",
                 user="PC\\r", wake=False, start_when_available=True, start=date(2026, 12, 10))
    assert "a &amp; b" in x and "<UserId>PC\\r</UserId>" in x and "<WakeToRun>false</WakeToRun>" in x
    assert "<StartBoundary>2026-12-10T06:00:00</StartBoundary>" in x


def test_cron_block_and_replace():
    cfg = {"schedule": {"predict": "6:05", "judge": "19:00", "calibrate": "09:00"}}
    b = cron_block(Path("/x/naka yoshi"), cfg, jst=False)
    assert "CRON_TZ=Asia/Tokyo" in b and "5 6 * * 1-5 '/x/naka yoshi/scripts/daily_predict.sh'" in b
    assert "CRON_TZ" not in cron_block(Path("/x"), cfg, jst=True)
    cur = f"A\n{CRON_BEGIN}\nold\n{CRON_END}\nB\n"
    new = replace_cron_block(cur, b)
    assert "old" not in new and new.startswith("A\nB\n") and new.count(CRON_BEGIN) == 1


def test_setup_calendar_locked_file_is_a_warning_when_years_are_present(repo, extractor, monkeypatch):
    """実機（2026-12-10）: holidays.csv.tmp → holidays.csv が WinError 5。年がそろっていれば ⚠ で続ける。"""
    import stoppred.core.jp_calendar as jc
    p = repo / "config" / "holidays.csv"
    p.write_bytes(p.read_bytes()[3:])                            # BOM なしの古いファイル

    def locked(path, rows, **kw):
        raise jc.HolidaysWriteError(Path(path), PermissionError(5, "アクセスが拒否されました"))
    monkeypatch.setattr(jc, "write_holidays_csv", locked)
    rc = run_setup(repo, extractor_out=str(extractor), schedule=False, system="Windows", run=FakeRunner(),
                   today=date(2026, 12, 11), fetch=_no_net, echo=False)
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8")
    assert rc == 0 and "✗" not in log.split("■ 3.")[1].split("■ 4.")[0]
    assert "Excel などで開いていたら閉じて" in log
    rc = run_setup(repo, extractor_out=str(extractor), schedule=False, system="Windows", run=FakeRunner(),
                   today=date(2027, 1, 4), fetch=_no_net, echo=False)
    assert rc == 1                                               # 2028 年を入れられないのは ✗
