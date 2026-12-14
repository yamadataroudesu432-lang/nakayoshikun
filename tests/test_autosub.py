"""取り込んだファイルの中身を自動で調べて、足りないデータの代わりに使う（core/autosub.py・loaders/__init__.py _auto）。
何を何で代用したかの記録（out/substitute/代用の記録.csv・out/<日付>/substitutes.json・run.log）と、
代用したデータで新しく出せた予想タイプ・新しいタイプの候補（ptypes/runner.py）。"""
from __future__ import annotations

import csv
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from stoppred import api
from stoppred.core import autosub

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 7, 17, 10, tzinfo=timezone.utc)
NIGHT = "pts_Japannext_20261208_FSA四本値_夜.csv"
DAY = "pts_Japannext_20261207_FSA四本値_昼.csv"


@pytest.fixture
def app(tmp_path):
    """config などを写した作業用フォルダ（設定を変えても本物に触らない）。"""
    r = tmp_path / "app"
    r.mkdir()
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, r / d)
    for p in (r / "config").glob("*.local.toml"):
        p.unlink()
    return r


@pytest.fixture
def raw(app):
    from synth import make_raw
    return make_raw(app / "data" / "raw" / "2026-12-08", with_result_quote=True)


def _predict(app: Path, raw: Path, **kw):
    return api.run_predict("2026-12-08", raw_dir=raw, root=app, now=NOW,
                           history_dir=app / "hist", **kw)


def _record(app: Path) -> list[dict[str, str]]:
    p = app / "out" / "substitute" / autosub.RECORD_FILE
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_renamed_files_are_found_by_content_and_recorded(app, raw):
    (raw / NIGHT).rename(raw / "夜間の値段_コピー.csv")
    (raw / DAY).rename(raw / "PTS_昼の分.csv")
    (raw / "jax_空売り規制トリガー抵触_ナイト.csv").rename(raw / "空売りトリガー_ナイト分.csv")
    (raw / "jindex_市場指数.csv").rename(raw / "指数まとめ.csv")
    res = _predict(app, raw)
    assert res.context.error is None                       # 必須の PTS が名前では無くても止まらない
    subs = {x["logical"]: x for x in res.context.meta["substitutes"]}
    assert subs["pts_night"]["source_file"] == "夜間の値段_コピー.csv"
    assert subs["pts_day"]["source_file"] == "PTS_昼の分.csv"
    assert subs["short_sale_jax_night"]["source_file"] == "空売りトリガー_ナイト分.csv"
    assert subs["sector_index"]["source_file"] == "指数まとめ.csv"
    assert all(x["auto"] and x["keep"] == 0.9 and x["rows"] > 0 for x in subs.values())
    # data_quality にも元ファイル・件数・掛け率
    it = {i["logical"]: i for i in res.payload["data_quality"]["items"]}
    assert it["pts_night"]["status"] == "substituted" and it["pts_night"]["source_file"] == "夜間の値段_コピー.csv"
    assert it["pts_night"]["keep"] == 0.9
    # 記録（ずっと足していく CSV と、その日の JSON）
    rec = {r["項目"]: r for r in _record(app)}
    assert set(rec) == {"pts_night", "pts_day", "short_sale_jax_night", "sector_index"}
    assert rec["pts_night"]["元ファイル"] == "夜間の値段_コピー.csv"
    assert rec["pts_night"]["種類"] == "自動で見つけたファイル"
    assert rec["pts_night"]["信用度の掛け率"] == "0.90" and int(rec["pts_night"]["銘柄数（件数）"]) > 3000
    day = json.loads((app / "out" / "2026-12-08" / autosub.DAY_FILE).read_text(encoding="utf-8"))
    assert {x["logical"] for x in day["inputs"]} == set(rec)
    log = (app / "out" / "2026-12-08" / "stop_next_day" / "run.log").read_text(encoding="utf-8")
    assert "代用 pts_night: ファイルなし → 中身を調べて見つけた 夜間の値段_コピー.csv" in log
    # 見出しの見た結果は入力フォルダに残る（次は読まない）
    cache = json.loads((raw / autosub.CACHE).read_text(encoding="utf-8"))
    assert "夜間の値段_コピー.csv" in cache["files"]


def test_same_layout_without_name_hint_is_not_guessed(app, raw):
    (raw / DAY).rename(raw / "PTS_いろいろ.csv")           # 昼か夜か名前で分からない
    res = _predict(app, raw)
    assert res.context.error and res.context.error["logical"] == "pts_day"
    assert not (app / "out" / "substitute" / autosub.RECORD_FILE).exists()


def test_nothing_missing_reads_nothing(app, raw, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("そろっている日は中身を見ない")
    monkeypatch.setattr(autosub, "peek_file", boom)
    res = _predict(app, raw)
    assert res.context.error is None
    assert not (raw / autosub.CACHE).exists()
    day = json.loads((app / "out" / "2026-12-08" / autosub.DAY_FILE).read_text(encoding="utf-8"))
    assert day["inputs"] == []


def test_switch_off_in_settings(app, raw):
    from stoppred.control import load_control, save_control
    save_control(app, {"substitute": {"auto_files": False}})
    assert load_control(app)["substitute"]["auto_files"] is False
    assert load_control(app)["substitute"]["quote_today"] is True          # ほかの項目は残る
    (raw / NIGHT).rename(raw / "夜間の値段_コピー.csv")
    res = _predict(app, raw)
    assert res.context.error and res.context.error["logical"] == "pts_night"


def test_file_that_looks_right_but_fails_checks_is_not_used(app, raw):
    (raw / "jindex_市場指数.csv").unlink()
    # 見出しは市場指数だが、値が数字でない
    (raw / "指数まとめ.csv").write_text("指数名,現在値,前日比\n" + "".join(f"業種{i},x,y\n" for i in range(5)),
                                         encoding="utf-8")
    res = _predict(app, raw)
    assert res.context.error is None
    assert not any(x["logical"] == "sector_index" for x in res.context.meta["substitutes"])
    assert "sector_index" in res.payload["data_quality"]["dropped"] + [
        i["logical"] for i in res.payload["data_quality"]["items"]]


def test_scan_uses_cache_for_unchanged_files(tmp_path, monkeypatch):
    p = tmp_path / "a.csv"
    p.write_text("コード,終値,売買代金\n1301,100,5\n", encoding="utf-8")
    first = autosub.scan(tmp_path, [p])
    assert first["a.csv"][""][0] == ["コード", "終値", "売買代金"]
    monkeypatch.setattr(autosub, "peek_file", lambda *a, **k: (_ for _ in ()).throw(AssertionError("読み直した")))
    assert autosub.scan(tmp_path, [p]) == first
    big = tmp_path / "big.csv"
    big.write_bytes(b"x" * 2048)
    assert "big.csv" not in autosub.scan(tmp_path, [big], max_mb=0.001)   # 大きすぎるものは見ない


def test_xlsx_sheet_is_found(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "表紙"
    ws = wb.create_sheet("一覧")
    ws.append(["", ""])
    ws.append(["銘柄コード", "銘柄名", "空売り規制", "抵触日時"])
    wb.save(tmp_path / "x.xlsx")
    sheets = autosub.peek_file(tmp_path / "x.xlsx")
    assert sheets["一覧"][0] == ["銘柄コード", "銘柄名", "空売り規制", "抵触日時"]
    assert autosub.content_hit(sheets, ["*空売り*"]) == "空売り規制"


def test_types_get_new_data_through_substitutes(app, raw):
    from stoppred.ptypes.runner import run_types
    (raw / "jindex_市場指数.csv").rename(raw / "指数まとめ.csv")
    (raw / "order_x.txt").write_text("時刻,コード,買い気配,売り気配\n09:00,1301,100,101\n", encoding="utf-8")
    assert _predict(app, raw).context.error is None
    res = run_types("2026-12-08", root=app)
    st = {r["id"]: r for r in res.rows}
    assert st["12"]["status"] == "ok" and "代用したデータで出せた" in st["12"]["note"]
    assert any(n.startswith("新しい予想タイプの候補 G1") for n in res.notes)
    rec = _record(app)
    kinds = {(r["種類"], r["項目"]) for r in rec}
    assert ("予想タイプ（代用で出せた）", "12") in kinds and ("新しい予想タイプの候補", "G1") in kinds
    n = len(rec)
    run_types("2026-12-08", root=app)                       # 同じ日の同じ中身は2回目は足さない
    assert len(_record(app)) == n
    day = json.loads((app / "out" / "2026-12-08" / autosub.DAY_FILE).read_text(encoding="utf-8"))
    assert day["inputs"] and day["types"]                    # 入力の代用は消えずに残る


def test_types_switch_off(app, raw):
    from stoppred.control import save_control
    from stoppred.ptypes.runner import run_types
    save_control(app, {"substitute": {"auto_types": False}})
    (raw / "order_x.txt").write_text("時刻,コード,買い気配,売り気配\n09:00,1301,100,101\n", encoding="utf-8")
    assert _predict(app, raw).context.error is None
    res = run_types("2026-12-08", root=app)
    assert not any("候補" in n for n in res.notes)


def test_file_of_another_day_is_not_used(app, raw):
    import os
    (raw / NIGHT).rename(raw / "夜間の値段_20261201.csv")         # 名前の日付が違う
    res = _predict(app, raw)
    assert res.context.error and res.context.error["logical"] == "pts_night"
    p = raw / "夜間の値段_20261201.csv"
    p.rename(raw / "夜間の値段_コピー.csv")
    old = datetime(2026, 12, 1, 12, 0).timestamp()                  # 相場日（12/07）より前に作られた
    os.utime(raw / "夜間の値段_コピー.csv", (old, old))
    res = _predict(app, raw)
    assert res.context.error and res.context.error["logical"] == "pts_night"
    assert any("より前に作られたファイル" in w for w in res.context.warnings) or res.context.error


def test_readiness_counts_found_file_so_auto_predict_starts(app, raw):
    from stoppred.core.calendar import Calendar
    from stoppred.core.readiness import assess
    from datetime import date
    (raw / NIGHT).rename(raw / "夜間の値段_コピー.csv")
    cal = Calendar.load(app / "config" / "holidays.csv")
    r = assess(raw, date(2026, 12, 8), app, cal=cal)
    row = next(x for x in r.rows if x.logical == "pts_night")
    assert row.status == "substitute" and "夜間の値段_コピー.csv" in row.note
    assert r.can_predict                                       # 自動読み込み（watch）も予想に進める
    from stoppred.control import save_control
    save_control(app, {"substitute": {"auto_files": False}})
    r = assess(raw, date(2026, 12, 8), app, cal=cal)
    assert next(x for x in r.rows if x.logical == "pts_night").status == "missing" and not r.can_predict
