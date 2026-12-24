"""代用して予想する（predict --allow-missing）ときの、当日の4本値（quote_today）の作り方。

当日の4本値（JPX株価 JSON・jpxquote・jpx 日報）がどれも無い・使えない日でも、次から終値と前日終値は作れる。
  - 当日終値   … JAX 全銘柄_ナイトの基準値段（夜間取引が始まった後は当日終値。12/08 の取得で 99.8% 一致）。
                  ナイトが無ければ夜間PTSの「前日終値」（Japannext の close − change ＝東証終値）
  - 前日終値   … 日中PTSの「前日終値」（相場日の日中PTSの close − change ＝前営業日の東証終値）。
                  無ければ JAX 全銘柄_デイの基準値段（夜に取ったデイは当日用＝基準値段が前日終値）
  - 市場区分・33業種・銘柄名 … config/stock_reference.csv（無い銘柄はマスターの名前）
始値・高値・安値・売買代金は分からないので空（NaN）。なので一時ストップ（☆）は見ない。終値ストップ（②）は
前日終値が分かる銘柄だけ見る。どの元を使ったかは ctx.gate と warnings に残す。

当日の4本値の代わりは、上から順に作れる銘柄を取り、足りない銘柄だけ下で埋める（build_quote。2026-12-13）:
  1. 途中までの JPX株価（jpxquote が途中で止まって行数が足りない分）… 4本値そのもの
  2. JPX株価の日足（JPX株価_<コード>.json の A_HISTDAYL。相場日より後に取った JSON の相場日の行）… 4本値＋売買高
     （売買代金は 売買高×終値 の見積もり。xlsx の日足シートは1年分×全銘柄で重いので読まない）
  3. JPXクオート（抽出roid君1号_jquote_*.xlsx［JPXクオート］か JPXクオート_pNNN.json）… 終値と前日比だけ
     （15:25 より後に取った分だけ。それより前は場中の値なので使わない）
  4. JAX 全銘柄_ナイト・PTS（quote_from_masters）… 終値と前日終値だけ。predict --allow-missing のときだけ
1〜3 は config/control.toml の [substitute] quote_today（既定 true）で、--allow-missing が無くても使う。
信用度の掛け率は source_info.toml の keep_daybar・keep_jquote・keep を、使った銘柄数で重み付けした平均。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from stoppred.core.reference import apply_reference, load_reference

NIGHT = "limit_master_night"


def _master(ctx, logical: str) -> pd.DataFrame | None:
    if logical not in ctx.inventory.sources or not ctx.inventory.get(logical):
        return None
    from stoppred.loaders.limit_master import _read
    try:
        return _read(ctx, logical, ctx.inventory.get(logical)[0])
    except Exception:  # noqa: BLE001  読めなければ使わないだけ
        return None


def _pts(parts: dict, key: str) -> pd.DataFrame | None:
    dfs = [d for d in parts.get(key, []) if d is not None and len(d)]
    if not dfs:
        return None
    df = pd.concat(dfs, ignore_index=True).drop_duplicates("code", keep="last")
    return df if df["prev_close"].notna().any() else None


def quote_from_masters(ctx, parts: dict) -> pd.DataFrame | None:
    """contracts.LOADER_TABLES['quote_today'] の形の表。作れなければ None。"""
    night_m, day_m = _master(ctx, NIGHT), _master(ctx, "limit_master")
    pts_night, pts_day = _pts(parts, "pts_night"), _pts(parts, "pts_day")

    if night_m is not None and len(night_m):
        close = night_m.set_index("code")["base_px"]
        close_src = "JAX 全銘柄_ナイトの基準値段"
    elif pts_night is not None:
        close = pts_night.set_index("code")["prev_close"]
        close_src = "夜間PTSの前日終値"
    else:
        return None
    close = close.astype(float)
    close = close[close > 0]

    prev = pd.Series(np.nan, index=close.index)
    prev_src = []
    if pts_day is not None:
        p = pts_day.set_index("code")["prev_close"].astype(float)
        prev = prev.fillna(close.index.to_series().map(p))
        prev_src.append("日中PTSの前日終値")
    if day_m is not None and len(day_m):
        d = day_m.set_index("code")["base_px"].astype(float)
        both = close.index.intersection(d.index)
        same = float((np.abs(d.reindex(both) - close.reindex(both)) < 1e-6).mean()) if len(both) else 1.0
        if same < 0.8:          # デイが当日用（基準値段＝前日終値）のときだけ使う。朝に取ったデイは翌日用で終値と同じ
            prev = prev.fillna(close.index.to_series().map(d))
            prev_src.append("JAX 全銘柄_デイの基準値段")

    names = None
    for m in (night_m, day_m):
        if m is not None and "name" in m:
            names = m.set_index("code")["name"] if names is None else names.combine_first(m.set_index("code")["name"])
    q = pd.DataFrame({"code": close.index.astype(str)})
    q["name"] = q["code"].map(names) if names is not None else None
    q["market"] = None
    q["sector33"] = None
    q["prev_close"] = q["code"].map(prev).astype(float)
    q["close"] = q["code"].map(close).astype(float)
    for c in ("open", "high", "low", "volume", "value"):
        q[c] = np.nan
    q["change"] = q["close"] - q["prev_close"]
    q["trade_date"] = pd.Timestamp(ctx.trade_date)
    ref = load_reference(ctx.layout_dir.parent)
    q, n_ref = apply_reference(q, ref)
    n_prev = int(q["prev_close"].notna().sum())
    detail = (f"終値＝{close_src}（{len(q)} 銘柄）・前日終値＝{'→'.join(prev_src) or 'なし'}（{n_prev} 銘柄）・"
              f"市場区分と業種＝銘柄参照表（{n_ref} 銘柄）。始値・高値・安値・代金は不明")
    ctx.gate("substitute:quote_today:how", "warn", detail)
    ctx.warnings.append(f"[quote_today] 代わりに作った4本値: {detail}")
    cols = ["code", "name", "market", "sector33", "prev_close", "open", "high", "low", "close",
            "change", "volume", "value", "trade_date"]
    return q[cols].sort_values("code").reset_index(drop=True)



# ---------------------------------------------------------------------------
# 当日の4本値の代わりを、JPX の別のデータ（日足・JPXクオート）から作る（2026-12-13）
# ---------------------------------------------------------------------------
COLS = ["code", "name", "market", "sector33", "prev_close", "open", "high", "low", "close",
        "change", "volume", "value", "trade_date"]
JQUOTE_XLSX = re.compile(r"jquote.*\.xlsx$", re.I)
JQUOTE_JSON = re.compile(r"^JPXクオート_p\d+\.json$")
CLOSE_AFTER = "15:25"          # これより後に取った JPXクオートの現在値を終値とみなす（大引け 15:30）


def enabled(root) -> bool:
    """config/control.toml [substitute] quote_today（既定 true）。読めなければ true。"""
    try:
        from stoppred.control import load_control
        return bool((load_control(root).get("substitute") or {}).get("quote_today", True))
    except Exception:  # noqa: BLE001
        return True


def _num(v) -> float:
    s = str(v if v is not None else "").replace(",", "").strip()
    if s in ("", "-", "－", "--"):
        return float("nan")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def _iso(v) -> str:
    m = re.match(r"\s*(\d{4})\D?(\d{1,2})\D?(\d{1,2})", str(v or ""))
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def _bar(blob: str, d) -> list[str] | None:
    """A_HISTDAYL（改行区切りの CSV 文字列）から日付 d の1行だけを探す（全行は分けない。軽さのため）。"""
    for tok in (f"{d:%Y/%m/%d}", f"{d:%Y-%m-%d}", f"{d:%Y%m%d}"):
        i = blob.find(tok + ",")
        while i >= 0:
            if i == 0 or blob[i - 1] in "\r\n":
                j = blob.find("\n", i)
                return blob[i: j if j >= 0 else len(blob)].strip().split(",")
            i = blob.find(tok + ",", i + 1)
    return None


def daybars(ctx) -> tuple[pd.DataFrame | None, str]:
    """相場日より後に取った JPX株価_<コード>.json の日足から、相場日の4本値を作る。"""
    from stoppred.loaders.jpx_json import is_quote_json
    trade = ctx.trade_date
    prev_day = ctx.calendar.prev_business_day(trade)
    paths = [fi.path for fi in ctx.inventory.get("quote_today") if is_quote_json(fi.path)]
    rows: dict[str, dict] = {}
    for p in sorted(paths, key=lambda x: x.stat().st_mtime):       # 新しい方を後に（同じ銘柄は上書き）
        try:
            obj = json.loads(Path(p).read_text(encoding="utf-8-sig"))
            data = ((obj or {}).get("section1") or {}).get("data")
            rec = next(iter(data.values())) if isinstance(data, dict) and data else None
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(rec, dict) or _iso(rec.get("ZXD")) <= trade.isoformat():
            continue                    # 相場日やそれより前に取ったものは、相場日の足が場中かもしれないので使わない
        blob = str(rec.get("A_HISTDAYL") or "")
        b = _bar(blob, trade)
        if not b or len(b) < 5:
            continue
        o, h, lo, c = (_num(x) for x in b[1:5])
        if not c > 0:
            continue
        pb = _bar(blob, prev_day)
        code = str(rec.get("TTCODE2") or "").strip() or re.sub(r"\D", "", Path(p).stem.split("_")[1])[:5]
        vol = _num(b[5]) if len(b) > 5 else float("nan")
        rows[code] = {"code": code, "name": str(rec.get("FLLN") or "").strip() or None,
                      "market": str(rec.get("LISS_CNV") or "").strip() or None,
                      "sector33": str(rec.get("JSEC_CNV") or "").strip() or None,
                      "prev_close": _num(pb[4]) if pb and len(pb) > 4 else float("nan"),
                      "open": o, "high": h, "low": lo, "close": c, "volume": vol,
                      "value": vol * c if vol == vol else float("nan")}
    if not rows:
        return None, ""
    df = pd.DataFrame(list(rows.values()))
    return df, "JPX株価の日足（売買代金は 売買高×終値 の見積もり）"


def _jquote_frames(ctx) -> list[tuple[str, pd.DataFrame]]:
    """JPXクオート（[ignore] の jquote*.xlsx・どこにも当たらない JPXクオート_pNNN.json）を表にする。
    JSON があれば JSON（ページごとの原本）、無ければ xlsx。"""
    if "_jquote_frames" in ctx.extra:             # 日付の照合（day_ref.py）と代わりの4本値で2度読まない
        return ctx.extra["_jquote_frames"]
    ctx.extra["_jquote_frames"] = out = _read_jquote(ctx)
    return out


def _read_jquote(ctx) -> list[tuple[str, pd.DataFrame]]:
    inv = ctx.inventory
    pool = list(inv.ignored) + list(inv.unmatched)
    js = [f.path for f in pool if JQUOTE_JSON.match(f.name)]
    out = []
    if js:
        recs = []
        for p in js:
            try:
                obj = json.loads(Path(p).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            recs += [r for r in (((obj or {}).get("section1") or {}).get("data") or []) if isinstance(r, dict)]
        if recs:
            out.append(("JPXクオート_p*.json", pd.DataFrame([{
                "証券コード": r.get("TTCODE2"), "銘柄名": r.get("FLLN"), "市場区分": r.get("LISS_CNV"),
                "33業種": r.get("JSEC_CNV"), "日付": r.get("ZXD"), "時刻": r.get("DPPT"),
                "現在値": r.get("DPP"), "前日比": r.get("DYWP")} for r in recs])))
        return out
    for f in sorted((f for f in pool if JQUOTE_XLSX.search(f.name)), key=lambda f: f.path.stat().st_mtime):
        try:
            out.append((f.name, pd.read_excel(f.path, sheet_name="JPXクオート", dtype=str)))
        except Exception:  # noqa: BLE001  シートが無い・読めないものは使わない
            continue
    return out


def jquote(ctx, *, quiet: bool = False, day=None) -> tuple[pd.DataFrame | None, str]:
    """JPXクオートの相場日・大引け後の分から、終値と前日終値（現在値−前日比）を作る。高値・安値は無い。
    quiet と day（別の日。前日終値だけが要るので場中の値でもよい）は、日付の照合（loaders/day_ref.py）が使う。"""
    trade = (day or ctx.trade_date).isoformat()
    best = None
    for name, raw in _jquote_frames(ctx):
        need = {"証券コード", "日付", "現在値", "前日比"}
        if raw is None or raw.empty or not need <= set(raw.columns):
            continue
        df = raw[raw["日付"].map(_iso) == trade]
        if df.empty:
            continue
        if "時刻" in df and day is None:
            t = df["時刻"].fillna("").astype(str).str.strip()
            t = t[t != ""]
            if len(t) and t.max() < CLOSE_AFTER:
                if quiet:
                    continue
                why = f"{name} は {t.max()} までの場中の値なので代わりに使わない"
                ctx.warnings.append(f"[quote_today] {why}")
                ctx.extra.setdefault("sub_notes", []).append(why)
                continue
        best = (name, df)                          # 新しい方を使う（xlsx は古い順に並べてある）
    if best is None:
        return None, ""
    name, df = best
    close = df["現在値"].map(_num)
    q = pd.DataFrame({"code": df["証券コード"].astype(str).str.strip(),
                      "name": df.get("銘柄名"), "market": df.get("市場区分"), "sector33": df.get("33業種"),
                      "close": close, "prev_close": close - df["前日比"].map(_num)})
    q = q[q["close"] > 0].drop_duplicates("code", keep="last")
    if q.empty:
        return None, ""
    return q, "JPXクオート（終値と前日比だけ。高値・安値は無い）"


def build_quote(ctx, parts: dict, *, use_jpx: bool, use_masters: bool) -> pd.DataFrame | None:
    """当日の4本値の代わり。作れる元から順に取り、足りない銘柄だけ次で埋める。作れなければ None。
    使った元と銘柄数・掛け率を ctx.extra["quote_substitute"] に残す（readiness.data_quality が信用度に使う）。"""
    from stoppred.core.readiness import load_info
    info = load_info(ctx.layout_dir.parent).get("quote_today", {})
    base_keep = float(info.get("keep", 1.0))
    layers: list[tuple[pd.DataFrame, str, float, bool]] = []      # (表, 説明, 掛け率, 参照表で上書きするか)
    if use_jpx:
        part = ctx.extra.get("quote_partial")
        if part is not None and len(part):
            layers.append((part, "途中までの JPX株価（4本値そのもの）", 1.0, False))
        for fn, key in ((daybars, "keep_daybar"), (jquote, "keep_jquote")):
            try:
                df, how = fn(ctx)
            except Exception as e:  # noqa: BLE001  代わりが読めなくても次を試す
                ctx.warnings.append(f"[quote_today] 代わりのデータを読めなかった（{fn.__name__}）: {e}")
                continue
            if df is not None and len(df):
                layers.append((df, how, float(info.get(key, 1.0 if key == "keep_daybar" else base_keep)), True))
    if use_masters:
        m = quote_from_masters(ctx, parts)
        if m is not None and len(m):
            layers.append((m, "JAX 全銘柄_ナイト・PTS（終値と前日終値だけ）", base_keep, False))
    if not layers:
        return None
    ref = load_reference(ctx.layout_dir.parent)
    frames, used, seen = [], [], set()
    for df, how, keep, use_ref in layers:
        df = df[~df["code"].astype(str).isin(seen)].copy()
        if df.empty:
            continue
        for c in COLS:
            if c not in df:
                df[c] = None if c in ("name", "market", "sector33") else np.nan
        for c in ("prev_close", "open", "high", "low", "close", "volume", "value"):
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
        df["code"] = df["code"].astype(str)
        df["change"] = df["close"] - df["prev_close"]
        df["trade_date"] = pd.Timestamp(ctx.trade_date)
        if use_ref:
            df, _ = apply_reference(df, ref)
        seen |= set(df["code"])
        frames.append(df[COLS])
        n = len(df)
        used.append({"how": f"{how} {n:,} 銘柄" if not used else f"足りない {n:,} 銘柄は {how}", "rows": n, "keep": keep})
    q = pd.concat(frames, ignore_index=True).sort_values("code").reset_index(drop=True)
    total = sum(u["rows"] for u in used) or 1
    keep = round(sum(u["rows"] * u["keep"] for u in used) / total, 4)
    detail = "・".join(u["how"] for u in used) + f"（合わせて {len(q):,} 銘柄）"
    ctx.extra["quote_substitute"] = {"how": detail, "keep": keep, "layers": used}
    ctx.gate("substitute:quote_today:how", "warn", detail)
    ctx.warnings.append(f"[quote_today] 当日の4本値が無いので代わりに作った: {detail}・信用度の掛け率 {keep:.2f}")
    return q
