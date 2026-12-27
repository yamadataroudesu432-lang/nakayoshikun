"""記録と設定の自動の控え（stoppred/backup.py、N-06）。架空の中身だけ。"""
import sqlite3
from collections import namedtuple
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from stoppred import backup as B
from stoppred.core import store

JST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 8, 20, 0, tzinfo=JST)


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "app"
    (r / "config").mkdir(parents=True)
    (r / "config" / "control.local.toml").write_text("[count]\nup = 5\n", encoding="utf-8")
    (r / "config" / "control.toml").write_text("", encoding="utf-8")
    h = r / "data" / "history" / "stop_next_day"
    h.mkdir(parents=True)
    (h / "records.csv").write_text("date,code\n" + "2026-12-08,1300\n" * 50, encoding="utf-8")
    with closing(store.connect(r)) as con, con:
        con.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?)",
                        [("2026-12-08", f"{i}.csv", "m", 1, 0, 1, b"x" * 100, "t") for i in range(200)])
    return r


def add_rows(root, n, start=1000):
    with closing(store.connect(root)) as con, con:
        con.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?)",
                        [("2026-12-09", f"{start + i}.csv", "m", 1, 0, 1, b"x", "t") for i in range(n)])


def test_restored_counts_match_while_db_is_open(root, tmp_path):
    con = store.connect(root)                                  # 開いたまま・確定していない書き込みがある
    con.execute("INSERT INTO files VALUES ('2026-12-10','途中','m',1,0,1,x'00','t')")
    res = B.run_backup(root, now=NOW)
    con.rollback()
    con.close()
    assert res.path.name == "20261208-200000" and not list(res.path.parent.glob("*.part"))
    dest = tmp_path / "戻し先"
    lines = B.restore_to(res.path, dest)
    assert "一致" in lines[0]
    with closing(sqlite3.connect(dest / "data" / "store" / "nakayoshi.sqlite")) as c:
        assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 200
    names = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
    assert names == {"config/control.local.toml", "data/history/stop_next_day/records.csv", "data/store/nakayoshi.sqlite"}
    assert (dest / "config" / "control.local.toml").read_bytes() == (root / "config" / "control.local.toml").read_bytes()
    with pytest.raises(B.BackupError, match="空のフォルダ"):    # 中身のある所へは戻さない
        B.restore_to(res.path, dest)


def test_once_a_day_and_ten_generations(root):
    base = root / "backups"
    base.mkdir()
    (base / "自分のメモ").mkdir()
    (base / "20200101-000000").mkdir()                          # 一覧の無いフォルダは控えと数えず、消さない
    for i in range(13):
        t = NOW + timedelta(days=i)
        assert B.run_backup(root, daily=True, now=t).path
        assert B.run_backup(root, daily=True, now=t + timedelta(minutes=5)).path is None
    gens = B.generations(base)
    assert len(gens) == 10 and gens[-1].name.startswith("20261220") and gens[0].name.startswith("20261211")
    assert (base / "自分のメモ").is_dir() and (base / "20200101-000000").is_dir()
    assert B.run_backup(root, now=NOW + timedelta(days=12, hours=1)).path          # 手で取るのは何度でも


def test_shrunk_data_does_not_push_out_good_backups(root):
    for i in range(10):
        B.run_backup(root, now=NOW + timedelta(days=i))
    store.db_path(root).unlink()
    store.connect(root).close()                                # 空のデータベースになった
    for i in range(10, 35):
        res = B.run_backup(root, now=NOW + timedelta(days=i))
        if i == 10:
            assert any("大きく減っている" in x and "200" in x for x in res.lines)
    good = [p for p in B.generations(root / "backups") if any(B._count(e) >= 200 for e in B.read_manifest(p)["files"])]
    assert len(good) == 1 and len(B.generations(root / "backups")) == 11                                                # 良い控えが残っている


def test_failure_keeps_the_last_one(root, monkeypatch):
    first = B.run_backup(root, now=NOW).path

    def boom(*a):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(B, "_copy_db", boom)
    with pytest.raises(B.BackupError, match="disk I/O"):
        B.run_backup(root, now=NOW + timedelta(days=1))
    assert [p.name for p in first.parent.iterdir()] == [first.name]
    monkeypatch.undo()
    use = namedtuple("U", "total used free")
    monkeypatch.setattr(B.shutil, "disk_usage", lambda p: use(1, 1, 10))
    with pytest.raises(B.BackupError, match="空きが足りない"):
        B.run_backup(root, now=NOW + timedelta(days=1))


def test_verify_finds_damage(root):
    p = B.run_backup(root, now=NOW).path
    assert "一致" in B.verify(p)[0]
    f = p / "data" / "history" / "stop_next_day" / "records.csv"
    f.write_bytes(f.read_bytes()[:-5])
    with pytest.raises(B.BackupError, match="違う"):
        B.verify(p)


def test_command_and_off(root, capsys):
    from stoppred.__main__ import main
    a = ["--root", str(root)]
    assert main(["backup", "--verify", *a]) == 1
    assert main(["backup", *a]) == 0 and main(["backup", "--verify", *a]) == 0 and main(["backup", "--list", *a]) == 0
    assert "控え 1 世代" in capsys.readouterr().out
    (root / "config" / "control.local.toml").write_text('[backup]\nenabled = false\nfolder = "別"\n', encoding="utf-8")
    assert main(["backup", "--daily", *a]) == 0 and not (root / "別").exists()


def test_backups_are_not_committed():
    from conftest import ROOT
    assert "/backups/" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()
