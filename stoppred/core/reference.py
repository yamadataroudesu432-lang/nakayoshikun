"""銘柄の参照表（コード → 市場区分・33業種・銘柄名）。

jpx 日報の「業種」列は抽出の段階で一部ずれている（実データ 12/04: サービス業が「不動産業」、
証券・商品先物が「小売業」と入る。ETF も市場が「プライム市場」になり区別できない）。
そこで jpxquote／jquote（JPXクオート）／jpxdetail（基本情報）から作った参照表で上書きする。
参照表は config/stock_reference.csv。作り直しは `python -m stoppred.tools.build_reference <ファイル…>`。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from stoppred.core.io_utils import normalize_code

REF_NAME = "stock_reference.csv"
COLS = ["code", "name", "market", "sector33", "source"]
ETF_MARKET = "ETF等"

# 東証33業種（jindex「IndustryType」の指数名と同じ書き方）。jpxquote は「倉庫運輸関連」など略して書くので、ここに寄せる。
CANON33 = ["水産・農林業", "鉱業", "建設業", "食料品", "繊維製品", "パルプ・紙", "化学", "医薬品", "石油・石炭製品",
           "ゴム製品", "ガラス・土石製品", "鉄鋼", "非鉄金属", "金属製品", "機械", "電気機器", "輸送用機器", "精密機器",
           "その他製品", "電気・ガス業", "陸運業", "海運業", "空運業", "倉庫・運輸関連業", "情報・通信業", "卸売業",
           "小売業", "銀行業", "証券、商品先物取引業", "保険業", "その他金融業", "不動産業", "サービス業"]


def canonical_sector(name: str) -> str:
    """33業種の書き方をそろえる。当てはまらない（「その他」「-」・投信など）は空文字。"""
    import unicodedata
    strip = lambda x: unicodedata.normalize("NFKC", str(x)).replace("・", "").replace(" ", "").replace("　", "")  # noqa: E731
    n = strip(name or "")
    if not n or n in ("-", "その他", "nan"):
        return ""
    exact = [c for c in CANON33 if strip(c) == n]
    if exact:
        return exact[0]
    near = [c for c in CANON33 if strip(c).startswith(n) or strip(c) == n + "業"]
    return near[0] if len(near) == 1 else ""


def load_reference(config_dir: Path) -> pd.DataFrame:
    p = Path(config_dir) / REF_NAME
    if not p.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(p, dtype=str, encoding="utf-8-sig").fillna("")
    return df.drop_duplicates("code", keep="last")


def _norm_market(m: str, sector: str) -> str:
    m = (m or "").strip()
    if not m or m.lower() == "nan" or not sector:
        return ETF_MARKET if not m or m.lower() == "nan" or m in ("-",) else m
    return m


def _from_sheet(df: pd.DataFrame, src: str) -> pd.DataFrame:
    cols = {c: c for c in df.columns}
    code = next(c for c in ("証券コード", "コード") if c in cols)
    sector = next((c for c in ("33業種", "業種") if c in cols), None)
    market = next((c for c in ("市場区分",) if c in cols), None)
    name = next((c for c in ("銘柄名",) if c in cols), None)
    out = pd.DataFrame({
        "code": df[code].map(normalize_code),
        "name": df[name].astype(str) if name else "",
        "sector33": df[sector].fillna("").map(canonical_sector) if sector else "",
        "market": df[market].fillna("").astype(str) if market else "",
    })
    out = out.dropna(subset=["code"])
    out = out.loc[out["code"].str.len() == 4]
    out["market"] = [_norm_market(m, s) for m, s in zip(out["market"], out["sector33"])]
    out["source"] = src
    return out[COLS]


def build_reference(paths: list[Path]) -> pd.DataFrame:
    """古い順に並べたファイルから参照表を作る（後のファイルが勝つ）。"""
    frames = []
    for p in paths:
        p = Path(p)
        # 使うシートだけ読む（jpxquote の日足・年ごとのシートは何十万行もあるので開かない）
        from stoppred.core.io_utils import list_sheets
        want = [sh for sh in list_sheets(p) if sh in ("JPXクオート", "JPX株価_現在値", "JPX詳細_基本情報")]
        for sh, df in (pd.read_excel(p, sheet_name=want, dtype=str) if want else {}).items():
            if len(df):
                frames.append(_from_sheet(df, f"{p.name}:{sh}"))
    if not frames:
        return pd.DataFrame(columns=COLS)
    ref = pd.concat(frames, ignore_index=True)
    ref = ref.loc[(ref["sector33"] != "") | (ref["market"] != "")]
    return ref.drop_duplicates("code", keep="last").sort_values("code").reset_index(drop=True)


def apply_reference(df: pd.DataFrame, ref: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """market・sector33・name を参照表で上書きする。参照表に無い銘柄はそのまま（投信・出資証券は ETF等 にする）。"""
    if ref is None or ref.empty:
        return df, 0
    r = ref.set_index("code")
    hit = df["code"].isin(r.index)
    out = df.copy()
    for c in ("market", "sector33"):
        if c not in out:
            out[c] = None
        out.loc[hit, c] = out.loc[hit, "code"].map(r[c])
    if "sector33" in out:
        fund = ~hit & out["sector33"].fillna("").str.replace(" ", "").str.contains("投資|投信|出資")
        out.loc[fund, "market"] = ETF_MARKET
        out.loc[~hit, "sector33"] = out.loc[~hit, "sector33"].map(canonical_sector)
    return out, int(hit.sum())
