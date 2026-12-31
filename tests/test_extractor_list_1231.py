"""抽出ロイド君1号 説明書（2026-12-31 に受け取った版、main 1bcc224）との突き合わせで見つけた取り違え。

新しいモード yminute（Yahoo 1分足）の列「証券コード・時刻」が、東証の空売り規制（トリガー抵触時刻）の
見出しと同じに見え、空売り規制のファイルが無い日に代わりとして使われていた。
"""
from __future__ import annotations

import pytest

from stoppred.core import autosub
from stoppred.core.discover import _match, load_sources
from test_autosub import NOW, ROOT, _predict, app, raw  # noqa: F401
from synth import settle

HEAD = "証券コード,銘柄名,日付,時刻,始値,高値,安値,終値,出来高"
MINUTE = "抽出roid君1号_yminute_20261207_180000.csv"


@pytest.mark.parametrize("name", [MINUTE, "抽出roid君1号_yminute_20261207_180000.xlsx", "Yahoo1分足_2026-12-07.csv"])
def test_minute_bars_are_not_short_sale(name):
    sources, cfg = load_sources(ROOT / "config" / "sources.toml")
    assert any(_match(name, p) for p in cfg["ignore"]["patterns"])
    specs = autosub.light_specs(ROOT / "config", sources, autosub.DEFAULTS["skip"])
    assert autosub.classify(name, {"": [[autosub.norm(c) for c in HEAD.split(",")]]}, specs)[0] is None


def test_forecast_does_not_use_minute_bars_as_short_sale(app, raw):  # noqa: F811
    for p in raw.glob("jpx_空売り規制_トリガー抵触*"):
        p.unlink()
    codes = ("7203", "6758", "9984")
    lines = [HEAD] + [f"{c},n,2026-12-07,09:{m:02d},100,101,99,100,100" for c in codes for m in range(60)]
    (raw / MINUTE).write_text("\n".join(lines), encoding="utf-8-sig")
    settle(raw)
    res = _predict(app, raw)
    assert res.context.error and res.context.error["logical"] == "short_sale_jpx"
    assert not res.context.meta.get("substitutes")


@pytest.mark.parametrize("mode,sheet,cols", [
    ("tvall", "TradingView_株価", "シンボル,市場,コード,名前,相場日,始値,高値,安値,終値（場中は現在値）,出来高,売買代金,浮動株数"),
    ("tvscan", "TradingView", "証券コード,市場,ティッカー,銘柄名,終値,前日比率,前日比,出来高,時価総額,PER,PBR,始値,高値,安値,相場日"),
    ("tvfx", "TradingView_為替", "ペア,日本語名,現在値,始値,高値,安値,前日の終値,前日比,買値,売値,出来高,更新時刻(日本時間),相場日"),
])
def test_tradingview_is_not_taken_for_any_input(mode, sheet, cols):
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    name = f"抽出roid君1号_{mode}_20261207_180000.xlsx"
    assert not [k for k, s in sources.items() for p in s.patterns if _match(name, p)]
    specs = autosub.light_specs(ROOT / "config", sources, autosub.DEFAULTS["skip"])
    assert autosub.classify(name, {sheet: [[autosub.norm(c) for c in cols.split(",")]]}, specs)[0] is None
