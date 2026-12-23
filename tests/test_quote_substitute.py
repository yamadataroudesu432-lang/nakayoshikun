"""当日の4本値が無いとき、手元の別のデータ（途中までの JPX株価・JPX株価の日足・JPXクオート）で代わりを作る
（loaders/substitute.py build_quote、config/control.toml [substitute] quote_today）。"""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from conftest import ROOT
from stoppred import api
from stoppred.contracts import MissingInputError
from stoppred.core.calendar import Calendar
from stoppred.core.readiness import assess, load_info
from stoppred.gui import state as S
from synth import settle

NOW = datetime(2026, 12, 7, 17, 10, tzinfo=timezone.utc)      # 2026-12-08 02:10 JST
T = date(2026, 12, 8)
QUOTE = "抽出roid君1号_jpxquote_20261207_*.xlsx"


def _quote(raw: Path) -> pd.DataFrame:
    """synth が書いた相場日（12/07）の jpxquote（2分割）を1つの表に。"""
    return pd.concat([pd.read_excel(p, sheet_name="JPX株価_現在値", dtype={"コード": str})
                      for p in sorted(raw.glob(QUOTE))], ignore_index=True)


def _drop(raw: Path, glob: str) -> None:
    for p in raw.glob(glob):
        p.unlink()


def _predict(raw: Path, tmp_path: Path, **kw):
    return api.run_predict("2026-12-08", raw_dir=raw, out_root=tmp_path / "out", now=NOW,
                           history_dir=tmp_path / "hist", write=False, **kw)


def _write_json(raw: Path, q: pd.DataFrame, zxd: str = "2026/12/08") -> None:
    """抽出ロイド君の JPX株価_<コード>.json（相場日より後に取った形。日足 A_HISTDAYL に 12/04・12/07 の行）。"""
    for r in q.itertuples(index=False):
        hist = "\n".join([
            f"2026/12/08,{r.現在値},{r.現在値},{r.現在値},{r.現在値},500,,0,0,0,0",
            f"2026/12/07,{r.始値},{r.高値},{r.安値},{r.現在値},{r.売買高},,0,0,0,0",
            f"2026/12/04,{r.前日終値},{r.前日終値},{r.前日終値},{r.前日終値},100,,0,0,0,0"])
        rec = {"TTCODE2": r.コード, "FLLN": r.銘柄名, "LISS_CNV": r.市場区分, "JSEC_CNV": r.業種,
               "ZXD": zxd, "DPP": "-", "PRP": "-", "A_HISTDAYL": hist}
        (raw / f"JPX株価_{r.コード}.json").write_text(
            json.dumps({"section1": {"data": {f"{r.コード}/T": rec}}}, ensure_ascii=False), encoding="utf-8")
    settle(raw)


def _write_jquote(raw: Path, q: pd.DataFrame, *, time: str = "15:30", day: str = "2026/12/07",
                  name: str = "抽出roid君1号_jquote_20261207_160000.xlsx") -> None:
    df = pd.DataFrame({"証券コード": q["コード"], "銘柄名": q["銘柄名"], "市場区分": q["市場区分"],
                       "33業種": q["業種"], "日付": day, "時刻": time,
                       "現在値": q["現在値"], "前日比": q["前日比"]})
    with pd.ExcelWriter(raw / name) as w:
        df.to_excel(w, sheet_name="JPXクオート", index=False)
    settle(raw)


def _item(res) -> dict:
    return next(i for i in res.payload["data_quality"]["items"] if i["logical"] == "quote_today")


def test_daybars_give_full_ohlc_without_allow_missing(synth_raw, tmp_path):
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    _write_json(synth_raw, q)
    tables = {}
    from stoppred.features import build
    build("2026-12-08", synth_raw, history_dir=tmp_path / "hist", tables_out=tables, save_history=False)
    got = tables["quote_today"].set_index("code")
    want = q.set_index("コード")
    assert len(got) == len(want)
    for a, b in (("high", "高値"), ("low", "安値"), ("close", "現在値"), ("prev_close", "前日終値")):
        assert (got[a] - want.loc[got.index, b].astype(float)).abs().max() < 1e-6, a
    assert got.loc["7001", "value"] == pytest.approx(2190 * 1000)        # 売買高×終値

    res = _predict(synth_raw, tmp_path)
    assert res.context.error is None and (res.payload["stop_high"] or res.payload["stop_low"])
    it = _item(res)
    assert it["status"] == "substituted" and "JPX株価の日足" in it["how"] and it["keep"] == 1.0
    assert any("当日の4本値が無いので代わりに作った" in w for w in res.payload["warnings"])


def test_jquote_after_close_gives_close_and_prev(synth_raw, tmp_path):
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    _write_jquote(synth_raw, q)
    res = _predict(synth_raw, tmp_path)
    assert res.context.error is None                             # 4 は候補が n 未満（合成データ）なだけ
    it = _item(res)
    keep = load_info(ROOT)["quote_today"]["keep_jquote"]
    assert "JPXクオート" in it["how"] and it["keep"] == pytest.approx(keep)
    dq = res.payload["data_quality"]
    assert dq["level"] <= 3 and dq["confidence"] <= keep + 1e-9          # 代用した分だけ信用度が下がる


def test_jquote_taken_during_the_session_is_not_used(synth_raw, tmp_path):
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    _write_jquote(synth_raw, q, time="14:31")
    res = _predict(synth_raw, tmp_path)
    assert res.context.error                                      # 場中の値は終値にしない（代わりが無いので止まる）
    assert "場中" in res.context.error["message"] and "代わりの4本値も作れない" in res.context.error["message"]


def test_partial_jpxquote_is_filled_by_jquote(synth_raw, tmp_path):
    q = _quote(synth_raw)
    second = sorted(synth_raw.glob(QUOTE))[1]
    n_first = len(q) - len(pd.read_excel(second, sheet_name="JPX株価_現在値"))
    second.unlink()                                               # jpxquote の後半が届かなかった（行数不足で止まる日）
    _write_jquote(synth_raw, q)
    res = _predict(synth_raw, tmp_path)
    assert res.context.error is None                             # 4 は候補が n 未満（合成データ）なだけ
    it = _item(res)
    assert f"途中までの JPX株価（4本値そのもの） {n_first:,} 銘柄" in it["how"]
    assert f"足りない {len(q) - n_first:,} 銘柄は JPXクオート" in it["how"]
    keep = load_info(ROOT)["quote_today"]["keep_jquote"]
    assert keep < it["keep"] < 1.0                                # 使った銘柄数で重み付け


def test_setting_off_keeps_old_behaviour(synth_raw, tmp_path, monkeypatch):
    import stoppred.loaders.substitute as sub
    monkeypatch.setattr(sub, "enabled", lambda root: False)
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    _write_json(synth_raw, q)
    res = _predict(synth_raw, tmp_path)
    assert res.context.error                                       # 前と同じく止まる
    res = _predict(synth_raw, tmp_path, allow_missing=True)        # --allow-missing なら JAX・PTS から（前と同じ）
    assert "JAX 全銘柄_ナイト・PTS" in _item(res)["how"]


def test_original_error_is_kept_when_nothing_can_substitute(synth_raw, tmp_path):
    from stoppred.core.discover import discover
    from stoppred.loaders import load_all
    _drop(synth_raw, "抽出roid君1号_jpxquote_*.xlsx")
    inv = discover(synth_raw, ROOT / "config" / "sources.toml", require_ready=False)
    with pytest.raises(MissingInputError) as e:                    # 前と同じ例外（終了コード）で止まる
        load_all(inv, T)
    assert "必須ファイルがありません: quote_today" in str(e.value) and "代わりの4本値も作れない" in str(e.value)


def test_readiness_shows_jquote_substitute(synth_raw):
    q = _quote(synth_raw)
    _drop(synth_raw, "抽出roid君1号_jpxquote_*.xlsx")              # 答え合わせ用（12/08）も無い＝ファイルの有無で分かる日
    _write_jquote(synth_raw, q)
    r = assess(synth_raw, T, ROOT, cal=Calendar.load(ROOT / "config" / "holidays.csv"))
    row = next(x for x in r.rows if x.logical == "quote_today")
    assert row.status == "substitute" and "JPXクオート" in row.note and row.mark == "⚠"
    assert r.can_predict and r.level <= 3


def test_level_view_carries_how(synth_raw, tmp_path):
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    _write_jquote(synth_raw, q)
    res = _predict(synth_raw, tmp_path)
    r = assess(synth_raw, T, ROOT, cal=Calendar.load(ROOT / "config" / "holidays.csv"))
    v = S.level_view(r, res.payload, 2e9, 0)
    assert "JPXクオート" in v["how"]["quote_today"] and "信用度の掛け率" in v["how"]["quote_today"]
