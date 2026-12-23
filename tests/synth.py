"""テスト用の合成データ（実データではない）。

列名は config/layouts/*.toml の別名（設計書・台帳から推定したもの）を使う。
実データ（tests/fixtures/2026-12-07/）が届いたら、そちらのテストを正とする。

仕込んだ銘柄（trade_date の相場で）:
  7001 終値S高・夜間PTSでS高張り付き（r=1）・代金大
  7002 ザラ場でS高タッチのみ
  7003 空売り規制（JAXナイト）に抵触・PTS安い
  7004 ETF（universe 外）
  7005 基準値段 80円（universe 外）
  285A 英字コード・好材料（上方修正）
  7006 TOB の対象（意見表明）→ universe 外
  7007 夜間代金 50万円 → 日中PTSで判定
  7008 ストップ配分（制限値幅_該当銘柄）
  7009 PTS 約定なし（終値と同じ）→ r=0
  7010 空売り規制だが 08:20:00 の繰越 → 効かない
  7011 新規上場（5営業日前）→ universe 外
"""
from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from stoppred.core.price_limit import stop_prices

N_BASE = 3200


def _base_rows(trade_date: date) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    codes = [str(c) for c in range(1300, 1300 + N_BASE)]
    prev = rng.integers(150, 6000, size=N_BASE).astype(float)
    chg = np.round(prev * rng.uniform(-0.05, 0.05, size=N_BASE))
    close = prev + chg
    df = pd.DataFrame({
        "コード": codes, "銘柄名": [f"銘柄{c}" for c in codes],
        "市場区分": rng.choice(["プライム（内国株式）", "スタンダード（内国株式）", "グロース（内国株式）"],
                              size=N_BASE),
        "業種": rng.choice(["情報・通信業", "建設業", "電気機器", "サービス業"], size=N_BASE),
        "前日終値": prev, "始値": prev, "高値": np.maximum(prev, close) + 1,
        "安値": np.minimum(prev, close) - 1, "現在値": close, "前日比": chg,
        "売買高": 10000, "売買代金": close * 10000,
    })
    return df


def _special_rows() -> list[dict]:
    def row(code, prev, close, high=None, low=None, market="グロース（内国株式）", sector="情報・通信業"):
        return {"コード": code, "銘柄名": f"特別{code}", "市場区分": market, "業種": sector,
                "前日終値": prev, "始値": prev, "高値": high if high is not None else max(prev, close),
                "安値": low if low is not None else min(prev, close), "現在値": close,
                "前日比": close - prev, "売買高": 1000, "売買代金": close * 1000}
    return [
        row("7001", 1790, 2190, high=2190),                 # 終値S高
        row("7002", 496, 520, high=576),                    # ザラ場タッチのみ
        row("7003", 1000, 900),
        row("7004", 2000, 2010, market="ETF・ETN"),
        row("7005", 80, 82),
        row("285A", 10140, 10500, market="プライム（内国株式）"),
        row("7006", 3000, 3500),
        row("7007", 700, 720),
        row("7008", 439, 519, high=519),                    # S高配分
        row("7009", 1200, 1210),
        row("7010", 800, 700),
        row("7011", 1500, 1600),
    ]


def settle(raw_dir: Path) -> None:
    """全ファイルを「書き終わってから時間がたった」形にする（core/ready.py がすぐ読める）。"""
    old = time.time() - 600
    for p in raw_dir.iterdir():
        if p.stat().st_mtime > old:
            os.utime(p, (old, old))


def make_raw(raw_dir: Path, *, target: date = date(2026, 12, 8), trade: date = date(2026, 12, 7),
             ready: bool = True, split: bool = True, with_result_quote: bool = False) -> Path:
    raw_dir.mkdir(parents=True, exist_ok=True)
    q = pd.concat([_base_rows(trade), pd.DataFrame(_special_rows())], ignore_index=True)

    # jpxquote（2分割）
    def write_quote(df: pd.DataFrame, tag: str) -> None:
        if split:
            half = len(df) // 2
            parts = [df.iloc[:half], df.iloc[half:]]
        else:
            parts = [df]
        for i, p in enumerate(parts):
            with pd.ExcelWriter(raw_dir / f"抽出roid君1号_jpxquote_{tag}_{i}.xlsx") as w:
                p.to_excel(w, sheet_name="JPX株価_現在値", index=False)
    write_quote(q, "20261207")

    # jax マスター（翌日の基準値段＝当日終値）
    base = q["現在値"].astype(float)
    hi, lo = zip(*[stop_prices(b) for b in base])
    m = pd.DataFrame({"symbol": q["コード"], "name": q["銘柄名"], "margin_class": "L",
                      "lot_size": 100, "base_px": base, "max_px": hi, "min_px": lo})
    m.to_csv(raw_dir / "jax_全銘柄_デイ.csv", index=False, encoding="utf-8-sig")

    # 夜間 PTS（cp932）。普通の銘柄は終値と同じ値段＝約定なし
    mm = m.set_index("symbol")
    pts = pd.DataFrame({"銘柄コード": q["コード"], "銘柄名": q["銘柄名"], "終値": base,
                        "VWAP": base, "売買代金": 0.0, "前日比": 0.0,
                        "section": "growth", "stock_type": "普通株"})
    pts = pts.set_index("銘柄コード")
    pts.loc["7001", ["終値", "売買代金"]] = [mm.loc["7001", "max_px"], 15_200_000]
    pts.loc["7003", ["終値", "売買代金"]] = [mm.loc["7003", "base_px"] - 100, 3_000_000]
    pts.loc["285A", ["終値", "売買代金"]] = [11000, 20_000_000]
    pts.loc["7007", ["終値", "売買代金"]] = [800, 500_000]
    pts.loc["7004", "stock_type"] = "ETF"
    pts["前日比"] = pts["終値"] - base.values
    pts.reset_index().to_csv(raw_dir / "pts_Japannext_20261208_FSA四本値_夜.csv", index=False,
                             encoding="cp932")
    day = pts.reset_index()[["銘柄コード", "銘柄名", "終値", "売買代金"]].copy()
    day["売買代金"] = 0.0
    day.loc[day["銘柄コード"] == "7007", ["終値", "売買代金"]] = [760, 5_000_000]
    day.to_csv(raw_dir / "pts_Japannext_20261207_FSA四本値_昼.csv", index=False, encoding="cp932")

    # 空売り規制
    pd.DataFrame({"symbol": ["7003", "7010"],
                  "trigger_time": [f"{trade.isoformat()} 21:13:00", f"{trade.isoformat()} 08:20:00"]}
                 ).to_csv(raw_dir / "jax_空売り規制トリガー抵触_ナイト.csv", index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(raw_dir / "jpx_空売り規制_トリガー抵触.xlsx") as w:
        pd.DataFrame({"コード": ["7003"], "抵触時刻": ["10:05:00"]}).to_excel(
            w, sheet_name=trade.strftime("%m%d"), index=False)

    # 制限値幅_該当銘柄（配分）
    pd.DataFrame({"date": [trade.isoformat()], "コード": ["7008"], "type": [1], "連続営業日数": [1]}
                 ).to_csv(raw_dir / "jpx_制限値幅_該当銘柄.csv", index=False, encoding="utf-8-sig")

    # 推奨: 適時開示（285A 好材料、7006 TOB 対象）。カバー率は低い
    with pd.ExcelWriter(raw_dir / "抽出roid君1号_jpxdetail_20261207.xlsx") as w:
        pd.DataFrame({
            "コード": ["285A", "7006", "1301", "1302"],
            "開示日時": [f"{trade.isoformat()} 15:30", f"{trade.isoformat()} 15:00",
                       f"{trade.isoformat()} 16:00", "2026-11-20 15:00"],
            "分類": ["1101", "1101", "2101", "1101"],
            "表題": ["業績予想の上方修正に関するお知らせ",
                    "株式会社Xによる当社株式に対する公開買付けに関する意見表明のお知らせ",
                    "ETFの分配金", "増配に関するお知らせ"],
        }).to_excel(w, sheet_name="JPX詳細_適時開示", index=False)

    pd.DataFrame({"コード": ["7011"], "上場日": ["2026-12-01"], "市場区分": ["グロース"]}
                 ).to_csv(raw_dir / "jpx_新規上場銘柄一覧.csv", index=False, encoding="cp932")

    pd.DataFrame({"区分": ["IndustryType"] * 4 + ["Market"],
                  "指数名": ["情報・通信業", "建設業", "電気機器", "サービス業", "TOPIX"],
                  "前日比率": [3.2, -0.5, 0.4, 1.1, 0.3]}
                 ).to_csv(raw_dir / "jindex_市場指数.csv", index=False, encoding="utf-8-sig")

    # 無関係・壊れたファイル（読まないこと）
    pd.DataFrame({"コード": ["10135"], "x": [1]}).to_csv(raw_dir / "jpx_売買代金ランキング_1.csv", index=False)
    # md5 が同じ重複
    (raw_dir / "jax_全銘柄_デイ (1).csv").write_bytes((raw_dir / "jax_全銘柄_デイ.csv").read_bytes())

    if with_result_quote:
        # 答え合わせ用: 対象日の jpxquote（前日終値＝翌日マスターの base_px）
        r = q.copy()
        r["前日終値"] = base
        r["現在値"] = (base * 1.03).round()
        r.loc[r["コード"] == "7001", ["現在値", "高値"]] = [mm.loc["7001", "max_px"]] * 2
        r["前日比"] = r["現在値"] - r["前日終値"]
        write_quote(r, "20261208")
    if ready:
        settle(raw_dir)
    return raw_dir
