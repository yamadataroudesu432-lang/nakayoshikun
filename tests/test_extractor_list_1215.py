"""抽出ロイド君1号 取得一覧（2026-12-15 台帳、docs/抽出ロイド君1号_取得一覧_2026-12-15.md）と config/sources.toml を突き合わせる。

台帳のシート名から原本の名前（output/raw/<日付>/<取得先>_<シート名>.<拡張子>）を作り、仲良し君の入力に
1つずつ・取り違えずに当たるかを確かめる。台帳を新しい版に差し替えたら、このテストで差分が分かる。"""
from __future__ import annotations

import re
from pathlib import Path

from stoppred.core.discover import _match, load_sources

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "抽出ロイド君1号_取得一覧_2026-12-15.md"
PREFIX = {"jpx": ["jpx"], "jax": ["jax"], "jindex": ["jindex"], "pts": ["pts"], "jpts": ["pts"]}

# 台帳の原本 → 仲良し君の入力（論理名）。台帳にあり、仲良し君が名前で読むもの全部
EXPECTED = {
    "jax_JAX_PTS信用取引禁止銘柄": "lending_restriction",
    "jax_JAX_全銘柄_デイ": "limit_master",
    "jax_JAX_全銘柄_ナイト": "limit_master_night",
    "jax_JAX_空売り規制トリガー抵触_デイ": "short_sale_jax_day",
    "jax_JAX_空売り規制トリガー抵触_ナイト": "short_sale_jax_night",
    "jindex_市場指数": "sector_index",
    "pts_Japannext_2026-12-11_FSA四本値_夜": "pts_night",
    "pts_Japannext_2026-12-14_FSA四本値_昼": "pts_day",
    "jpx_上場廃止銘柄一覧": "delisting",
    "jpx_個別銘柄信用取引残高表": "margin_balance",
    "jpx_制限値幅_該当銘柄": "limit_hits",
    "jpx_売買停止情報": "halt",
    "jpx_市場区分の変更銘柄一覧": "market_change",
    "jpx_新規上場銘柄一覧": "listing",
    "jpx_日報_株式相場表": "labels_daily",
    "jpx_権利落_価格調整": "ex_rights",
    "jpx_注意喚起情報": "alert",
    "jpx_空売り規制_トリガー抵触": "short_sale_jpx",
    "jpx_立会外分売": "distribution",
    "jpx_自己株式立会外買付": "buyback",
}


def _ledger() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    mode = None
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^### .*（(.+?)）\s*$", line)
        if m:
            mode = m.group(1).replace("\\_", "_")
            out[mode] = []
            continue
        if line.startswith("## "):
            mode = None
        if mode and line.startswith("|"):
            cell = line.strip().strip("|").split("|")[0].strip()
            if cell and not set(cell) <= set("-* ") and cell.strip("*") != "シート名":
                out[mode].append(cell.replace("\\_", "_"))
    return out


def test_every_raw_name_in_the_ledger_hits_one_input_and_the_right_one():
    sources, cfg = load_sources(ROOT / "config" / "sources.toml")
    ignore = cfg["ignore"]["patterns"]
    got: dict[str, list[str]] = {}
    for mode, sheets in _ledger().items():
        for sheet in sheets:
            for pre in PREFIX.get(mode, [mode]):
                for ext in ("csv", "xls"):
                    name = f"{pre}_{sheet}.{ext}"
                    if any(_match(name, p) for p in ignore):
                        continue
                    hits = [k for k, s in sources.items() if any(_match(name, p) for p in s.patterns)]
                    if hits:
                        got.setdefault(f"{pre}_{sheet}", [])
                        got[f"{pre}_{sheet}"] = sorted(set(got[f"{pre}_{sheet}"]) | set(hits))
    assert all(len(v) == 1 for v in got.values()), {k: v for k, v in got.items() if len(v) != 1}
    assert {k: v[0] for k, v in got.items()} == EXPECTED


def test_tidied_and_one_column_result_sheets_are_not_inputs():
    """台帳の「_整形」（整えた版）と、取れなかったときの1列だけのシートは、どの入力にも当てない。"""
    sources, cfg = load_sources(ROOT / "config" / "sources.toml")
    ignore = cfg["ignore"]["patterns"]
    for name in ("jpx_新規上場銘柄一覧_整形.csv", "jpx_売買停止情報_整形.csv", "jax_JAX_信用取引現在高_整形.csv"):
        assert any(_match(name, p) for p in ignore), name
    for name in ("tdnet_TDnet_結果.csv", "jax_JAX_相場表一覧.csv", "jax_JAX_株式相場表_2026-12-14.csv",
                 "jax_JAX_銘柄一覧API_デイ.csv", "jpx_制度信用貸借_選定銘柄一覧.csv"):
        assert not [k for k, s in sources.items() if any(_match(name, p) for p in s.patterns)], name


def test_book_sheets_named_in_sources_are_in_the_ledger():
    """xlsx を読む入力（jpxquote・jpxdetail）のシート名・控えのシート名が台帳にある。"""
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    led = _ledger()
    assert sources["quote_today"].sheet in led["jpxquote"]
    assert set(sources["quote_today"].summary_sheets) <= set(led["jpxquote"])
    assert sources["disclosure"].sheet in led["jpxdetail"]
    # 年ごとに分かれるのは10万行を超えたときだけ。現在値（1銘柄1行）・適時開示は名前のシートで読む
    assert "JPX株価_現在値_整形" not in led["jpxquote"]
