"""入力ファイルが「どの日のデータか」を、日付の入ったデータと突き合わせて決める（2026-12-25）。

日報 CSV・JAX 全銘柄・pts_FSA四本値_夜.csv には、中身にも名前にも日付が無い。夜に集めると日報 CSV は前営業日のまま
残っていることがあり、同じく前営業日の終値が基準値段の JAX デイと一致してしまうので、互いに比べるだけでは
1日前の相場で予想が出る（12/16〜12/24 の夜に取った7日分すべてで起きた）。そこで、日付の入った次のデータを基準にする:
  1. JPXクオート（日付・時刻の列がある）。相場日の大引け後の分＝終値と前日終値
  2. Japannext 銘柄ディレクトリ_夜（名前の日付＝相場日。Base Price ＝相場日の終値）
  3. 予想日の JPXクオート（現在値−前日比）・銘柄ディレクトリ_昼（予想日に取り直した・答え合わせのときのフォルダ）
どれも無ければ None（確かめられない）。相場日の終値が分かる jpxquote・JPX株価 があるときは呼ばない（軽さのため）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from stoppred.core.gates import match_rate

MIN_ROWS = 100              # これより少ない銘柄しか無いデータは基準にしない
_DIRECTORY = "pts_Japannext_{d}_銘柄ディレクトリ_{s}.csv"
_NIGHT_DATED = re.compile(r"^pts_Japannext_(20\d{2})-(\d{2})-(\d{2})_FSA四本値_(夜|昼)\.csv$")
_BOARD = re.compile(r"^pts_Japannext_(20\d{2})-(\d{2})-(\d{2})_相場情報_夜(?:__\d{6}_[0-9a-f]{8})?\.csv$")   # 後ろは取り直しの印
BOARD_VOLUME_UNIT = 2.0     # 相場情報の売買高は FSA四本値の売買高のちょうど2倍（売りと買いの両方を数えている）


@dataclass
class DayRef:
    name: str               # 基準にしたデータの名前
    df: pd.DataFrame        # code・close（相場日の終値）・prev_close（その前の営業日の終値。分からなければ空）
    fresh: bool = True      # 予想日の取引が始まる前に集めたもの（予想日の日付のデータから作ったときは False）


def _read_csv(ctx, path) -> pd.DataFrame | None:
    from stoppred.core.io_utils import read_csv_raw
    try:
        raw, _ = read_csv_raw(path, ["utf-8-sig", "cp932"])
    except Exception:  # noqa: BLE001  基準に使えないだけ
        return None
    if raw is None or len(raw) < 2:
        return None
    df = raw.iloc[1:].copy()
    df.columns = [str(x).strip() for x in raw.iloc[0]]
    return df.reset_index(drop=True)


def _directory(ctx, day: date, session: str) -> pd.Series | None:
    p = ctx.inventory.raw_dir / _DIRECTORY.format(d=day.isoformat(), s=session)
    df = _read_csv(ctx, p) if p.exists() else None
    if df is None or not {"Symbol", "Base Price"} <= set(df.columns):
        return None
    s = pd.Series(pd.to_numeric(df["Base Price"], errors="coerce").values, index=df["Symbol"].astype(str).str.strip())
    s = s[(s > 0) & ~s.index.duplicated()]
    return s if len(s) >= MIN_ROWS else None


def _build(ctx) -> DayRef | None:
    from stoppred.loaders.substitute import jquote
    trade, target = ctx.trade_date, ctx.target_date
    q, _ = jquote(ctx, quiet=True)
    if q is not None and len(q) >= MIN_ROWS:
        return DayRef(f"JPXクオート（{trade}）", q[["code", "close", "prev_close"]].reset_index(drop=True))
    night = _directory(ctx, trade, "夜")
    if night is not None:
        prev = _directory(ctx, trade, "昼")
        df = pd.DataFrame({"code": night.index, "close": night.values})
        df["prev_close"] = df["code"].map(prev).astype(float) if prev is not None else np.nan
        return DayRef(_DIRECTORY.format(d=trade.isoformat(), s="夜"), df)
    q, _ = jquote(ctx, quiet=True, day=target)
    if q is not None and q["prev_close"].notna().sum() >= MIN_ROWS:
        df = pd.DataFrame({"code": q["code"], "close": q["prev_close"], "prev_close": np.nan}).dropna(subset=["close"])
        return DayRef(f"JPXクオート（{target}）の前日終値", df.reset_index(drop=True), fresh=False)
    day = _directory(ctx, target, "昼")
    if day is not None:
        return DayRef(_DIRECTORY.format(d=target.isoformat(), s="昼"),
                      pd.DataFrame({"code": day.index, "close": day.values, "prev_close": np.nan}), fresh=False)
    return None


def reference(ctx) -> DayRef | None:
    """相場日の終値の基準。1回の読み込みで1度だけ作る。"""
    if "day_ref" not in ctx.extra:
        ctx.extra["day_ref"] = _build(ctx)
    return ctx.extra["day_ref"]


def _rate(ctx, a: pd.DataFrame, col: str, ref: DayRef, rcol: str) -> float:
    if col not in a:
        return 0.0
    return match_rate(a, col, ref.df, rcol, ctx.cfg["gates"]["price_match_tolerance"])[0]


def quote_day(ctx, df: pd.DataFrame, ref: DayRef) -> date | None:
    """4本値（code・close・prev_close）が何日の相場か。相場日・その前の営業日・予想日のどれでもなければ None。"""
    lim = ctx.cfg["gates"]["date_match_min"]
    got = {ctx.trade_date: _rate(ctx, df, "close", ref, "close"),
           ctx.calendar.prev_business_day(ctx.trade_date): _rate(ctx, df, "close", ref, "prev_close"),
           ctx.target_date: _rate(ctx, df, "prev_close", ref, "close")}
    day, best = max(got.items(), key=lambda x: x[1])
    return day if best >= lim else None


def master_day(ctx, master: pd.DataFrame, ref: DayRef) -> date | None:
    """値幅表が何日の売買に使う表か（基準値段＝その前の営業日の終値）。分からなければ None。"""
    lim = ctx.cfg["gates"]["date_match_min"]
    now, old = _rate(ctx, master, "base_px", ref, "close"), _rate(ctx, master, "base_px", ref, "prev_close")
    if max(now, old) < lim:
        return None
    return ctx.target_date if now >= old else ctx.trade_date


def text(day: date | None) -> str:
    return f"{day} のもの" if day else "どの日のものか分からない"


# ---------------------------------------------------------------------------
# 夜間・日中 PTS
# ---------------------------------------------------------------------------
def undated_pts_day(ctx, logical: str, fi, df: pd.DataFrame) -> tuple[date, str] | None:
    """名前に日付の無い FSA四本値 が別の日のものなら (日付, わけ)。相場日のもの・分からないときは None。

    抽出ロイド君は同じ中身を日付入りの名前（pts_Japannext_<日付>_FSA四本値_夜.csv）でも残すので、まずそれと比べる。
    無ければ、値段が相場日の終値より前の営業日の終値にはっきり近いかを見る。"""
    side = "夜" if logical == "pts_night" else "昼"
    mine = df[["code", "close"]].dropna().drop_duplicates("code").set_index("code")["close"]
    if mine.empty:
        return None
    for p in sorted(ctx.inventory.raw_dir.glob(f"pts_Japannext_*_FSA四本値_{side}.csv")):
        m = _NIGHT_DATED.match(p.name)
        if not m or p.name == fi.name:
            continue
        o = _read_csv(ctx, p)
        if o is None or not {"seccode", "close"} <= set(o.columns):
            continue
        s = pd.Series(pd.to_numeric(o["close"], errors="coerce").values, index=o["seccode"].astype(str).str.strip()).dropna()
        s = s[~s.index.duplicated()]
        both = mine.index.intersection(s.index)
        if len(both) >= 0.95 * max(len(mine), len(s)) and float((np.abs(mine[both] - s[both]) < 1e-6).mean()) >= 0.99:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return None if d == ctx.trade_date else (d, f"中身が {p.name} と同じ")
    prices = ctx.extra.get("day_prices")
    if prices is None:
        ref = ctx.extra.get("day_ref")
        prices = ref.df if ref is not None else None
    if prices is None or prices["prev_close"].isna().all():
        return None
    x = prices.drop_duplicates("code").set_index("code")
    x = x[(x["close"] > 0) & (x["prev_close"] > 0)]
    both = mine.index.intersection(x.index)
    if len(both) < MIN_ROWS:
        return None
    now = float((mine[both] / x.loc[both, "close"] - 1).abs().median())
    old = float((mine[both] / x.loc[both, "prev_close"] - 1).abs().median())
    if old < now * 0.7:
        prev = ctx.calendar.prev_business_day(ctx.trade_date)
        return prev, f"値段が {prev} の終値に近い（ずれの中央値 {old:.2%}、{ctx.trade_date} の終値とは {now:.2%}）"
    return None


def find_board(names, trade: date, target: date, *, fresh: bool = True) -> str | None:
    """相場日の夜間取引の 相場情報_夜 のファイル名。名前の日付は取った日なので、夜中や週末に取ると相場日より後になる。
    予想日の日付のものは、予想日の夜の取引かもしれないので、予想日の朝までに集めたとき（fresh）だけ使う。"""
    ok = []
    for n in names:
        m = _BOARD.match(n)
        if not m:
            continue
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if trade <= d < target or (d == target and fresh):
            ok.append((d, n))
    return max(ok)[1] if ok else None


def _quote_ref(ctx) -> DayRef | None:
    """日付入りの基準が無いとき: 相場日のものと確かめて読んだ当日の4本値（jpxquote・JPX株価）を基準にする。

    collect が作ったフォルダには JPXクオートも銘柄ディレクトリも入らないので、これが無いと 相場情報_夜 を使えない。
    日付の無い日報で代用して相場日か確かめていないときは None。予想日の日付の 相場情報_夜 は、
    collect が集めたもの（予想日の朝の締め切りまでに取ったもの）だけにある前提なので、ほかのフォルダでは使わない。"""
    prices = ctx.extra.get("day_prices")
    if prices is None or len(prices) < MIN_ROWS or ctx.extra.get("quote_undated") \
            or ctx.extra.get("quote_day_unsure"):
        return None
    from stoppred.core.discover import is_collected
    return DayRef("当日の4本値", prices, fresh=is_collected(ctx.inventory.raw_dir))


def night_from_board(ctx) -> tuple[pd.DataFrame, str] | None:
    """相場情報_夜（取った時刻までの夜間取引）から、夜間PTS の表を作る。使えなければ None。

    売買代金は 売買高（2で割る）×四本値の平均 の見積もり。VWAP は無い。"""
    from stoppred.loaders._pts import COLS
    ref = reference(ctx) or _quote_ref(ctx)
    if ref is None:                                      # 相場日の終値と比べられないものは使わない
        return None
    name = find_board([p.name for p in ctx.inventory.raw_dir.glob("pts_Japannext_*_相場情報_夜*.csv")],
                      ctx.trade_date, ctx.target_date, fresh=ref.fresh)
    if name is None:
        return None
    raw = _read_csv(ctx, ctx.inventory.raw_dir / name)
    need = {"銘柄コード", "銘柄名", "有価証券の種類", "始値", "高値", "安値", "直近値", "売買高"}
    if raw is None or not need <= set(raw.columns):
        return None
    num = {k: pd.to_numeric(raw[k], errors="coerce").astype(float) for k in ("始値", "高値", "安値", "直近値", "売買高")}
    df = pd.DataFrame({"code": raw["銘柄コード"].astype(str).str.strip(), "name": raw["銘柄名"], "open": num["始値"],
                       "high": num["高値"], "low": num["安値"], "close": num["直近値"], "vwap": np.nan})
    df["value"] = (num["売買高"] / BOARD_VOLUME_UNIT * df[["open", "high", "low", "close"]].mean(axis=1)).round()
    df["section"] = None
    df["stock_type"] = raw["有価証券の種類"].astype(str).str.strip().map({"1": "Common Stock", "4": "Investment Trust"})
    df = df[(df["close"] > 0) & (df["value"] > 0)].drop_duplicates("code", keep="last")
    base = df["code"].map(ref.df.drop_duplicates("code").set_index("code")["close"]).astype(float)
    df["prev_close"] = base
    dev = float((df["close"] / base - 1).abs().median())
    if len(df) < MIN_ROWS or not dev <= ctx.cfg["gates"].get("pts_night_close_dev_max", 0.015):
        ctx.warnings.append(f"[pts_night] {name} は {ctx.trade_date} の夜間取引と確かめられないので使わない"
                            f"（{len(df)} 銘柄・相場日の終値とのずれ {dev:.2%}）")
        return None
    ctx.gate("date_gate:pts_night", "ok", f"{name}: 相場日の終値とのずれ（中央値）{dev:.2%}（{len(df)}銘柄）")
    return df[COLS].reset_index(drop=True), name
