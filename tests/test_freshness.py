"""古い・無いデータを予想に書く（core/freshness.py）。"""
import json
import os
from datetime import datetime

import pandas as pd
import pytest
from openpyxl import load_workbook

from conftest import ROOT
from stoppred import api
from stoppred.core.freshness import HEAD, notes_of
from stoppred.gui import state as S
from synth import make_raw, settle

TARGET = "2026-12-08"            # 相場日は 12/07


def _run(raw, out):
    settle(raw)
    api.run_predict(TARGET, raw_dir=raw, out_root=out, root=ROOT, notify=False)
    d = out / TARGET / "stop_next_day"
    body = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    rows = [r[:2] for r in load_workbook(d / "predict.xlsx")["説明"].iter_rows(values_only=True)]
    return body, [b for a, b in rows if a == "データの注意"], d


@pytest.fixture
def raw(tmp_path):
    return make_raw(tmp_path / "raw" / TARGET)


def test_missing_input_is_written_in_prediction(raw, tmp_path):
    base, _, _ = _run(raw, tmp_path / "a")
    p = next(raw.glob("jindex_市場指数*.csv"))
    p.unlink()
    body, sheet, d = _run(raw, tmp_path / "b")
    want = "市場指数（33業種）（12/07 の分）が無い。使わずに予想した"
    assert want in notes_of(body["warnings"]) and want in sheet
    assert body["warnings"][0].startswith(HEAD)                       # 警告の先頭
    assert want in (d / "run.log").read_text(encoding="utf-8")
    line = S.data_notes_text(body)
    assert f"{len(notes_of(body['warnings']))} 件" in line and "\n" not in line and "12/07" not in line
    assert list(body) == list(base)                                   # predict.json の項目は増やさない
    assert (d / "_DONE").exists()


def test_old_content_date_is_written_and_picks_do_not_change(raw, tmp_path):
    p = next(raw.glob("jindex_市場指数*.csv"))
    df = pd.read_csv(p, dtype=str, encoding="utf-8-sig")
    df["データ時刻"] = "202612071700"
    df.to_csv(p, index=False, encoding="utf-8-sig")
    new, _, _ = _run(raw, tmp_path / "a")
    assert not [t for t in notes_of(new["warnings"]) if "市場指数" in t]
    df["データ時刻"] = "202612041700"
    df.to_csv(p, index=False, encoding="utf-8-sig")
    old, sheet, _ = _run(raw, tmp_path / "b")
    hit = [t for t in notes_of(old["warnings"]) if "市場指数" in t]
    assert len(hit) == 1 and "12/04" in hit[0] and "12/07" in hit[0] and hit[0] in sheet
    assert old["stop_high"] == new["stop_high"] and old["stop_low"] == new["stop_low"]
    assert old["data_quality"] == new["data_quality"]


def test_file_saved_before_trade_date_is_old(raw, tmp_path):
    p = raw / "jpx_自己株式立会外買付.csv"
    pd.DataFrame({"証券コード": ["1301"], "実施日": ["2026/12/04"], "銘柄名（コード）": ["極洋 株式（1301）"], "値段": ["2,198円"],
                  "買付数量": ["6,200,000株"], "約定数量": [""]}).to_csv(p, index=False, encoding="utf-8-sig")
    settle(raw)
    t = datetime(2026, 12, 4, 18, 0).timestamp()
    from stoppred.core.discover import discover
    from stoppred.features import build
    os.utime(p, (t, t))
    assert discover(raw, ROOT / "config" / "sources.toml", require_ready=False).get("buyback")
    fs = build(TARGET, raw, root=ROOT, save_history=False)
    hit = [x for x in notes_of(fs.warnings) if "自己株式立会外買付" in x]
    assert len(hit) == 1 and "保存した日が 12/04" in hit[0]


def test_detail_disclosure_is_not_noise_when_tdnet_has_trade_day(raw, tmp_path):
    for p in raw.glob("抽出roid君1号_jpxdetail_*.xlsx"):
        p.unlink()
    pd.DataFrame({"時刻": ["16:00"], "証券コード": ["1301"], "コード": ["13010"], "会社名": ["極洋"], "表題": ["お知らせ"]}
                 ).to_csv(raw / "tdnet_20261207.csv", index=False, encoding="utf-8-sig")
    body, _, _ = _run(raw, tmp_path / "a")
    assert not [t for t in notes_of(body["warnings"]) if "適時開示" in t]
    (raw / "tdnet_20261207.csv").rename(raw / "tdnet_20261204.csv")
    body, _, _ = _run(raw, tmp_path / "b")
    assert [t for t in notes_of(body["warnings"]) if "TDnet" in t and "12/04" in t]
