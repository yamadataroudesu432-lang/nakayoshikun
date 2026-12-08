"""銘柄参照表と33業種の書き方（実データで見つけた日報の業種ずれ・jpxquote の略し方）。"""
import pandas as pd

from stoppred.core.reference import CANON33, apply_reference, canonical_sector, load_reference
from conftest import ROOT


def test_canonical_sector():
    assert canonical_sector("倉庫運輸関連") == "倉庫・運輸関連業"
    assert canonical_sector("ガラス土石製品") == "ガラス・土石製品"
    assert canonical_sector("石油石炭製品") == "石油・石炭製品"
    assert canonical_sector("サービス業") == "サービス業"
    assert canonical_sector("その他") == "" and canonical_sector("-") == ""
    assert len(CANON33) == 33


def test_reference_fixes_daily_report_sector():
    ref = load_reference(ROOT / "config")
    assert len(ref) > 4000
    df = pd.DataFrame({"code": ["4433", "8473", "1306", "9999"],
                       "market": ["プライム市場"] * 4,
                       "sector33": ["不動産業", "小売業", "内 国 投 資 信 託 受 益 証 券", "内 国 投 資 証 券"]})
    out, n = apply_reference(df, ref)
    o = out.set_index("code")
    assert o.loc["4433", "sector33"] == "サービス業"
    assert o.loc["8473", "sector33"] == "証券、商品先物取引業"
    assert "ETF" in o.loc["1306", "market"] and "ETF" in o.loc["9999", "market"]
