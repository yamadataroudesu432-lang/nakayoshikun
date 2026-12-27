"""肥しの受け渡しファイルから、足りない過去の日足を補う（stoppred/handoff.py、N-05）。架空の値だけ。"""
import shutil
import sqlite3
from contextlib import closing
from datetime import date

import pandas as pd
import pytest

from conftest import ROOT
from stoppred import handoff as H
from stoppred.core.calendar import Calendar
from stoppred.ptypes import bars as B
from stoppred.ptypes import runner as R

DAY = date(2026, 12, 8)
CODES = [str(c) for c in range(1300, 1620)]


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "app"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, r / d, ignore=shutil.ignore_patterns("*.local.toml"))
    return r


def days(root, n=30, end="2026-12-08"):
    cal = Calendar.load(root / "config" / "holidays.csv")
    return [cal.add_business_days(end, -i).isoformat() for i in range(n)][::-1]


def make(path, dates, *, version="1.0", app_id=H.APPLICATION_ID, close=500.0, partial=()):
    """tamete 0.9.27 の docs/HANDOFF_FORMAT.md と同じ表・列。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as con, con:
        con.execute(f"PRAGMA application_id = {app_id}")
        con.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
            CREATE TABLE sources (source_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
                price_basis TEXT NOT NULL, adj_basis TEXT NOT NULL);
            CREATE TABLE daily_prices (trade_date TEXT NOT NULL, code TEXT NOT NULL, open REAL, high REAL, low REAL,
                close REAL NOT NULL, volume INTEGER, adj_close REAL, source_id INTEGER NOT NULL, fetched_at TEXT,
                PRIMARY KEY (trade_date, code)) WITHOUT ROWID;
            CREATE TABLE coverage (dataset TEXT NOT NULL, date TEXT NOT NULL, strategy TEXT NOT NULL,
                row_count INTEGER NOT NULL, expected_count INTEGER, status TEXT NOT NULL, note TEXT,
                PRIMARY KEY (dataset, date, strategy)) WITHOUT ROWID;""")
        con.executemany("INSERT INTO meta VALUES (?,?)", [("format", "tamete-handoff"), ("format_version", version),
                        ("exported_at", "2026-12-07T22:00:00"), ("data_last_date", dates[-1])])
        con.execute("INSERT INTO sources VALUES (1, 'jquants', 'J-Quants', 'raw', 'split')")
        for d in dates:
            con.executemany("INSERT INTO daily_prices VALUES (?,?,?,?,?,?,?,?,1,NULL)",
                            [(d, c, close, close, close, close, 1000, close / 2) for c in CODES])
            con.execute("INSERT INTO coverage VALUES ('daily_prices', ?, '', ?, ?, ?, NULL)",
                        (d, len(CODES), len(CODES), "partial" if d in partial else "complete"))
    return path


def rows(con):
    return con.execute("SELECT date, src, COUNT(*), MIN(close) FROM bars GROUP BY date, src ORDER BY date").fetchall()


def fill(root, p, target=DAY, today=DAY):
    with closing(R.connect(root)) as con, con:
        return H.fill_bars(con, p, target, today=today), rows(con)


def test_fills_only_days_before_the_target(root, tmp_path):
    ds = days(root)                                            # 最後は予想する日そのもの
    p = make(tmp_path / H.NAME, ds, partial=(ds[3],))
    before = p.read_bytes()
    note, got = fill(root, p)
    assert [r[0] for r in got] == [d for d in ds[:-1] if d != ds[3]]        # 当日・途中の値がある日は入らない
    assert {r[1] for r in got} == {"tamete:jquants"} and "28 日分" in note
    assert p.read_bytes() == before and [x.name for x in p.parent.glob("*.sqlite*")] == [H.NAME]
    assert fill(root, p)[0] == ""                                          # 二度目は何もしない


def test_target_in_the_future_does_not_take_today(root, tmp_path):
    ds = days(root)
    note, got = fill(root, make(tmp_path / H.NAME, ds), target=date(2026, 12, 9), today=DAY)
    assert got[-1][0] == ds[-2]


def test_own_days_are_kept_and_real_values_win_later(root, tmp_path):
    ds = days(root)
    with closing(R.connect(root)) as con, con:
        B.ensure(con)
        con.executemany("INSERT INTO bars VALUES (?,?,1,1,1,100,1,1,'quote_today')", [(c, ds[5]) for c in CODES])
        con.execute("INSERT INTO bars VALUES ('1300',?,1,1,1,100,1,1,'json')", (ds[6],))
    fill(root, make(tmp_path / H.NAME, ds))
    with closing(R.connect(root)) as con, con:
        assert con.execute("SELECT DISTINCT src FROM bars WHERE date=?", (ds[5],)).fetchall() == [("quote_today",)]
        assert con.execute("SELECT close, src FROM bars WHERE date=? AND code='1300'", (ds[6],)).fetchone() == (100, "json")
        assert B.day_count(con) == 29 and B.day_count(con, own=True) == 1
        # あとから本物が入る（JPX株価 JSON・答え合わせ）
        h = pd.DataFrame({"date": pd.to_datetime([ds[7]]), "open": 1.0, "high": 1.0, "low": 1.0, "close": 777.0, "volume": 5.0})
        B.add_history(con, "1300", h)
        B.add_frame(con, pd.DataFrame({"code": ["1301"], "trade_date": [ds[7]], "open": 1, "high": 1, "low": 1, "close": 888}))
        got = dict(con.execute("SELECT code, src || close FROM bars WHERE date=? AND code IN ('1300','1301')", (ds[7],)))
        assert got == {"1300": "json777.0", "1301": "labels888.0"}
        B.add_history(con, "1301", h)                          # 本物どうしは、今までどおり先に入った方
        assert con.execute("SELECT close FROM bars WHERE date=? AND code='1301'", (ds[7],)).fetchone()[0] == 888


@pytest.mark.parametrize("bad", ["version", "app", "text", "table", "minor"])
def test_unusable_files(root, tmp_path, bad):
    p = tmp_path / H.NAME
    if bad == "text":
        p.write_text("こわれた" * 1000, encoding="utf-8")
    else:
        make(p, days(root)[:3], version={"version": "2.0", "minor": "1.7"}.get(bad, "1.0"), app_id=1 if bad == "app" else H.APPLICATION_ID)
    if bad == "table":
        with closing(sqlite3.connect(p)) as con, con:
            con.execute("DROP TABLE coverage")
    if bad == "minor":                                         # 小数部が上がっただけなら使う
        return assert_ok(fill(root, p))
    with pytest.raises(H.HandoffError):
        fill(root, p)


def assert_ok(got):
    assert "3 日分" in got[0]


def test_types_run_the_same_when_off_missing_or_broken(root, monkeypatch):
    from synth import make_raw
    make_raw(root / "data" / "raw" / "2026-12-08", with_result_quote=True)
    f = root / "h" / H.NAME
    make(f, days(root, 40))

    def run(link):
        shutil.rmtree(root / "data" / "store", ignore_errors=True)
        (root / "config" / "control.local.toml").write_text(link, encoding="utf-8")
        r = R.run_types("2026-12-08", root=root, only=["1", "14", "15"])
        return {x["id"]: (x["status"], [p["code"] for p in x["picks"]]) for x in r.rows}, " ".join(r.notes)
    base, notes = run("")
    assert "肥し" not in notes and base["15"][0] != "ok"        # 既定はオフ
    on = '[link]\nhandoff = true\nhandoff_file = "h/tamete_handoff.sqlite"\n'
    got, notes = run(on)
    assert "肥しから補った" in notes and got["1"] == base["1"]    # いつもの予想は同じ。日足の足りない型が流せるようになる
    assert got["14"][0] == got["15"][0] == "ok"
    f.write_bytes(b"broken")
    got, notes = run(on)
    assert got == base and "使わない" in notes
    f.unlink()
    got, notes = run(on)
    assert got == base and "無い" in notes


def test_command(root, tmp_path, monkeypatch, capsys):
    from stoppred.__main__ import main
    base = tmp_path / "T_N_E"
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(base))
    base.mkdir()
    assert main(["handoff", "--root", str(root)]) == 1
    make(base / H.FOLDER / H.NAME, days(root)[:3])
    assert main(["handoff", "--root", str(root)]) == 0
    assert "形式 1.0" in capsys.readouterr().out
