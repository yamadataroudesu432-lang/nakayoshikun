"""新しい銘柄を探す（python -m stoppred scout）。

今日の予想（out/<日付>/<パターン>/predict.json）に入っていない銘柄から、上昇・下落の兆しがある銘柄を
決まった計算（config/ai.toml の [scout]）で点数づけして並べる。同じ入力からは同じ結果が出る。
ローカルAIを有効にしている（[ai] enabled = true）ときだけ、上位の候補に AI の短い解説を付ける。
AI につながらなくても、解説なしで結果は出る。

出力: out/<日付>/scout/scout.json・scout.csv（Excel で開ける）・scout.md（読み物）
重さ: 入力の読み込みは predict と同じ1回だけ。AI への問い合わせは方向ごとに1回（最大2回）。
      low_priority = true なら、このプロセスの優先度を下げて動かす（他のアプリや予想の邪魔をしない）。
"""
from __future__ import annotations

import csv
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

SIGNAL_TEXT = {
    "material": ("好材料", "悪材料"),
    "touched_stop": ("ザラ場でS高タッチ", "ザラ場でS安タッチ"),
    "pts_r": ("PTSでS高方向", "PTSでS安方向"),
    "close_near_extreme": ("高値圏で引け", "安値圏で引け"),
    "day_change": ("当日大きく上昇", "当日大きく下落"),
    "short_squeeze": ("売り残が多く増加（踏み上げ）", "買い残に偏り（投げ）"),
    "sector_strength": ("業種が強い", "業種が弱い"),
}
DEFAULT_WEIGHTS: dict[str, float] = {
    "material": 3.0, "touched_stop": 2.5, "pts_r": 4.0, "pts_r_min": 0.15, "close_near_extreme": 1.5,
    "close_near_ratio": 0.9, "day_change": 1.0, "short_squeeze": 1.5, "short_ratio_min": 1.0,
    "short_ratio_low": 0.1, "sector_strength": 1.0, "sector_top": 5, "value_min_yen": 50_000_000,
}
OUT_COLUMNS = ["rank", "direction", "code", "name", "market", "sector", "score", "signals", "close",
               "change_pct", "pts_r", "value", "material", "ai_comment", "ai_risk"]
CSV_HEADERS = {"rank": "順位", "direction": "方向", "code": "コード", "name": "銘柄名", "market": "市場",
               "sector": "業種", "score": "注目度", "signals": "兆し", "close": "終値", "change_pct": "前日比%",
               "pts_r": "PTS r", "value": "売買代金", "material": "材料", "ai_comment": "AIの解説",
               "ai_risk": "AIが挙げた注意点"}


# ---------------------------------------------------------------------------
# 重さを抑える
# ---------------------------------------------------------------------------
def lower_priority() -> bool:
    """このプロセスの優先度を下げる（Windows: 通常以下 / それ以外: nice +10）。できなければ何もしない。"""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            below_normal = 0x00004000
            h = ctypes.windll.kernel32.GetCurrentProcess()
            return bool(ctypes.windll.kernel32.SetPriorityClass(h, below_normal))
        os.nice(10)
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# 決まった計算での絞り込み
# ---------------------------------------------------------------------------
def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def predicted_codes(out_day: Path) -> set[str]:
    """その日の予想（全パターン）に入った銘柄コード。"""
    codes: set[str] = set()
    if not out_day.is_dir():
        return codes
    for p in out_day.glob("*/predict.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for k in ("stop_high", "stop_low"):
            for r in d.get(k) or []:
                if isinstance(r, dict) and r.get("code"):
                    codes.add(str(r["code"]))
    return codes


def _signals(row: pd.Series, up: bool, w: dict[str, float]) -> tuple[float, list[str]]:
    i = 0 if up else 1
    score, sig = 0.0, []

    def add(key: str, pts: float, extra: str = "") -> None:
        nonlocal score
        if pts > 0 and w.get(key, 0) > 0:
            score += pts
            sig.append(SIGNAL_TEXT[key][i] + extra)

    if bool(row.get("material_good" if up else "material_bad")):
        add("material", w["material"])
    touched = bool(row.get("touched_stop_high" if up else "touched_stop_low"))
    closed = bool(row.get("closed_stop_high" if up else "closed_stop_low"))
    if touched and not closed:
        add("touched_stop", w["touched_stop"])
    r = _num(row.get("r_up" if up else "r_down"))
    if r is not None and r >= w["pts_r_min"]:
        add("pts_r", w["pts_r"] * min(r, 1.0), f"（r={r:.2f}）")
    hi, lo, cl, base = (_num(row.get(k)) for k in ("high", "low", "close", "today_base_px"))
    if None not in (hi, lo, cl) and hi > lo:
        pos = (cl - lo) / (hi - lo)
        if (pos if up else 1 - pos) >= w["close_near_ratio"] and base and ((cl > base) if up else (cl < base)):
            add("close_near_extreme", w["close_near_extreme"])
    lim = _num(row.get("today_stop_high" if up else "today_stop_low"))
    if None not in (cl, base, lim) and base and lim != base:
        frac = (cl - base) / (lim - base)            # ストップまでの進み具合（同じ向きなら正）
        if frac >= 0.3:
            add("day_change", w["day_change"] * min(frac, 1.0), f"（値幅の{frac:.0%}）")
    ratio, chg = _num(row.get("short_long_ratio")), _num(row.get("short_change"))
    if ratio is not None:
        if up and ratio >= w["short_ratio_min"] and (chg or 0) > 0:
            add("short_squeeze", w["short_squeeze"], f"（取組比率{ratio:.2f}）")
        elif not up and ratio <= w["short_ratio_low"]:
            add("short_squeeze", w["short_squeeze"], f"（取組比率{ratio:.2f}）")
    rank = _num(row.get("sector_rank_up" if up else "sector_rank_down"))
    if rank is not None and rank <= w["sector_top"]:
        add("sector_strength", w["sector_strength"], f"（{int(rank)}位）")
    return round(score, 3), sig


def screen(table: pd.DataFrame, scout_cfg: dict[str, Any], exclude: set[str] = frozenset()) -> pd.DataFrame:
    """特徴量の表（features.build の table）から候補を選ぶ。戻り値は OUT_COLUMNS（AI の列は空）。"""
    w = {**DEFAULT_WEIGHTS, **{k: v for k, v in (scout_cfg.get("weights") or {}).items()}}
    top_n = int(scout_cfg.get("top_n", 15))
    min_score = float(scout_cfg.get("min_score", 3.0))
    t = table
    if "in_universe" in t:
        t = t[t["in_universe"].astype(bool)]
    for col in ("halted", "tob"):
        if col in t:
            t = t[~t[col].fillna(False).astype(bool)]
    if "value" in t and w["value_min_yen"] > 0:
        t = t[pd.to_numeric(t["value"], errors="coerce").fillna(0) >= w["value_min_yen"]]
    if exclude:
        t = t[~t["code"].astype(str).isin(exclude)]

    rows: list[dict[str, Any]] = []
    for up in (True, False):
        found = []
        for _, row in t.iterrows():
            s, sig = _signals(row, up, w)
            if s >= min_score and sig:
                found.append((s, str(row["code"]), row, sig))
        found.sort(key=lambda x: (-x[0], x[1]))       # 同点はコード順（決まった並び）
        for k, (s, code, row, sig) in enumerate(found[:top_n], 1):
            cl, base = _num(row.get("close")), _num(row.get("today_base_px"))
            rows.append({
                "rank": k, "direction": "上昇" if up else "下落", "code": code,
                "name": row.get("name") or "", "market": row.get("market") or "",
                "sector": row.get("sector33") or "", "score": s, "signals": " / ".join(sig),
                "close": cl, "change_pct": round((cl / base - 1) * 100, 2) if cl and base else None,
                "pts_r": _num(row.get("r_up" if up else "r_down")),
                "value": _num(row.get("value")), "material": row.get("material_text") or "",
                "ai_comment": "", "ai_risk": "",
            })
    return pd.DataFrame(rows, columns=OUT_COLUMNS)


# ---------------------------------------------------------------------------
# ローカルAI の解説（任意）
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "あなたは日本株の短期売買を手伝うアナリストです。渡された数値と兆しだけを根拠に、"
    "各銘柄が翌営業日に注目される理由を日本語で短く説明します。"
    "渡されていないニュース・業績・価格を作ってはいけません。分からないことは「データからは不明」と書きます。"
    "売買の推奨や断定はしません。必ず JSON だけを返します。"
)


def build_prompt(target: str, direction: str, items: list[dict[str, Any]]) -> str:
    lines = [f"予想する日: {target}　方向: {direction}（翌営業日に{'上がりそう' if direction == '上昇' else '下がりそう'}な候補）",
             "候補（決まった計算で選んだもの）:"]
    for it in items:
        parts = [f"コード {it['code']}", it.get("name") or "", f"業種 {it.get('sector') or '不明'}",
                 f"注目度 {it['score']}", f"兆し: {it['signals']}"]
        if it.get("change_pct") is not None:
            parts.append(f"前日比 {it['change_pct']}%")
        if it.get("material"):
            parts.append(f"材料: {it['material']}")
        lines.append("- " + "、".join(p for p in parts if p))
    lines += ["",
              '次の形の JSON だけを返してください: {"items": [{"code": "コード", "comment": "注目される理由（60字以内）", '
              '"risk": "注意点（40字以内）"}]}',
              "候補のすべてのコードについて1件ずつ書いてください。"]
    return "\n".join(lines)


def annotate(df: pd.DataFrame, ai_cfg: dict[str, Any], target: str, client: Any = None) -> list[str]:
    """df の ai_comment・ai_risk を埋める。戻り値は注意書き（つながらない等）。df はその場で書き換える。"""
    from stoppred.ai import AIError, LocalAI
    from stoppred.ai.client import parse_json
    notes: list[str] = []
    if df.empty:
        return notes
    ai = client or LocalAI(ai_cfg)
    n = max(1, int(ai_cfg.get("max_items", 10)))
    for direction in ("上昇", "下落"):
        part = df[df["direction"] == direction].head(n)
        if part.empty:
            continue
        try:
            text = ai.chat(SYSTEM_PROMPT, build_prompt(target, direction, part.to_dict("records")))
            data = parse_json(text)
        except AIError as e:
            notes.append(f"AI の解説なし（{direction}）: {e}")
            if "つながらない" in str(e):
                break                                   # つながらなければ下落側も試さない
            continue
        items = data.get("items", data) if isinstance(data, dict) else data
        got = 0
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            code = str(it.get("code", "")).strip()
            m = (df["direction"] == direction) & (df["code"] == code)
            if code and m.any():
                df.loc[m, "ai_comment"] = str(it.get("comment") or "")[:200]
                df.loc[m, "ai_risk"] = str(it.get("risk") or "")[:120]
                got += 1
        if got < len(part):
            notes.append(f"AI の解説が {direction} {len(part)} 件中 {got} 件だけ付いた")
    return notes


# ---------------------------------------------------------------------------
# 実行と書き出し
# ---------------------------------------------------------------------------
@dataclass
class ScoutResult:
    target_date: str
    table: pd.DataFrame
    excluded: int = 0
    ai_used: bool = False
    ai_enabled: bool = False
    ai_model: str = ""
    notes: list[str] = field(default_factory=list)
    written: list[Path] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"新しい銘柄の候補（{self.target_date}）: 上昇 {int((self.table['direction'] == '上昇').sum())} 件・"
               f"下落 {int((self.table['direction'] == '下落').sum())} 件"
               + (f"（今日の予想に入った {self.excluded} 銘柄は除いた）" if self.excluded else "")
               + ("　AI の解説: " + (self.ai_model or "あり") if self.ai_used
                  else "　AI の解説: なし（" + ("付けられなかった" if self.ai_enabled else "設定でオフ") + "）")]
        for d in ("上昇", "下落"):
            part = self.table[self.table["direction"] == d]
            if part.empty:
                continue
            out.append(f"── {d} ──")
            for r in part.itertuples():
                out.append(f"  {r.rank:>2}. {r.code} {r.name}（{r.sector}）注目度 {r.score:g}: {r.signals}")
                if r.ai_comment:
                    out.append(f"      AI: {r.ai_comment}" + (f"　注意: {r.ai_risk}" if r.ai_risk else ""))
        out += [f"⚠ {n}" for n in self.notes]
        return out


def _write(res: ScoutResult, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    recs = [{k: (None if (isinstance(v, float) and pd.isna(v)) else v) for k, v in r.items()}
            for r in res.table.to_dict("records")]
    j = out_dir / "scout.json"
    j.write_text(json.dumps({"target_date": res.target_date, "ai_used": res.ai_used, "ai_model": res.ai_model,
                             "excluded_predicted": res.excluded, "notes": res.notes, "items": recs},
                            ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    c = out_dir / "scout.csv"
    with open(c, "w", encoding="utf-8-sig", newline="") as f:      # Excel で文字化けしないよう BOM 付き
        wr = csv.writer(f)
        wr.writerow([CSV_HEADERS[k] for k in OUT_COLUMNS])
        for r in recs:
            wr.writerow(["" if r[k] is None else r[k] for k in OUT_COLUMNS])
    m = out_dir / "scout.md"
    m.write_text("# " + "\n".join(res.lines()) + "\n\n※ 決まった計算で選んだ参考の候補です。AI の解説は渡した数値だけを元にした参考で、"
                 "売買の推奨ではありません。\n", encoding="utf-8")
    return [j, c, m]


def run_scout(target_date: date | str, *, root: str | Path, raw_dir: str | Path | None = None,
              out_root: str | Path | None = None, use_ai: bool | None = None, write: bool = True,
              table: pd.DataFrame | None = None, client: Any = None) -> ScoutResult:
    """use_ai=None なら設定（[ai] enabled）に従う。table を渡せば入力を読まない（テスト用）。"""
    from stoppred.ai import load_ai_config
    from stoppred.core.calendar import to_date
    root = Path(root)
    t = to_date(target_date)
    cfg = load_ai_config(root)
    sc, ai_cfg = cfg["scout"], cfg["ai"]
    notes: list[str] = []
    if table is None:
        from stoppred.features import build
        fs = build(t, raw_dir, root=root, allow_missing=True)
        table = fs.table
        notes += [w for w in fs.warnings if "集め終わったか" in w or "代用" in w]
    out_day = Path(out_root or root / "out") / t.isoformat()
    exclude = predicted_codes(out_day) if sc.get("exclude_predicted", True) else set()
    df = screen(table, sc, exclude)
    res = ScoutResult(t.isoformat(), df, excluded=len(exclude), notes=notes)
    want_ai = bool(ai_cfg.get("enabled")) if use_ai is None else use_ai
    res.ai_enabled = want_ai
    if want_ai and not df.empty:
        from stoppred.ai import AIError, LocalAI
        ai = client or LocalAI(ai_cfg)
        try:
            res.ai_model = ai.model
            res.notes += annotate(df, ai_cfg, t.isoformat(), client=ai)
            res.ai_used = bool((df["ai_comment"] != "").any())
        except AIError as e:
            res.notes.append(f"AI の解説なし: {e}")
    if write:
        res.written = _write(res, out_day / "scout")
    return res
