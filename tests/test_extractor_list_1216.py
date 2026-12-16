"""抽出ロイド君1号 取得一覧 2026-12-16 版（main 56a382b、docs/抽出ロイド君1号_取得一覧_2026-12-16.md）との突き合わせ。

1. 台帳の原本の名前（<取得先>_<シート名>）が、仲良し君の入力に1つずつ・取り違えずに当たる
2. 読む表の列が、config/layouts の必須の列に当たる
3. 足りない入力を中身で探す代用（core/autosub.py）が、名前・見出しの似た別の表を取り違えない
4. 予想タイプ一覧（config/predict_types.toml）の「要るデータ」が、名前の似た別の表で満たされない
"""
from __future__ import annotations

import fnmatch
import re
import shutil
import tomllib
from pathlib import Path

import pytest

from stoppred.core import autosub
from stoppred.core.discover import _match, load_sources
from stoppred.core.layout import load_layout, norm_header

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "抽出ロイド君1号_取得一覧_2026-12-16.md"
PREFIX = {"jpts": "pts"}            # Japannext 詳細の原本は pts_ で始まる

EXPECTED = {
    "jax_JAX_PTS信用取引禁止銘柄": "lending_restriction",
    "jax_JAX_全銘柄_デイ": "limit_master",
    "jax_JAX_全銘柄_ナイト": "limit_master_night",
    "jax_JAX_空売り規制トリガー抵触_デイ": "short_sale_jax_day",
    "jax_JAX_空売り規制トリガー抵触_ナイト": "short_sale_jax_night",
    "jindex_市場指数": "sector_index",
    "pts_Japannext_2026-12-14_FSA四本値_夜": "pts_night",
    "pts_Japannext_2026-12-15_FSA四本値_昼": "pts_day",
    "jpx_上場廃止銘柄一覧": "delisting",
    "jpx_個別銘柄信用取引残高表": "margin_balance",
    "jpx_制限値幅_該当銘柄": "limit_hits",
    "jpx_売買停止情報_1": "halt",          # 12/16 版から売買停止情報は _1・_2 の2表（multi で両方読む）
    "jpx_売買停止情報_2": "halt",
    "jpx_市場区分の変更銘柄一覧": "market_change",
    "jpx_新規上場銘柄一覧": "listing",
    "jpx_日報_株式相場表": "labels_daily",
    "jpx_権利落_価格調整": "ex_rights",
    "jpx_注意喚起情報": "alert",
    "jpx_空売り規制_トリガー抵触": "short_sale_jpx",
    "jpx_立会外分売": "distribution",
    "jpx_自己株式立会外買付": "buyback",
}


def _ledger() -> dict[str, dict[str, str]]:
    """{モード: {シート名: 列（' / ' 区切り）}}"""
    out: dict[str, dict[str, str]] = {}
    mode = None
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^### .*（(.+?)）\s*$", line)
        if m:
            mode = m.group(1).replace("\\_", "_")
            out[mode] = {}
            continue
        if line.startswith("## ") or line.startswith("# "):
            mode = None
        if mode and line.startswith("|"):
            cells = [c.strip().replace("\\_", "_") for c in line.strip().strip("|").split("|")]
            if cells[0] and not set(cells[0]) <= set("-* :") and cells[0] != "シート名":
                out[mode][cells[0]] = cells[1] if len(cells) > 1 else ""
    return out


def _raw_names() -> list[tuple[str, str]]:
    """[(原本の名前, 列)]。一括のまとめ（batch*）は原本を持たない。"""
    return [(f"{PREFIX.get(m, m)}_{s}.csv", cols) for m, sheets in _ledger().items()
            if re.fullmatch(r"[a-z_]+", m) and not m.startswith("batch") for s, cols in sheets.items()]


def test_ledger_is_the_1216_version():
    text = LEDGER.read_text(encoding="utf-8")
    assert "main `56a382b`" in text
    assert len([m for m in _ledger() if re.fullmatch(r"[a-z_]+", m)]) == 56   # 取得モード 56 個


def test_every_raw_name_in_the_ledger_hits_one_input_and_the_right_one():
    sources, cfg = load_sources(ROOT / "config" / "sources.toml")
    ignore = cfg["ignore"]["patterns"]
    got: dict[str, list[str]] = {}
    for name, _cols in _raw_names():
        for ext in ("csv", "xls"):
            n = name[:-3] + ext
            if any(_match(n, p) for p in ignore):
                continue
            hits = [k for k, s in sources.items() if any(_match(n, p) for p in s.patterns)]
            if hits:
                got[name[:-4]] = sorted(set(got.get(name[:-4], [])) | set(hits))
    assert all(len(v) == 1 for v in got.values()), {k: v for k, v in got.items() if len(v) != 1}
    assert {k: v[0] for k, v in got.items()} == EXPECTED


@pytest.mark.parametrize("logical,mode,sheet", [
    ("quote_today", "jpxquote", "JPX株価_現在値"),
    ("disclosure", "jpxdetail", "JPX詳細_適時開示"),
    ("disclosure_tdnet", "tdnet", "TDnet_20261215"),
    ("limit_master", "jax", "JAX_全銘柄_デイ"),
    ("limit_master_night", "jax", "JAX_全銘柄_ナイト"),
    ("short_sale_jax_day", "jax", "JAX_空売り規制トリガー抵触_デイ"),
    ("short_sale_jax_night", "jax", "JAX_空売り規制トリガー抵触_ナイト"),
    ("lending_restriction", "jax", "JAX_PTS信用取引禁止銘柄"),
    ("sector_index", "jindex", "市場指数"),
    ("pts_night", "jpts", "Japannext_2026-12-14_FSA四本値_夜"),
    ("pts_day", "jpts", "Japannext_2026-12-15_FSA四本値_昼"),
    ("limit_hits", "jpx", "制限値幅_該当銘柄"),
    ("halt", "jpx", "売買停止情報_1"),
    ("halt", "jpx", "売買停止情報_2"),
])
def test_columns_of_the_ledger_meet_the_required_columns(logical, mode, sheet):
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    spec = load_layout(sources[logical].layout)
    cells = {norm_header(c) for c in _ledger()[mode][sheet].split(" / ")}
    missing = [c.name for c in spec.columns.values()
               if c.required and not any(norm_header(a) in cells for a in c.aliases)]
    assert missing == []


def test_tdnet_raw_keeps_the_publish_date_name():
    """シート名は TDnet_<公開日> になったが、原本は前と同じ tdnet_<公開日>.csv（抽出ロイド君の契約テスト）。"""
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    assert any(_match("tdnet_20261215.csv", p) for p in sources["disclosure_tdnet"].patterns)
    assert "TDnet_20261215" in _ledger()["tdnet"]


def test_u_market_is_ignored():
    _sources, cfg = load_sources(ROOT / "config" / "sources.toml")
    for n in ("pts_JN20261215_FSA四本値_Uマーケット昼.csv", "pts_JN20261215_銘柄ディレクトリ_Uマーケット昼.csv"):
        assert any(_match(n, p) for p in cfg["ignore"]["patterns"]), n


def test_autosub_does_not_take_a_different_table_of_the_ledger():
    """台帳の全シートの見出しで代用の判定をして、当たってよいのは本当に同じ中身のものだけ。"""
    sources, cfg = load_sources(ROOT / "config" / "sources.toml")
    ignore = cfg["ignore"]["patterns"]
    specs = autosub.light_specs(ROOT / "config", sources, autosub.DEFAULTS["skip"])
    got = {}
    for name, cols in _raw_names():
        if any(_match(name, p) for p in ignore) or any(_match(name, p) for s in sources.values() for p in s.patterns):
            continue
        head = [autosub.norm(c) for c in cols.split(" / ")]
        lg, _sh, _sc, _memo = autosub.classify(name, {"": [head]}, specs)
        if lg:
            got[name] = lg
    assert got == {
        "jax_JAX_銘柄一覧API_デイ.csv": "limit_master",            # 同じ値幅表（PR 80）
        "jpxdetail_JPX詳細_適時開示.csv": "disclosure",              # 同じ適時開示
    }


@pytest.mark.parametrize("name,head,wrong", [
    ("pts_JN20261215_FSA四本値_Uマーケット昼.csv",
     "sector / seccode / trading_unit / fullname / open / high / low / close / change / vwap / trading_volume / trading_value",
     "pts_day"),
    ("jax_JAX_売買停止銘柄_デイ.csv", "symbol / name / name_en / start_dt / resume_dt / reason", "lending_restriction"),
    ("pts_Japannext_2026-12-15_歩み値_昼.csv",
     "Status / Symbol / Security Name / Start Time / Stop Time / Action Time / Reason / Date", "lending_restriction"),
    ("jlist_JPX上場銘柄一覧.csv", "コード / 銘柄名 / 市場区分 / 業種分類", "market_change"),
    ("jpx_空売り残高.csv", "公表日 / 銘柄コード / 銘柄名 / 備考", "ex_rights"),
    ("jpx_月報17_新株落権利落_一覧.csv", "区分 / コード / 銘柄名 / 英語名 / 権利落ち日", "limit_hits"),
])
def test_autosub_rejects_lookalikes(name, head, wrong):
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    specs = autosub.light_specs(ROOT / "config", sources, autosub.DEFAULTS["skip"])
    lg, _sh, _sc, _memo = autosub.classify(name, {"": [[autosub.norm(c) for c in head.split(" / ")]]}, specs)
    assert lg != wrong


def test_renamed_real_inputs_are_still_found_by_content():
    """厳しくしても、名前だけ違う本物（日付の列がある出来事の表・昼と書いた PTS）は前どおり代わりに使える。"""
    sources, _ = load_sources(ROOT / "config" / "sources.toml")
    specs = autosub.light_specs(ROOT / "config", sources, autosub.DEFAULTS["skip"])
    pts = [autosub.norm(c) for c in "sector / seccode / fullname / open / high / low / close / trading_volume / trading_value".split(" / ")]
    assert autosub.classify("PTS_昼の分.csv", {"": [pts]}, specs)[0] == "pts_day"
    mc = [autosub.norm(c) for c in ["変更日", "コード", "会社名", "市場区分", "以前の市場区分"]]
    assert autosub.classify("市場の変更.csv", {"": [mc]}, specs)[0] == "market_change"


def _file_needs():
    d = tomllib.loads((ROOT / "config" / "predict_types.toml").read_text(encoding="utf-8"))
    for t in d["types"] + d.get("genres", []):
        for n in t.get("needs", []):
            if n.get("kind", "file") == "file":
                yield t["id"], n


def _hits(need, names):
    pats = [p.lower() for p in need["patterns"]]
    nots = [p.lower() for p in need.get("not", [])]
    return [x for x in names if not any(fnmatch.fnmatch(x.lower(), p) for p in nots)
            and any(fnmatch.fnmatch(x.lower(), p if "*" in p else f"*{p}*") for p in pats)]


def test_predict_type_data_is_not_met_by_lookalike_files():
    """予想タイプの「要るデータ」を、台帳の原本の名前で判定する。名前が似ているだけの別の表で満たさない。"""
    names = [n for n, _ in _raw_names()]
    got = {f"{tid} {n['label']}": sorted(_hits(n, names)) for tid, n in _file_needs()}
    # 当たってよいもの（中身を台帳で確かめた）
    assert got["G6 日経225先物の夜間"] == ["jfut_JPX先物_ナイト.csv", "jfut_JPX先物_ナイト_整形.csv"]
    assert got["G3 日証金の貸借残"] == ["taisyaku_銘柄別残高一覧.csv", "taisyaku_銘柄別残高一覧_整形.csv"]
    assert "jpx_オプション理論価格.csv" in got["G6 VIX・日経VI・オプション"]
    # 名前だけ似た別の表（Japannext の歩み値＝売買停止の記録、ダウンロード、日本の国債金利、
    # 地方取引所の気配、jpx_… の x_、指数の案内ページ）では満たさない
    for key in ("G2 歩み値", "G5 米国株の指数", "G5 米国債利回り", "G1 板・気配", "G9 X・掲示板の言及数",
                "L4 TOPIX ウエイト・JPXプライム150・JPX日経400の構成"):
        assert got[key] == [], (key, got[key])
    assert not [n for n in got["G9 記事見出し"] if "ランキング" in n or "値上がり" in n]


def test_probe_skips_not_patterns(tmp_path):
    from stoppred import ptypes as P
    r = tmp_path / "app"
    r.mkdir()
    shutil.copytree(ROOT / "config", r / "config")
    for p in (r / "config").glob("*.local.toml"):
        p.unlink()
    g2 = next(g for g in P.load_catalog(r)["genres"] if g.id == "G2")
    d = r / "data" / "raw" / "2026-12-16"
    d.mkdir(parents=True)
    (d / "pts_Japannext_2026-12-15_歩み値_昼.csv").write_text("x", encoding="utf-8")
    assert P.readiness(P.DataProbe(r), g2)[0] == "missing"
    (d / "東証_歩み値_20261216.csv").write_text("x", encoding="utf-8")
    assert P.readiness(P.DataProbe(r), g2)[0] == "ok"
