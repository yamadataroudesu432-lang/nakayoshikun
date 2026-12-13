"""読み込んだデータを SQLite にしまう（stoppred/core/store.py）。"""
import shutil
import sqlite3
from datetime import date

import pytest

from stoppred.core import store

from conftest import ROOT

T = date(2026, 12, 8)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("NAKAYOSHI_STORE", "1")
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    return root


def test_predict_saves_files_and_tables(world):
    from synth import make_raw
    from stoppred import api
    raw = make_raw(world / "data" / "raw" / "2026年12月8日", ready=True, with_result_quote=True)
    res = api.run_predict("2026-12-08", root=world)
    assert res.exit_code in (0, 4), res.context.error
    db = world / "data" / "store" / "nakayoshi.sqlite"
    assert db.exists()
    con = sqlite3.connect(db)
    names = {r[0] for r in con.execute("SELECT name FROM files WHERE date='2026-12-08'")}
    assert "jax_全銘柄_デイ.csv" in names and "_READY" not in names
    raw_size, z = con.execute("SELECT SUM(size), SUM(stored_size) FROM files").fetchone()
    assert z < raw_size                                     # 圧縮されている
    tbls = {r[0] for r in con.execute("SELECT tbl FROM loads WHERE date='2026-12-08'")}
    assert {"features", "quote_today", "limit_master"} <= tbls
    idx = {r[1] for r in con.execute("PRAGMA index_list('t_features')")}
    assert "t_features_date_code" in idx                     # 日付・銘柄で引ける
    f = store.load_table(world, "features", T)
    assert len(f) == len(res.context.prediction) or len(f) > 0
    one = store.load_table(world, "features", T, code=str(f["code"].iloc[0]))
    assert len(one) == 1
    # 2回目は同じファイルを入れ直さない・表は入れ替え（増えない）
    api.run_predict("2026-12-08", root=world)
    assert con.execute("SELECT COUNT(*) FROM t_features WHERE _date='2026-12-08'").fetchone()[0] == len(f)
    con.close()
    assert len(list(raw.iterdir())) > 0


def test_restore_when_folder_is_gone(world):
    from synth import make_raw
    from stoppred.core.datefmt import default_raw
    raw = make_raw(world / "data" / "raw" / "2026-12-08", ready=False)
    want = {p.name: p.read_bytes() for p in raw.iterdir()}
    assert store.save_files(world, T, list(raw.iterdir())) == len(want)
    shutil.rmtree(raw)
    back = default_raw(world, T)                            # フォルダが無ければデータベースから戻す
    assert back.is_dir() and {p.name: p.read_bytes() for p in back.iterdir()} == want


def test_import_existing_folders(world):
    from synth import make_raw
    make_raw(world / "data" / "raw" / "20261208", ready=True, with_result_quote=True)
    (world / "data" / "raw" / "2026-12-06").mkdir()             # 休場日（日曜）
    (world / "data" / "raw" / "2026-12-06" / "a.csv").write_text("x", encoding="utf-8")
    logs = []
    assert store.import_all(world, log=logs.append) == 2
    assert any("休場日" in x for x in logs) and any("表" in x for x in logs)
    assert "2026-12-08" in store.stored_dates(world)
    assert any("入力ファイル" in x for x in store.stats(world))


def test_disabled_by_config(world):
    from synth import make_raw
    from stoppred import api
    (world / "config" / "store.local.toml").write_text("[store]\nenabled = false\n", encoding="utf-8")
    make_raw(world / "data" / "raw" / "2026-12-08", ready=True, with_result_quote=True)
    api.run_predict("2026-12-08", root=world)
    assert not (world / "data" / "store" / "nakayoshi.sqlite").exists()


def test_prune_old_days_by_cleanup(world):
    """いらないデータの削除: store_keep_days より前の日だけ消して小さくし直す。既定 0 は消さない（KI-16）。"""
    from stoppred.cleanup import plan_cleanup, run_cleanup
    from stoppred.control import load_control
    import pandas as pd
    df = pd.DataFrame({"code": ["7000", "7001"], "v": [1, 2]})
    for d in (date(2026, 10, 1), date(2026, 10, 2), date(2026, 12, 8)):
        f = world / f"in_{d}.csv"
        f.write_bytes(b"a,b\n" * 20000 + str(d).encode())
        store.save_files(world, d, [f])
        store.save_tables(world, d, {"quote_today": df})
    cfg = load_control(world)["cleanup"]
    assert cfg["store_keep_days"] == 0
    assert not [i for i in plan_cleanup(world, cfg, today=date(2026, 12, 13)).items if i.kind == "store"]
    plan = plan_cleanup(world, dict(cfg, store_keep_days=30, raw_keep_days=0, temp_files=False, log_max_mb=0),
                        today=date(2026, 12, 13))
    items = [i for i in plan.items if i.kind == "store"]
    assert len(items) == 1 and "2 日分" in items[0].why
    assert store.stored_dates(world) == ["2026-10-01", "2026-10-02", "2026-12-08"]   # 一覧を出すだけでは消さない
    failed, lines = run_cleanup(world, plan)
    assert failed == 0 and any("2 日分を消し" in s for s in lines)
    assert store.stored_dates(world) == ["2026-12-08"]
    con = sqlite3.connect(store.db_path(world))
    assert {r[0] for r in con.execute('SELECT DISTINCT "_date" FROM t_quote_today')} == {"2026-12-08"}
    assert {r[0] for r in con.execute("SELECT DISTINCT date FROM loads")} == {"2026-12-08"}
    con.close()
    assert store.prune(world, date(2026, 11, 1)) == (0, 0)                             # もう無い → 何もしない
