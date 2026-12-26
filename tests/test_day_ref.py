"""1日古いファイルで予想しないための日付の照合（loaders/day_ref.py）。

2026-12-24 の夜に集めたフォルダと同じ形を作る: 日報 CSV と日付の無い夜間PTSは前営業日のまま、JAX デイは当日用
（基準値段＝前営業日の終値）なので、日報とデイだけを比べると一致してしまう。"""
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from conftest import ROOT
from stoppred import api
from stoppred.core.price_limit import stop_prices
from stoppred.core.readiness import assess
from stoppred.loaders import day_ref
from synth import make_raw, settle

NOW = datetime(2026, 12, 7, 17, 10, tzinfo=timezone.utc)      # 2026-12-08 02:10 JST
T, TARGET, OLD = "2026-12-07", "2026-12-08", "2026-12-04"


def _quote(raw: Path) -> pd.DataFrame:
    q = pd.concat([pd.read_excel(p, sheet_name="JPX株価_現在値", dtype={"コード": str})
                   for p in sorted(raw.glob("抽出roid君1号_jpxquote_*.xlsx"))], ignore_index=True)
    # どの銘柄も前営業日から 4% ほど動いたことにする（前営業日の終値と当日の終値を見分けられるように）
    q["前日終値"] = (q["現在値"].astype(float) * 0.96).round()
    q["前日比"] = q["現在値"].astype(float) - q["前日終値"]
    return q


def _master(raw: Path, name: str, q: pd.DataFrame, base: pd.Series) -> None:
    hi, lo = zip(*[stop_prices(b) for b in base])
    pd.DataFrame({"symbol": q["コード"], "name": q["銘柄名"], "margin_class": "L", "lot_size": 100,
                  "base_px": base, "max_px": hi, "min_px": lo}).to_csv(raw / name, index=False, encoding="utf-8-sig")


def _daily(raw: Path, q: pd.DataFrame, close: pd.Series, prev: pd.Series) -> None:
    c = close.astype(float)
    pd.DataFrame({"証券コード": q["コード"], "銘柄名": q["銘柄名"], "市場": "プライム市場", "業種": q["業種"], "注記": "",
                  "売買単位": 100, "前場始値": c, "前場高値": c, "前場安値": c, "前場終値": c, "後場始値": c, "後場高値": c,
                  "後場安値": c, "後場終値": c, "最終気配": "", "前日比": c - prev, "VWAP": c, "売買高(千株)": 10,
                  "売買代金(千円)": 1000}).to_csv(raw / "jpx_日報_株式相場表.csv", index=False, encoding="utf-8-sig")


def _pts(raw: Path, name: str, q: pd.DataFrame, close: pd.Series) -> None:
    pd.DataFrame({"sector": "", "seccode": q["コード"], "trading_unit": 100, "fullname": q["銘柄名"], "open": close,
                  "high": close, "low": close, "close": close, "change": 0.0, "vwap": close, "trading_volume": 100,
                  "trading_value": close * 100, "section": "prime", "stock_type": "Common Stock"}
                 ).to_csv(raw / name, index=False, encoding="utf-8-sig")


def _board(raw: Path, name: str, q: pd.DataFrame, close: pd.Series) -> None:
    pd.DataFrame({"証券コード": q["コード"], "銘柄コード": q["コード"], "銘柄名": q["銘柄名"], "状態": "", "有価証券の種類": 1,
                  "売買単位": 100, "始値": close, "高値": close, "安値": close, "直近値": close, "売買高": 40000.0}
                 ).to_csv(raw / name, index=False, encoding="utf-8-sig")


def _jquote(raw: Path, q: pd.DataFrame, day: str = "2026/12/07", close=None, change=None, name="20261207_222600") -> None:
    df = pd.DataFrame({"証券コード": q["コード"], "銘柄名": q["銘柄名"], "市場区分": q["市場区分"], "33業種": q["業種"],
                       "日付": day, "時刻": "15:30", "現在値": q["現在値"] if close is None else close,
                       "前日比": q["前日比"] if change is None else change})
    with pd.ExcelWriter(raw / f"抽出roid君1号_jquote_{name}.xlsx") as w:
        df.to_excel(w, sheet_name="JPXクオート", index=False)


def _directory(raw: Path, day: str, side: str, q: pd.DataFrame, base: pd.Series) -> None:
    pd.DataFrame({"証券コード": q["コード"], "Symbol": q["コード"], "Base Price": base}
                 ).to_csv(raw / f"pts_Japannext_{day}_銘柄ディレクトリ_{side}.csv", index=False, encoding="utf-8-sig")


@pytest.fixture
def night(tmp_path):
    """相場日 12/07 の夜に集めたフォルダ（予想日 12/08）。"""
    raw = make_raw(tmp_path / "raw" / TARGET)
    q = _quote(raw)
    for g in ("抽出roid君1号_jpxquote_*", "jax_全銘柄_*", "pts_*_FSA四本値_夜.csv"):
        for p in raw.glob(g):
            p.unlink()
    now, old = q["現在値"].astype(float), q["前日終値"].astype(float)
    _master(raw, "jax_JAX_全銘柄_デイ.csv", q, old)
    _master(raw, "jax_JAX_全銘柄_ナイト.csv", q, now)
    _daily(raw, q, old, (old * 1.05).round())                                  # 前営業日 12/04 の日報
    _pts(raw, "pts_FSA四本値_夜.csv", q, (old * 1.004).round(1))               # 12/04 の夜（日付なし）
    _pts(raw, f"pts_Japannext_{OLD}_FSA四本値_夜.csv", q, (old * 1.004).round(1))
    _board(raw, f"pts_Japannext_{T}_相場情報_夜.csv", q, (now * 1.004).round(1))
    _jquote(raw, q)
    settle(raw)
    return raw, q


def _predict(raw, tmp_path, **kw):
    return api.run_predict(TARGET, raw_dir=raw, out_root=tmp_path / "out", now=NOW,
                           history_dir=tmp_path / "hist", write=False, **kw)


def _tables(raw, tmp_path):
    from stoppred.features import build
    tables = {}
    build(TARGET, raw, history_dir=tmp_path / "hist", tables_out=tables, save_history=False)
    return {k: v.set_index("code") for k, v in tables.items() if "code" in v}


def _drop(raw, *globs):
    for g in globs:
        for p in raw.glob(g):
            p.unlink()


def test_old_files_are_not_used_and_named_with_their_day(night, tmp_path):
    raw, q = night
    t = _tables(raw, tmp_path)
    now = q.set_index("コード")["現在値"].astype(float)
    assert (t["quote_today"]["close"] - now.reindex(t["quote_today"].index)).abs().max() < 1e-6
    assert (t["limit_master"]["base_px"] - now.reindex(t["limit_master"].index)).abs().max() < 1e-6
    # 売買代金: 相場情報の売買高は2倍に数えているので半分にする
    p = t["pts_night"].iloc[0]
    assert p["value"] == pytest.approx(20000 * p["close"], abs=1) and p["stock_type"] == "Common Stock"

    res = _predict(raw, tmp_path)
    assert res.context.error is None
    w = "\n".join(res.payload["warnings"])
    assert f"jpx_日報_株式相場表.csv は {OLD} のもので、相場日 {T} の相場ではない" in w
    items = {i["logical"]: i for i in res.payload["data_quality"]["items"]}
    assert items["pts_night"]["source_file"] == f"pts_Japannext_{T}_相場情報_夜.csv"
    assert items["quote_today"]["status"] == "substituted" and "limit_master" not in items


def test_directory_is_the_reference_when_no_jquote(night, tmp_path):
    raw, q = night
    _drop(raw, "*jquote*")
    _directory(raw, T, "夜", q, q["現在値"])
    _directory(raw, T, "昼", q, q["前日終値"])
    settle(raw)
    res = _predict(raw, tmp_path)               # 終値の代わりが無いので、日付を示して止まる
    assert res.context.error is not None and res.exit_code == 2
    assert f"{OLD} のもの" in str(res.context.error) and "銘柄ディレクトリ_夜" in str(res.context.error)


def test_stops_when_the_day_cannot_be_checked(night, tmp_path):
    raw, q = night
    _drop(raw, "*jquote*", "pts_*相場情報_夜.csv")
    _pts(raw, f"pts_Japannext_{T}_FSA四本値_夜.csv", q, (q["現在値"] * 1.004).round(1))
    settle(raw)
    res = _predict(raw, tmp_path)
    assert res.context.error is not None and res.exit_code == 2
    assert "確かめられない" in str(res.context.error) and "jpx_日報_株式相場表.csv" in str(res.context.error)


def test_only_old_day_master_is_replaced_by_calculation(night, tmp_path):
    raw, q = night
    _drop(raw, "jax_JAX_全銘柄_ナイト.csv")
    t = _tables(raw, tmp_path)
    now = q.set_index("コード")["現在値"].astype(float)
    assert (t["limit_master"]["base_px"] - now.reindex(t["limit_master"].index)).abs().max() < 1e-6
    res = _predict(raw, tmp_path)
    assert any("jax_JAX_全銘柄_デイ.csv は" in w and f"{T} の売買に使う値幅表" in w for w in res.payload["warnings"])


@pytest.mark.parametrize("twin", [True, False])
def test_undated_night_pts_of_another_day_stops(night, tmp_path, twin):
    raw, _ = night
    _drop(raw, "pts_*相場情報_夜.csv", *([] if twin else ["pts_Japannext_*_FSA四本値_夜.csv"]))
    res = _predict(raw, tmp_path)
    assert res.context.error is not None and res.exit_code == 2 and OLD in str(res.context.error)


def test_right_day_files_are_used_as_before(night, tmp_path):
    """日報・夜間PTS が相場日のものなら、代用せずそのまま使う（日付なしの夜間PTSも）。"""
    raw, q = night
    now, old = q["現在値"].astype(float), q["前日終値"].astype(float)
    _daily(raw, q, now, old)
    _drop(raw, "pts_*_FSA四本値_夜.csv", "pts_FSA四本値_夜.csv")
    _pts(raw, "pts_FSA四本値_夜.csv", q, (now * 1.004).round(1))
    settle(raw)
    res = _predict(raw, tmp_path)
    assert res.context.error is None and res.payload["data_quality"]["substituted"] == []
    assert not any("のもので" in w for w in res.payload["warnings"])


def test_folder_collected_again_on_the_target_day(night, tmp_path):
    """予想日の夕方に取り直したフォルダ: 日報とデイは相場日のもので正しく、ナイトだけ先の日。止めない。"""
    raw, q = night
    now = q["現在値"].astype(float)
    later = (now * 1.03).round()
    _daily(raw, q, now, q["前日終値"].astype(float))
    _master(raw, "jax_JAX_全銘柄_デイ.csv", q, now)
    _master(raw, "jax_JAX_全銘柄_ナイト.csv", q, later)
    _drop(raw, "*jquote*", "pts_*_FSA四本値_夜.csv", "pts_FSA四本値_夜.csv", "pts_*相場情報_夜.csv")
    _pts(raw, f"pts_Japannext_{T}_FSA四本値_夜.csv", q, (now * 1.004).round(1))
    _jquote(raw, q, "2026/12/08", later, later - now, "20261208_200000")
    settle(raw)
    res = _predict(raw, tmp_path)
    assert res.context.error is None
    t = _tables(raw, tmp_path)
    assert (t["quote_today"]["close"] - now.set_axis(q["コード"]).reindex(t["quote_today"].index)).abs().max() < 1e-6


def test_find_board_uses_the_night_of_the_trade_day():
    f = lambda *d: [f"pts_Japannext_{x}_相場情報_夜.csv" for x in d]   # noqa: E731
    t, g = date(2026, 12, 18), date(2026, 12, 21)
    assert day_ref.find_board(f("2026-12-17"), t, g) is None
    assert day_ref.find_board(f("2026-12-18", "2026-12-20"), t, g) == f("2026-12-20")[0]      # 週末に取った分
    assert day_ref.find_board(f("2026-12-21"), t, g) == f("2026-12-21")[0]                    # 夜中に取った分
    assert day_ref.find_board(f("2026-12-21"), t, g, fresh=False) is None                     # 予想日の夜かもしれない


def test_readiness_shows_the_board_as_substitute(night):
    raw, _ = night
    a = assess(raw, date(2026, 12, 8), ROOT, cal=__import__("stoppred.core.calendar", fromlist=["Calendar"]).Calendar.load(
        ROOT / "config" / "holidays.csv"))
    row = next(r for r in a.rows if r.logical == "pts_night")
    assert row.status == "substitute" and row.files == [f"pts_Japannext_{T}_相場情報_夜.csv"]
