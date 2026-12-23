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
from synth import settle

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
    settle(raw)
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
    settle(raw)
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
    settle(raw)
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


# ---------------------------------------------------------------------------
# 抽出ロイド君1号 取得一覧（2026-12-15 台帳）と照らし合わせて、日付・似た名前の取り違えを潰す
# ---------------------------------------------------------------------------
def test_wrong_day_tells_fetch_stamp_from_data_date():
    from datetime import date
    trade, target = date(2026, 12, 12), date(2026, 12, 15)          # 金曜の相場で月曜を予想
    late = datetime(2026, 12, 13, 10, 0).timestamp()
    # 出力ファイル名の <日時> は取得した日。土曜に取ったものは使ってよい（前はデータの日と見なして使わなかった）
    assert autosub.wrong_day("抽出roid君1号_jax_20261213_101500.xlsx", late, trade, target) == ""
    assert autosub.wrong_day("抽出roid君1号_jpxquote_分割01_20261213_101500.xlsx", late, trade, target) == ""
    # 相場日より前に取ったもの・予想日より後に取ったもの（答えが混ざる）は使わない
    assert "より前" in autosub.wrong_day("抽出roid君1号_jax_20261211_201500.xlsx", late, trade, target)
    assert "より後" in autosub.wrong_day("抽出roid君1号_jax_20261216_090000.xlsx", late, trade, target)
    # 原本の名前・シート名の日付はデータの日。相場日・予想日のどちらでもなければ使わない
    assert autosub.wrong_day("jax_JAX_株式相場表_2026-12-12.csv", late, trade, target) == ""
    assert "名前の日付 2026-12-11" in autosub.wrong_day("pts_Japannext_2026-12-11_FSA四本値_夜.csv", late, trade, target)
    assert "名前の日付" in autosub.wrong_day("JN20261210_FSA四本値_夜.csv", late, trade, target)
    # 取得日は合っていても、中のシートが別の日のデータなら使わない（2026-12-15 に取った ODX日報 は 12-14 の分）
    assert "シート名の日付 2026-12-11" in autosub.wrong_day(
        "抽出roid君1号_jax_20261213_101500.xlsx", late, trade, target, "JAX_株式相場表_2026-12-11")
    assert autosub.wrong_day("抽出roid君1号_jax_20261213_101500.xlsx", late, trade, target,
                             "JAX_株式相場表_2026-12-12") == ""
    assert autosub.wrong_day("抽出roid君1号_jpxquote_20261213_101500.xlsx", late, trade, target, "2026年") == ""


def test_night_named_file_is_not_used_as_day_limit_master(app):
    from stoppred.core.discover import load_sources
    sources, _ = load_sources(app / "config" / "sources.toml")
    specs = autosub.light_specs(app / "config", sources, autosub.DEFAULTS["skip"])
    head = [autosub.norm(x) for x in ["銘柄コード", "銘柄名", "銘柄名_英語", "信用区分", "売買単位",
                                       "基準値段", "値幅上限", "値幅下限", "セッション"]]
    lg, _sh, _sc, _m = autosub.classify("jax_JAX_銘柄一覧API_デイ.csv", {"": [head]}, specs)
    assert lg == "limit_master"                                    # 2026-12-15 に増えた JAX_銘柄一覧API の列で当たる
    lg, _sh, _sc, memo = autosub.classify("jax_JAX_銘柄一覧API_ナイト.csv", {"": [head]}, specs)
    assert lg is None and "limit_master_night" in memo             # ナイトをデイの値幅表に取り違えない


def test_tidied_copies_are_ignored(tmp_path):
    from stoppred.core.discover import discover
    raw = tmp_path / "raw"
    shutil.copytree(ROOT / "tests" / "fixtures" / "2026-12-07", raw)
    shutil.copy(raw / "jpx_売買停止情報.csv", raw / "jpx_売買停止情報_整形.csv")
    shutil.copy(raw / "jpx_新規上場銘柄一覧.csv", raw / "jpx_新規上場銘柄一覧_整形.csv")
    (raw / "jpx_新規上場銘柄一覧_整形.csv").write_text("x\n1\n", encoding="utf-8")
    inv = discover(raw, ROOT / "config" / "sources.toml", require_ready=False)
    assert [f.name for f in inv.get("halt")] == ["jpx_売買停止情報.csv"]          # 二重に足さない
    assert [f.name for f in inv.get("listing")] == ["jpx_新規上場銘柄一覧.csv"]   # 列名の違う方を取らない
    assert {f.name for f in inv.ignored} >= {"jpx_売買停止情報_整形.csv", "jpx_新規上場銘柄一覧_整形.csv"}
