"""フォルダ名・ファイル名の日付をどの書き方でも読む（stoppred/core/datefmt.py）。"""
from datetime import date

import pytest

from stoppred.core.datefmt import find_date, parse_folder, raw_dir_for, scan_date_dirs

REF = date(2026, 12, 12)


@pytest.mark.parametrize("name,want", [
    ("2026-01-01", date(2026, 1, 1)),
    ("2026/02/02", date(2026, 2, 2)),
    ("2026_02_02", date(2026, 2, 2)),
    ("2026＿02＿02", date(2026, 2, 2)),
    ("２０２６＿０２＿０２", date(2026, 2, 2)),
    ("20260202", date(2026, 2, 2)),
    ("202622", date(2026, 2, 2)),
    ("2026112", date(2026, 11, 2)),          # 2026-01-12 と 2026-11-02 → 今日（12/12）に近い方
    ("2026.02.02", date(2026, 2, 2)),
    ("2026 2 2", date(2026, 2, 2)),
    ("2026-2-2", date(2026, 2, 2)),
    ("2026年2月2日", date(2026, 2, 2)),
    ("２０２６年2月2日", date(2026, 2, 2)),
    ("２０２６/２/8", date(2026, 2, 8)),
    ("令和8年2月2日", date(2026, 2, 2)),
    ("R8.2.2", date(2026, 2, 2)),
    ("12月12日", date(2026, 12, 12)),
    ("１２月１２日", date(2026, 12, 12)),
    ("1月5日", date(2027, 1, 5)),            # 年なし → 今日にいちばん近い年
    ("1212", date(2026, 12, 12)),
    ("2026-02-02(月)", date(2026, 2, 2)),
    ("2026年2月2日 月曜日", date(2026, 2, 2)),
    ("2026_02_02（土）予想分", date(2026, 2, 2)),
    ("2026-12-07_予想", date(2026, 12, 7)),
])
def test_parse_folder_names(name, want):
    assert parse_folder(name, ref=REF) == want


@pytest.mark.parametrize("rel,want", [
    ("2026/02/02", date(2026, 2, 2)),
    ("2026/0202", date(2026, 2, 2)),
    ("202602/02", date(2026, 2, 2)),
    ("2026年/2月/2日", date(2026, 2, 2)),
    ("2026/12月12日", date(2026, 12, 12)),
])
def test_parse_nested_folders(rel, want):
    assert parse_folder(rel, ref=REF) == want


@pytest.mark.parametrize("name", ["raw", "2026", "2026/12", "2026-13-01", "backup", "JPX株価_1301__211212_dc5f311e.json",
                                  "jax_JAX_全銘柄_デイ__193521_f527f57f.csv", "jpx_日報_株式相場表.csv"])
def test_not_a_date(name):
    assert parse_folder(name, ref=REF) is None


def test_file_names_keep_their_dates():
    assert find_date("pts_Japannext_2026-12-04_FSA四本値_夜.csv") == date(2026, 12, 4)
    assert find_date("抽出roid君1号_jpxdetail_20261207_124518.xlsx") == date(2026, 12, 7)
    assert find_date("tdnet_2026年12月7日_開示.csv") == date(2026, 12, 7)


def test_scan_and_pick(tmp_path):
    for rel in ("2026_12_07", "2026/12/08", "2026年/12月/9日", "12月10日", "notes", "_old/2026-12-01", "2026-12-11"):
        (tmp_path / rel).mkdir(parents=True)
    found = scan_date_dirs(tmp_path, ref=REF)
    assert sorted(found) == [date(2026, 12, d) for d in (7, 8, 9, 10, 11)]
    assert raw_dir_for(tmp_path, date(2026, 12, 8)) == tmp_path / "2026" / "12" / "08"
    # 同じ日付が2つ: ファイルがある方 → collect が集め終わった方
    (tmp_path / "20261207").mkdir()
    (tmp_path / "20261207" / "a.csv").write_text("x")
    (tmp_path / "2026_12_07" / "_READY").touch()             # 前の版の合図は数えない
    assert raw_dir_for(tmp_path, date(2026, 12, 7)) == tmp_path / "20261207"
    for n in ("a.csv", "b.csv"):
        (tmp_path / "2026_12_07" / n).write_text("x")
    (tmp_path / "2026_12_07" / "collect.json").write_text('{"state": "collecting"}')
    (tmp_path / "20261207" / "collect.json").write_text('{"state": "done"}')
    assert raw_dir_for(tmp_path, date(2026, 12, 7)) == tmp_path / "20261207"
    # 無い日は 2026-12-20 の形（作らない）
    assert raw_dir_for(tmp_path, date(2026, 12, 20)) == tmp_path / "2026-12-20"
