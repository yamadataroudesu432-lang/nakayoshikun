"""JPX株価_<コード>.json（抽出ロイド君が JPX の株価照会 API から1銘柄ずつ保存した原本）をまとめる。

12/09 の取得から、jpxquote（抽出roid君1号_jpxquote_*.xlsx）の元になる1銘柄1ファイルの JSON が
raw フォルダに入るようになった（1日分で約4,500本。12/09 分は 21:00 ごろ〜翌 0:34 ごろに保存）。中身は section1.data["<コード>/T"] に
  ZXD（日付）・DOP/DHP/DLP/DPP（始値・高値・安値・現在値）・DPPT（現在値の時刻）・PRP（前日終値）・
  DYWP/DYRP（前日比・前日比率）・DV/DJ（売買高・売買代金）・LISS_CNV（市場区分）・JSEC_CNV（33業種）
などが文字列（カンマ区切り、無いときは "-"）で入っている。

ここではそれを jpxquote［JPX株価_現在値］と同じ見出しの表にして返す。日付（ZXD）ごとに分けるので、
予想側（当日終値＝翌日マスターの基準値段）と答え側（前日終値＝基準値段）の振り分けは
これまでどおり quote_today の照合ゲートが中身で決める。
「JPX株価_該当なし_<コード>.json」（data が null）は読まない。同じ銘柄・同じ日付の版が複数あるときは保存が新しい方。
collect --for judge は予想に使ったのと同じ名前のファイルを「…__judge.json」の名前で足すので、それも読む
（予想側＝前営業日の日付と答え側＝当日の日付の両方が同じフォルダに並ぶ）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

HEADER = ["証券コード", "銘柄名", "英文名", "ISINコード", "市場区分", "業種", "業種コード", "売買単位",
          "日付", "現在値", "現在値時刻", "始値", "高値", "安値", "前日終値", "前日比", "前日比率",
          "売買高", "売買代金", "時価総額"]
KEYS = ["TTCODE2", "FLLN", "FLLNE", "ISIN", "LISS_CNV", "JSEC_CNV", "JSEC", "LOSH",
        "ZXD", "DPP", "DPPT", "DOP", "DHP", "DLP", "PRP", "DYWP", "DYRP", "DV", "DJ", "MKCP"]
_CODE = re.compile(r"^JPX株価_([0-9A-Z]{4,5})(?:__\d{6}_[0-9a-f]{8})?(?:__judge)?\.json$")


def is_quote_json(path: Path) -> bool:
    return bool(_CODE.match(path.name))


def _record(path: Path) -> dict | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    data = ((obj or {}).get("section1") or {}).get("data")
    if not isinstance(data, dict) or not data:
        return None
    rec = next(iter(data.values()))
    if not isinstance(rec, dict):
        return None
    row = {}
    for h, k in zip(HEADER, KEYS):
        v = rec.get(k)
        v = "" if v is None else str(v).strip()
        row[h] = "" if v == "-" else v
    if not row["証券コード"]:
        m = _CODE.match(path.name)
        row["証券コード"] = m.group(1) if m else ""
    return row


def frames_by_date(paths: list[Path]) -> list[tuple[str, pd.DataFrame]]:
    """JSON 群 → [(名前, 生の表)]。生の表は1行目が見出し（read_raw と同じ header=None の形）。"""
    found = sorted(((p.stat().st_mtime, p.name, p) for p in paths if _CODE.match(p.name)),
                   key=lambda t: (t[0], t[1]))      # 古い順。同じ銘柄・同じ日付は後（新しい方）が残る
    rows = [r for r in (_record(p) for _, _, p in found) if r]
    if not rows:
        return []
    df = pd.DataFrame(rows, columns=HEADER).drop_duplicates(["証券コード", "日付"], keep="last")
    out = []
    for d, g in df.groupby(df["日付"].replace("", "日付なし"), sort=True):
        raw = pd.DataFrame([HEADER] + g.values.tolist())
        out.append((f"JPX株価_*.json（{d}・{len(g)}銘柄）", raw))
    return out
