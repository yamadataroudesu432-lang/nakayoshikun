"""抽出ロイド君が TradingView でまとめて取った当日の4本値（tvquote_日本株_<相場日>.csv）を読む。

TradingView に無い数十銘柄だけが JPX株価_<コード>.json で一緒に届く（抽出ロイド君 core/tvquote.py）。"""
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from stoppred.core.discover import discover
from stoppred.extract_plan import quote_count
from stoppred.loaders import load_all
from stoppred.strategies.long_term import history

HEAD = ["証券コード", "銘柄名", "市場区分", "業種", "日付", "現在値", "現在値時刻", "始値", "高値", "安値", "前日終値", "前日比",
        "前日比率", "売買高", "売買代金", "時価総額", "取得元"]
D, T = date(2026, 12, 9), date(2026, 12, 10)
CODES = [str(c) for c in range(2000, 5200)]


def _tv(raw: Path, day: date = D, close=104, prev=100):
    rows = [[c, f"会社{c}", "プライム", "化学", f"{day:%Y/%m/%d}", close, "15:30", 101, 106, 99.5, prev, close - prev, 4, 1000, 103167,
             5 * 10**9, "TradingView"] for c in CODES]
    p = raw / f"tvquote_日本株_{day:%Y%m%d}.csv"
    pd.DataFrame(rows, columns=HEAD).to_csv(p, index=False, encoding="utf-8-sig")
    return p


def _json(raw: Path, code: str, day: date = D, close="55", prev="50", suffix=""):
    rec = {"TTCODE2": code, "FLLN": f"JPX{code}", "LISS_CNV": "グロース", "JSEC_CNV": "サービス業", "ZXD": f"{day:%Y/%m/%d}",
           "DPP": close, "DOP": "51", "DHP": "56", "DLP": "49", "PRP": prev, "DYWP": "+5", "DV": "1,000", "DJ": "53,000"}
    (raw / f"JPX株価_{code}{suffix}.json").write_text(
        json.dumps({"section1": {"data": {f"{code}/T": rec}}}, ensure_ascii=False), encoding="utf-8")


def _load(raw):
    inv = discover(raw, require_ready=False)
    return load_all(inv, T, only=["quote_today"])[0]


def test_tradingview_and_json_are_read_together(tmp_path):
    _tv(tmp_path)
    for c in ("9001", "9002", CODES[0]):                     # CODES[0] は両方にある（JPX を使う）
        _json(tmp_path, c)
    inv = discover(tmp_path, require_ready=False)
    assert len(inv.files["quote_today"]) == 4 and not inv.unmatched
    q = _load(tmp_path)["quote_today"].set_index("code")
    assert len(q) == len(CODES) + 2 and q.index.is_unique
    assert tuple(q.loc[CODES[5], ["prev_close", "open", "high", "low", "close", "volume", "value"]]) == \
        (100, 101, 106, 99.5, 104, 1000, 103167)
    assert q.loc["9001", "close"] == 55 and q.loc[CODES[0], "close"] == 55
    assert set(q["trade_date"]) == {pd.Timestamp(D)}


def test_tradingview_alone_is_enough(tmp_path):
    """JPX に断られた日は、TradingView の表だけが届く。"""
    _tv(tmp_path)
    assert len(_load(tmp_path)["quote_today"]) == len(CODES)


def test_answer_day_is_not_mixed_into_the_input(tmp_path):
    """答え合わせで当日の分が足されたフォルダ。相場日の分だけを予想に使い、当日の分は答えに回す。"""
    _tv(tmp_path)
    _json(tmp_path, "9001")
    _tv(tmp_path, day=T, close=110, prev=104)
    _json(tmp_path, "9001", day=T, close="60", prev="55", suffix="__judge")
    b = _load(tmp_path)
    assert set(b["quote_today"]["close"]) == {104, 55} and len(b["quote_today"]) == len(CODES) + 1
    lab = b["labels"].set_index("code")
    assert lab.loc[CODES[0], "close"] == 110 and lab.loc["9001", "close"] == 60


def test_few_json_is_not_reported_as_missing_when_tradingview_is_there():
    assert quote_count(["JPX株価_1301.json"]) == 1
    assert quote_count(["JPX株価_1301.json", "tvquote_日本株_20261209.csv"]) is None


@pytest.fixture
def week(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "FULL_JSON", 3)
    full, today = tmp_path / "2026-12-07", tmp_path / "2026-12-10"
    for d in (full, today, tmp_path / "2026-12-08"):
        d.mkdir()
    for c in ("9001", "9002", "9003"):
        _json(full, c, day=date(2026, 12, 4))
    _json(today, "9001")
    _tv(today)
    return SimpleNamespace(full=full, today=today)


def test_long_term_uses_the_last_full_day(week):
    """週に1回の全銘柄の日足・投資指標を、一部だけの日も使う（数十銘柄だけで長期の予想を作らない）。"""
    assert history.is_partial(week.today) and not history.is_partial(week.full)
    assert history.full_json_dir(week.today) == week.full
    assert history.full_json_dir(week.full) == week.full
    for p in week.full.iterdir():
        p.unlink()
    assert history.full_json_dir(week.today) is None


def test_types_use_the_latest_stored_metrics_on_a_tradingview_day(tmp_path):
    """PER・PBR・日足の指標は週に1回だけ届く。無い日は、貯めた直近の分を使う（古すぎる分は使わない）。"""
    from stoppred.core.store import connect, save_table
    from stoppred.ptypes.runner import Context
    con = connect(tmp_path)
    met = pd.DataFrame({"code": ["9001"], "per": [12.0], "hist_days": [250]})
    save_table(con, "ptype_metrics", date(2026, 12, 7), met, source="x")
    f = pd.DataFrame({"code": ["9001"], "name": ["会社"], "market": ["グロース"], "sector33": ["サービス業"], "value": [1e8],
                      "close": [55.0], "today_base_px": [50.0], "in_universe": [True]})

    def ctx(day):
        return Context(tmp_path, day, "2026-12-09", f, {}, {}, con, tmp_path, tmp_path, None)
    c = ctx(T)
    assert list(c.metrics()["per"].astype(float)) == [12.0] and "2026-12-07 の分" in "・".join(c.take_notes())
    assert ctx(date(2027, 1, 20)).metrics().empty
    con.close()
